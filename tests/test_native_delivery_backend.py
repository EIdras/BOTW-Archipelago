import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
from unittest.mock import Mock
import zlib

from botw_client.backend import (
    BackendContractError,
    DeliveryCheckpoint,
    DeliveryCommand,
    DeliveryCoordinator,
    DeliveryResult,
    DeliveryStatus,
)
from botw_client.runtime import BotwClientRuntime, FatalClientError
from botw_client.native_delivery import (
    CemuNativeDeliveryBackend,
    NativeDeliveryCatalog,
)


def flag(name):
    return zlib.crc32(name.encode()) & 0xFFFFFFFF


class FakeLive:
    def __init__(self, values):
        self.values = values

    def get(self, hash_u32, kind):
        assert kind in ("s32", "bool")
        return self.values.get(hash_u32)


class NativeDeliveryBackendTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "catalog.json"
        self.path.write_text(json.dumps({
            "schema": 1,
            "cursor": "(received_index << 8) | step",
            "flow": "Demo007_1",
            "reject_counter": "APDeliveryRejectCounter",
            "unsupported": {"Manual": "manual"},
            "items": {
                "Core": {"variants": {"default": [{
                    "step": 0, "step_count": 1, "cursor_delta": 256,
                    "entry": "APD_CORE_00", "capacity_actor": "CoreActor",
                    "mutations": [{"kind": "grant_actor"}],
                }]}},
                "Progressive": {"variants": {
                    "0": [{"step": 0, "step_count": 1, "cursor_delta": 256,
                           "entry": "APD_TIER0", "capacity_actor": "Tier0",
                           "mutations": [{"kind": "grant_actor"}]}],
                    "1": [{"step": 0, "step_count": 1, "cursor_delta": 256,
                           "entry": "APD_TIER1", "capacity_actor": "Tier1",
                           "mutations": [{"kind": "grant_actor"}]}],
                }},
                "Set": {"variants": {"default": [
                    {"step": 0, "step_count": 2, "cursor_delta": 1,
                     "entry": "APD_SET_00", "capacity_actor": "Head",
                     "mutations": [{"kind": "grant_actor"}]},
                    {"step": 1, "step_count": 2, "cursor_delta": 255,
                     "entry": "APD_SET_01", "capacity_actor": "Body",
                     "mutations": [{"kind": "grant_actor"}]},
                ]}},
            },
        }), encoding="utf-8")
        self.values = {
            flag("APSeedToken"): 123,
            flag("APReceivedCursor"): 7 << 8,
            flag("APDeliveryRejectCounter"): 4,
            flag("SaveProhibition"): False,
        }
        self.game = SimpleNamespace(
            live=FakeLive(self.values), process=SimpleNamespace(pid=42),
            cave=object(), delivery_block_reason="busy")

    def backend(self, request, **kwargs):
        return CemuNativeDeliveryBackend(
            self.game, "seed", 2, 123, catalog=self.path, request=request,
            lock_factory=lambda _pid: _NullLock(), safe=lambda: True,
            commit_timeout=0.01, poll_seconds=0, **{"in_world": lambda: True, "event_free": lambda: True, **kwargs})

    def add_binding(self, token=123):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["binding"] = {
            "entry": "APBindSession", "seed_token": token,
            "requires_cursor": 0, "requires_token": 0,
        }
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def test_catalog_selects_progressive_tier_and_validates_substeps(self):
        catalog = NativeDeliveryCatalog(self.path)
        command = DeliveryCommand("seed", 2, 7, "Progressive", received_before=9)
        self.assertEqual(catalog.resolve(command)[1]["entry"], "APD_TIER1")
        command = DeliveryCommand("seed", 2, 7, "Set", step=1, step_count=2)
        self.assertEqual(catalog.resolve(command)[1]["cursor_delta"], 255)
        with self.assertRaisesRegex(KeyError, "manual"):
            catalog.steps("Manual")

    def test_acceptance_is_applied_only_after_exact_cursor_commit(self):
        def request(_process, _cave, _number, checkpoint, **kwargs):
            self.assertEqual(kwargs, dict(custom_text=False, flow="Demo007_1",
                                          entry="APD_CORE_00"))
            checkpoint({"status": "prepared"})
            self.values[flag("APReceivedCursor")] = 8 << 8
            return {"native_return": 1}

        command = DeliveryCommand("seed", 2, 7, "Core")
        result = DeliveryCoordinator(self.backend(request)).deliver(command)
        self.assertEqual((result.status, result.cursor),
                         (DeliveryStatus.APPLIED, 8 << 8))

    def test_next_request_waits_for_the_committed_event_to_close(self):
        # A step requested one frame after the previous commit was accepted
        # and never ran. The next request waits SETTLE_FRAMES game frames.
        from botw_client.native_delivery import SETTLE_FRAMES
        frame = [1000]
        self.game.frame_tick = lambda: frame[0]
        calls = []

        def request(_process, _cave, _number, checkpoint, **kwargs):
            calls.append(kwargs["entry"])
            checkpoint({"status": "prepared"})
            self.values[flag("APReceivedCursor")] += 1 if kwargs["entry"] == "APD_SET_00" else 255
            return {"native_return": 1}

        backend = self.backend(request)
        first = backend.deliver(DeliveryCommand("seed", 2, 7, "Set", step=0, step_count=2))
        self.assertEqual(first.status, DeliveryStatus.APPLIED)
        second = DeliveryCommand("seed", 2, 7, "Set", step=1, step_count=2)
        frame[0] += SETTLE_FRAMES - 1
        result = backend.deliver(second)
        self.assertEqual(result.status, DeliveryStatus.DEFERRED)
        self.assertIn("closing", result.detail)
        self.assertEqual(calls, ["APD_SET_00"])
        frame[0] += 1
        self.assertEqual(backend.deliver(second).status, DeliveryStatus.APPLIED)
        self.assertEqual(calls, ["APD_SET_00", "APD_SET_01"])

    def test_under_fps_plus_plus_the_wait_is_in_the_games_time(self):
        # FPS++ at 60 frames a second: a delta of x0.50, twice the frames for the same wait.
        from botw_client.native_delivery import SETTLE_FRAMES
        frame = [1000]
        self.game.frame_tick = lambda: frame[0]
        self.game.game_delta = lambda: 0.5

        def request(_process, _cave, _number, checkpoint, **kwargs):
            checkpoint({"status": "prepared"})
            self.values[flag("APReceivedCursor")] += 1 if kwargs["entry"] == "APD_SET_00" else 255
            return {"native_return": 1}

        backend = self.backend(request)
        backend.deliver(DeliveryCommand("seed", 2, 7, "Set", step=0, step_count=2))
        second = DeliveryCommand("seed", 2, 7, "Set", step=1, step_count=2)
        frame[0] += SETTLE_FRAMES
        result = backend.deliver(second)
        self.assertEqual(result.status, DeliveryStatus.DEFERRED)
        self.assertIn(f"(45/{SETTLE_FRAMES} frames of 1/30 s)", result.detail)
        frame[0] += SETTLE_FRAMES
        self.assertEqual(backend.deliver(second).status, DeliveryStatus.APPLIED)
        # A slower game (a delta above 1) or an unreadable delta: never fewer frames than counted.
        backend._committed_at = frame[0] - 100
        for delta in (lambda: 1.5, lambda: None):
            self.game.game_delta = delta
            self.assertEqual(backend._frames_since_commit(), 100)

    def test_a_silent_twin_is_asked_in_its_own_flowchart(self):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["items"]["Core"]["variants"]["default"][0].update(
            quiet_entry="APD_CORE_00Q", quiet_flow="OperationGuide")
        self.path.write_text(json.dumps(data), encoding="utf-8")
        calls = []

        def request(_process, _cave, _number, checkpoint, **kwargs):
            calls.append((kwargs["flow"], kwargs["entry"]))
            checkpoint({"status": "prepared"})
            self.values[flag("APReceivedCursor")] += 256
            return {"native_return": 1}

        backend = self.backend(request)
        backend.deliver(DeliveryCommand("seed", 2, 7, "Core", quiet=True))
        self.values[flag("APReceivedCursor")] = 7 << 8
        backend._committed_at = None
        backend.deliver(DeliveryCommand("seed", 2, 7, "Core"))
        self.assertEqual(calls, [("OperationGuide", "APD_CORE_00Q"),
                                 ("Demo007_1", "APD_CORE_00")])

    def test_a_skip_passes_several_items_by_its_entry_then_waits_little(self):
        from botw_client.native_delivery import QUIET_SETTLE_FRAMES
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["skip"] = {"4": {"entry": "APD_SKIP_0004", "flow": "OperationGuide", "cursor_delta": 4 << 8}}
        data["items"]["Progressive"]["variants"]["upgraded"] = data["items"]["Set"]["variants"]["default"]
        self.path.write_text(json.dumps(data), encoding="utf-8")
        frame, calls = [1000], []
        self.game.frame_tick = lambda: frame[0]

        def request(_process, _cave, _number, checkpoint, **kwargs):
            calls.append((kwargs["flow"], kwargs["entry"]))
            checkpoint({"status": "prepared"})
            self.values[flag("APReceivedCursor")] += self.delta
            return {"native_return": 1}

        backend = self.backend(request)
        self.assertEqual(backend.catalog.skip_sizes(), [4])
        self.delta = 4 << 8
        result = backend.deliver(DeliveryCommand("seed", 2, 7, "Core", skip=4))
        self.assertEqual((result.status, result.cursor), (DeliveryStatus.APPLIED, 11 << 8))
        self.assertEqual(calls, [("OperationGuide", "APD_SKIP_0004")])
        with self.assertRaisesRegex(Exception, "skipping 2 items"):
            backend.deliver(DeliveryCommand("seed", 2, 11, "Core", skip=2))
        # A named variant is asked by name; the tiers stay those of received_before.
        frame[0] += QUIET_SETTLE_FRAMES
        self.delta = 1
        result = backend.deliver(DeliveryCommand("seed", 2, 11, "Progressive", 0, 2, variant="upgraded"))
        self.assertEqual(result.status, DeliveryStatus.APPLIED)
        self.assertEqual(calls[-1], ("Demo007_1", "APD_SET_00"))
        self.assertEqual(backend.catalog.steps("Progressive", 5)[0]["entry"], "APD_TIER1")

    def test_after_a_silent_twin_the_next_step_comes_sooner(self):
        # A release's items, silent one after the other.
        from botw_client.native_delivery import QUIET_SETTLE_FRAMES, SETTLE_FRAMES
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["items"]["Core"]["variants"]["default"][0].update(
            quiet_entry="APD_CORE_00Q", quiet_flow="OperationGuide")
        self.path.write_text(json.dumps(data), encoding="utf-8")
        frame = [1000]
        self.game.frame_tick = lambda: frame[0]

        def request(_process, _cave, _number, checkpoint, **kwargs):
            checkpoint({"status": "prepared"})
            self.values[flag("APReceivedCursor")] += 256
            return {"native_return": 1}

        backend = self.backend(request)
        self.assertEqual(backend.deliver(DeliveryCommand("seed", 2, 7, "Core", quiet=True)).status,
                         DeliveryStatus.APPLIED)
        frame[0] += QUIET_SETTLE_FRAMES
        self.assertEqual(backend.deliver(DeliveryCommand("seed", 2, 8, "Core")).status,
                         DeliveryStatus.APPLIED)
        # After its windowed entry, the full wait again.
        frame[0] += QUIET_SETTLE_FRAMES
        result = backend.deliver(DeliveryCommand("seed", 2, 9, "Core", quiet=True))
        self.assertEqual(result.status, DeliveryStatus.DEFERRED)
        self.assertIn(f"/{SETTLE_FRAMES} frames", result.detail)

    def test_a_filler_received_again_takes_its_silent_twin(self):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["items"]["Core"]["variants"]["default"][0].update(
            quiet_entry="APD_CORE_00Q", quiet_flow="OperationGuide")
        self.path.write_text(json.dumps(data), encoding="utf-8")
        calls = []

        def request(_process, _cave, _number, checkpoint, **kwargs):
            calls.append((kwargs["flow"], kwargs["entry"]))
            checkpoint({"status": "prepared"})
            self.values[flag("APReceivedCursor")] += 256
            return {"native_return": 1}

        backend = self.backend(request)
        self.assertEqual(backend.deliver(DeliveryCommand("seed", 2, 7, "Core", pickup=True)).status,
                         DeliveryStatus.APPLIED)
        self.assertEqual(calls, [("OperationGuide", "APD_CORE_00Q")])

    def test_the_pickup_notification_is_asked_once_link_plays_again(self):
        # Measured: from our entry, Demo_OpenPickup showed nothing; the game's
        # function, from the invoker with Link in the world, shows it.
        from botw_client.native_delivery import PICKUP_SETTLE_FRAMES, SAFESTRING_VTABLE, SHOW_PICKUP
        memory = {}

        class Cave:
            name_buf, call_n, call_ret = 0x1000, 0x2000, 0x2004

            def guest(self, host):
                return host + 0x10000000

            def call_pf(self, address, *args):
                memory["call"] = (address, args)
                memory[0x2000] = (1).to_bytes(4, "big")
                memory[0x2004] = (1).to_bytes(4, "big")

        class Process:
            pid = 42

            def write(self, address, data):
                memory[address] = data
                return True

            def read(self, address, size):
                return memory.get(address, bytes(size))

        self.game.process, self.game.cave = Process(), Cave()
        frame, playing = [100], [False]
        self.game.frame_tick = lambda: frame[0]
        backend = self.backend(None, in_world=lambda: playing[0])
        backend._committed_at = 100
        self.assertIs(backend.show_pickup("Item_Ore_J"), False)    # a menu, the entry closing
        playing[0], frame[0] = True, 100 + PICKUP_SETTLE_FRAMES
        self.assertIs(backend.show_pickup("Item_Ore_J"), True)
        name = 0x10001000
        self.assertEqual(memory["call"], (SHOW_PICKUP, (name + 0x38,)))
        self.assertEqual(memory[0x1000][:11], b"Item_Ore_J\0")
        self.assertEqual(memory[0x1000][0x38:], name.to_bytes(4, "big") + SAFESTRING_VTABLE.to_bytes(4, "big"))

    def test_rune_download_waits_for_a_pause_menu_built_at_once(self):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["items"]["Core"]["variants"]["default"][0].update(
            capacity_actor=None, quiet_entry="APD_CORE_00Q", quiet_flow="OperationGuide",
            mutations=[{"kind": "rune_download"}, {"kind": "set_s32"}])
        self.path.write_text(json.dumps(data), encoding="utf-8")
        calls, ready = [], [(False, "map not loaded yet")]
        self.game.pause_menu_ready = lambda: ready[0]

        def request(_process, _cave, _number, checkpoint, **kwargs):
            calls.append(kwargs["entry"])
            checkpoint({"status": "prepared"})
            self.values[flag("APReceivedCursor")] += 256
            return {"native_return": 1}

        backend = self.backend(request)
        result = backend.deliver(DeliveryCommand("seed", 2, 7, "Core"))
        self.assertEqual(result.status, DeliveryStatus.DEFERRED)
        self.assertIn("map not loaded yet", result.detail)
        self.assertEqual(calls, [])
        # Given back after a reload: no download screen, no wait.
        self.assertEqual(backend.deliver(DeliveryCommand("seed", 2, 7, "Core", quiet=True)).status,
                         DeliveryStatus.APPLIED)
        self.values[flag("APReceivedCursor")] = 7 << 8
        backend._committed_at = None
        ready[0] = (True, "")
        self.assertEqual(backend.deliver(DeliveryCommand("seed", 2, 7, "Core")).status,
                         DeliveryStatus.APPLIED)
        self.assertEqual(calls, ["APD_CORE_00Q", "APD_CORE_00"])

    def test_a_map_opening_is_armed_only_around_its_request(self):
        # The armed tower wins even near another tower
        # (tools/build_tower_maps_native.py): left armed, it would show on the
        # next tower's own event.
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["items"]["Core"]["variants"]["default"][0].update(
            capacity_actor=None, mutations=[{"kind": "map_open", "target": "MapTower_01"}])
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.game.pause_menu_ready = lambda: (True, "")
        log = []
        self.game.prepare_map_opening = lambda target: log.append(target)
        self.game.clear_map_opening = lambda: log.append("clear")

        backend = self.backend(lambda *_args, **_kwargs: log.append("request"), event_free=lambda: False)
        self.assertEqual(backend.deliver(DeliveryCommand("seed", 2, 7, "Core")).detail,
                         backend.EVENT_RUNNING)
        self.assertNotIn("MapTower_01", log)                 # never armed for a deferral

        log.clear()

        def request(_process, _cave, _number, checkpoint, **_kwargs):
            log.append("request")
            checkpoint({"status": "prepared"})
            self.values[flag("APReceivedCursor")] += 256
            return {"native_return": 1}

        backend = self.backend(request)
        self.assertEqual(backend.deliver(DeliveryCommand("seed", 2, 7, "Core")).status,
                         DeliveryStatus.APPLIED)
        self.assertEqual(log, ["MapTower_01", "request", "clear"])

    def test_status_item_is_asked_by_its_entry_without_cursor(self):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["status_item"] = {"entry": "APStatusItem", "actor": "Obj_AP_Status"}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        answers, calls = [0, 1], []

        def request(_process, _cave, _number, _checkpoint, **kwargs):
            calls.append(kwargs["entry"])
            return {"native_return": answers.pop(0)}

        backend = self.backend(request)
        cursor = self.values[flag("APReceivedCursor")]
        self.assertFalse(backend.request_status_item())      # refused: asked again
        self.assertTrue(backend.request_status_item())
        self.assertEqual(calls, ["APStatusItem", "APStatusItem"])
        self.assertEqual(self.values[flag("APReceivedCursor")], cursor)
        self.values[flag("APSeedToken")] = 999               # another save: not asked
        self.assertFalse(backend.request_status_item())
        self.assertEqual(len(calls), 2)

    def test_a_pack_without_status_item_asks_nothing(self):
        backend = self.backend(lambda *_a, **_k: self.fail("no request"))
        self.assertIsNone(backend.request_status_item())

    def test_the_quest_is_started_and_completed_by_its_entries_without_cursor(self):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["quest"] = {"start": "APQuestStart", "finish": "APQuestFinish"}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        answers, calls = [0, 1, 1], []

        def request(_process, _cave, _number, _checkpoint, **kwargs):
            calls.append(kwargs["entry"])
            return {"native_return": answers.pop(0)}

        backend = self.backend(request)
        cursor = self.values[flag("APReceivedCursor")]
        self.assertFalse(backend.request_quest())             # refused: asked again
        self.assertTrue(backend.request_quest())
        self.assertTrue(backend.request_quest(finish=True))
        self.assertEqual(calls, ["APQuestStart", "APQuestStart", "APQuestFinish"])
        self.assertEqual(self.values[flag("APReceivedCursor")], cursor)

    def test_a_pack_without_the_quest_asks_nothing(self):
        backend = self.backend(lambda *_a, **_k: self.fail("no request"))
        self.assertIsNone(backend.request_quest())
        self.assertIsNone(backend.request_quest(finish=True))

    def test_a_dropped_item_is_committed_by_its_drop_entry(self):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["items"]["Core"]["variants"]["default"][0].update(
            quiet_entry="APD_CORE_00Q", quiet_flow="OperationGuide",
            drop_entry="APD_CORE_00D", drop_flow="OperationGuide")
        self.path.write_text(json.dumps(data), encoding="utf-8")
        calls = []

        def request(_process, _cave, _number, checkpoint, **kwargs):
            calls.append((kwargs["flow"], kwargs["entry"]))
            checkpoint({"status": "prepared"})
            self.values[flag("APReceivedCursor")] += 256
            return {"native_return": 1}

        result = self.backend(request).deliver(
            DeliveryCommand("seed", 2, 7, "Core", quiet=True, drop=True))
        self.assertEqual(result.status, DeliveryStatus.APPLIED)
        self.assertEqual(calls, [("OperationGuide", "APD_CORE_00D")])
        # A step without a drop entry never takes that way.
        with self.assertRaises(BackendContractError):
            self.backend(request).deliver(DeliveryCommand("seed", 2, 7, "Set", step_count=2,
                                                          drop=True))

    def test_capacity_rejection_keeps_cursor_and_reports_full(self):
        def request(*_args, **_kwargs):
            self.values[flag("APDeliveryRejectCounter")] += 1
            return {"native_return": 1}

        result = DeliveryCoordinator(self.backend(request)).deliver(
            DeliveryCommand("seed", 2, 7, "Core"))
        self.assertEqual(result.status, DeliveryStatus.INVENTORY_FULL)
        self.assertEqual(result.cursor, 7 << 8)

    def test_not_ready_and_explicit_refusal_are_safe_to_retry(self):
        calls = []
        backend = self.backend(lambda *_args, **_kwargs: calls.append(1))
        backend._safe = lambda: False
        command = DeliveryCommand("seed", 2, 7, "Core")
        self.assertEqual(DeliveryCoordinator(backend).deliver(command).status,
                         DeliveryStatus.DEFERRED)
        self.assertFalse(calls)

        backend = self.backend(lambda *_args, **_kwargs: {"native_return": 0})
        self.assertEqual(DeliveryCoordinator(backend).deliver(command).status,
                         DeliveryStatus.DEFERRED)

    def test_no_request_while_link_is_out_of_the_world(self):
        # Measured: a delivery accepted between a fast travel's departure event
        # (Demo005_0) and its change of scene held the event manager, and the
        # game stayed on the loading screen. The fade is up before: no request.
        calls = []
        backend = self.backend(lambda *_args, **_kwargs: calls.append(1), in_world=lambda: False)
        result = backend.deliver(DeliveryCommand("seed", 2, 7, "Core"))
        self.assertEqual((result.status, result.detail),
                         (DeliveryStatus.DEFERRED, backend.NOT_IN_WORLD))
        self.assertFalse(calls)

    def test_link_leaving_the_world_before_the_request_defers_it(self):
        # Asked again inside the invoker's lock, just before the request: a fade
        # begun after the first checks still keeps the request back.
        playing, calls = [True], []
        backend = self.backend(lambda *_args, **_kwargs: calls.append(1),
                               in_world=lambda: playing[0])
        backend._lock_factory = lambda _pid: _LeavingLock(playing)
        result = backend.deliver(DeliveryCommand("seed", 2, 7, "Core"))
        self.assertEqual((result.status, result.detail),
                         (DeliveryStatus.DEFERRED, backend.NOT_IN_WORLD))
        self.assertFalse(calls)

    def test_the_other_entries_wait_for_link_in_the_world_inside_the_lock(self):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["quest"] = {"start": "APQuestStart", "finish": "APQuestFinish"}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        playing, calls = [True], []
        backend = self.backend(lambda *_args, **_kwargs: calls.append(1) or {"native_return": 1},
                               in_world=lambda: playing[0])
        backend._lock_factory = lambda _pid: _LeavingLock(playing)
        self.assertFalse(backend.request_quest())             # not placed: asked again
        self.assertFalse(calls)
        playing[0] = True
        backend._lock_factory = lambda _pid: _NullLock()
        self.assertTrue(backend.request_quest())
        self.assertEqual(len(calls), 1)

    def test_the_binding_waits_for_link_in_the_world_inside_the_lock(self):
        self.add_binding()
        self.values[flag("APSeedToken")] = 0
        self.values[flag("APReceivedCursor")] = 0
        playing, calls = [True], []
        backend = self.backend(lambda *_args, **_kwargs: calls.append(1), in_world=lambda: playing[0])
        backend._lock_factory = lambda _pid: _LeavingLock(playing)
        result = backend.bind_session()
        self.assertEqual((result.status, result.detail),
                         (DeliveryStatus.DEFERRED, "waiting for Link in the world"))
        self.assertFalse(calls)

    def test_no_request_while_an_event_runs(self):
        # Measured: Link is in the world during a fast travel's departure
        # (Demo005_0) and a shrine lift; an entry accepted then went to the
        # event manager's second slot, emptied at that event's end: never run,
        # and the client waited 30 s to ask again.
        calls = []
        backend = self.backend(lambda *_args, **_kwargs: calls.append(1), event_free=lambda: False)
        result = backend.deliver(DeliveryCommand("seed", 2, 7, "Core"))
        self.assertEqual((result.status, result.detail),
                         (DeliveryStatus.DEFERRED, backend.EVENT_RUNNING))
        self.assertFalse(calls)

    def test_an_unreadable_event_manager_defers_the_request(self):
        # The fake game has no cave to read: the real reader fails, not now.
        calls = []
        for event_free in (None, lambda: 1 / 0):
            backend = self.backend(lambda *_args, **_kwargs: calls.append(1), event_free=event_free)
            result = backend.deliver(DeliveryCommand("seed", 2, 7, "Core"))
            self.assertEqual((result.status, result.detail),
                             (DeliveryStatus.DEFERRED, backend.EVENT_RUNNING))
        self.assertFalse(calls)

    def test_an_event_starting_before_the_request_defers_it(self):
        # Asked again inside the invoker's lock, just before each request.
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["quest"] = {"start": "APQuestStart", "finish": "APQuestFinish"}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.add_binding()
        free, calls = [True], []
        backend = self.backend(lambda *_args, **_kwargs: calls.append(1) or {"native_return": 1},
                               event_free=lambda: free[0])
        backend._lock_factory = lambda _pid: _LeavingLock(free)
        result = backend.deliver(DeliveryCommand("seed", 2, 7, "Core"))
        self.assertEqual((result.status, result.detail),
                         (DeliveryStatus.DEFERRED, backend.EVENT_RUNNING))
        free[0] = True
        self.assertFalse(backend.request_quest())             # not placed: asked again
        self.values[flag("APSeedToken")] = 0
        self.values[flag("APReceivedCursor")] = 0
        free[0] = True
        self.assertEqual(backend.bind_session().detail, backend.EVENT_RUNNING)
        self.assertFalse(calls)

    def test_an_event_that_never_ends_lets_the_request_go_once_logged(self):
        # Never measured: an event the manager runs for good, Link in the world.
        # After EVENT_WAIT_SECONDS the request goes ahead, as before the check.
        import time
        import botw_client.native_delivery as module
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["quest"] = {"start": "APQuestStart", "finish": "APQuestFinish"}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        calls, reports = [], []
        backend = self.backend(lambda *_args, **_kwargs: calls.append(1) or {"native_return": 1},
                               event_free=lambda: False, report=reports.append)
        with mock.patch.object(module, "EVENT_WAIT_SECONDS", 0.05):
            self.assertFalse(backend.request_quest())
            time.sleep(0.06)
            self.assertTrue(backend.request_quest())
            self.assertTrue(backend.request_quest())
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(reports), 1)
        self.assertIn("event manager busy", reports[0])

    def test_the_event_manager_word(self):
        from tools.cemu import autonomous_eventflow as evf
        manager = 0x30000000
        memory = {evf.HELPER: evf.SIGNATURE, evf.MANAGER_PTR: manager.to_bytes(4, "big"),
                  manager + evf.EVENT_RUNNING: bytes(4)}
        process = SimpleNamespace(read=lambda address, size: memory.get(address, bytes(size)))
        self.assertFalse(evf.event_running(process, 0))
        memory[manager + evf.EVENT_RUNNING] = (0x31234560).to_bytes(4, "big")
        self.assertTrue(evf.event_running(process, 0))
        memory[evf.MANAGER_PTR] = bytes(4)                     # no manager yet
        with self.assertRaises(RuntimeError):
            evf.event_running(process, 0)

    def test_an_accepted_entry_that_never_started_is_asked_again(self):
        # Seen in play: a Fairy requested 38 frames after a Heart Container's commit
        # was accepted and never ran: its guard never rose, nothing changed.
        calls = []
        def request(*_args, **_kwargs):
            calls.append(1)
            return {"native_return": 1}
        result = DeliveryCoordinator(self.backend(request)).deliver(
            DeliveryCommand("seed", 2, 7, "Core"))
        self.assertEqual(result.status, DeliveryStatus.DEFERRED)
        self.assertIn("never started", result.detail)
        self.assertEqual(calls, [1])

    def test_a_loading_during_the_wait_is_waited_for(self):
        # Seen in play: a loading came while the Master Sword's entry waited; the
        # unreadable flags ended the client instead of being waited for.
        loading = []

        class Live(FakeLive):
            def get(self, hash_u32, kind):
                if loading and len(loading) < 20:
                    loading.append(1)
                    return None
                return super().get(hash_u32, kind)

        def request(*_args, **_kwargs):
            loading.append(1)
            return {"native_return": 1}

        self.game.live = Live(self.values)
        result = DeliveryCoordinator(self.backend(request)).deliver(
            DeliveryCommand("seed", 2, 7, "Core"))
        self.assertEqual(len(loading), 20)
        self.assertEqual(result.status, DeliveryStatus.DEFERRED)    # never started: asked again
        self.assertIn("never started", result.detail)

    def test_a_long_wait_says_what_holds_it(self):
        # Seen in play: the Master Sword waited 2 min 30 without a word in the log.
        import botw_client.native_delivery as native
        reports, reads = [], []

        def request(*_args, **_kwargs):
            self.values[flag("SaveProhibition")] = True
            return {"native_return": 1}

        class Live(FakeLive):
            def get(self, hash_u32, kind):
                if hash_u32 == flag("SaveProhibition") and self.values[hash_u32]:
                    reads.append(1)
                    if len(reads) > 3:      # the entry commits after a few reads
                        self.values[flag("APReceivedCursor")] = 8 << 8
                return super().get(hash_u32, kind)

        self.game.live = Live(self.values)
        with mock.patch.object(native, "WAIT_REPORT_SECONDS", 0):
            result = self.backend(request, report=reports.append).deliver(
                DeliveryCommand("seed", 2, 7, "Core"))
        self.values[flag("SaveProhibition")] = False
        self.assertEqual(result.status, DeliveryStatus.APPLIED)
        self.assertTrue(reports)
        self.assertIn("#7/0 waiting", reports[0])
        self.assertIn("the entry is running", reports[0])

    def test_an_entry_that_started_without_its_commit_is_quarantined(self):
        guard = flag("SaveProhibition")
        seen = []

        class Live(FakeLive):
            def get(self, hash_u32, kind):
                if hash_u32 == guard:
                    seen.append(1)
                    return len(seen) < 3      # up for its first reads, then down
                return super().get(hash_u32, kind)

        self.game.live = Live(self.values)
        result = DeliveryCoordinator(self.backend(lambda *_a, **_k: {"native_return": 1})).deliver(
            DeliveryCommand("seed", 2, 7, "Core"))
        self.assertEqual(result.status, DeliveryStatus.UNCERTAIN)

    def test_a_window_left_open_or_a_running_entry_is_waited_for(self):
        # Seen in play: a rupee's get window, closed late, ended the client after 30 s.
        # The wait counts only time with Link playing and no entry running.
        import time
        for busy in ("window", "guard"):
            with self.subTest(busy=busy):
                self.values[flag("APReceivedCursor")] = 7 << 8
                opened = []

                def closed():
                    """The player closes the window 0.2 s after the request (4 timeouts)."""
                    if opened and time.monotonic() - opened[0] > 0.2:
                        self.values[flag("APReceivedCursor")] = 8 << 8
                        self.values[flag("SaveProhibition")] = False
                        return True
                    return False

                def request(*_args, **_kwargs):
                    opened.append(time.monotonic())
                    self.values[flag("SaveProhibition")] = busy == "guard"
                    return {"native_return": 1}
                backend = self.backend(request, in_world=lambda: busy != "window" or not opened or closed())
                guard = backend._guard
                backend._guard = lambda: closed() and False or guard()
                backend.commit_timeout, backend.poll_seconds = 0.05, 0.005
                result = backend.deliver(DeliveryCommand("seed", 2, 7, "Core"))
                self.assertEqual(result.status, DeliveryStatus.APPLIED)
        self.values[flag("SaveProhibition")] = False

    def test_foreign_or_zero_token_never_submits(self):
        calls = []
        backend = self.backend(lambda *_args, **_kwargs: calls.append(1))
        for token in (0, 999):
            self.values[flag("APSeedToken")] = token
            result = DeliveryCoordinator(backend).deliver(
                DeliveryCommand("seed", 2, 7, "Core"))
            self.assertEqual(result.status, DeliveryStatus.SESSION_MISMATCH)
        self.assertFalse(calls)

    def test_binding_commits_zero_ledger_through_native_entry(self):
        self.add_binding()
        self.values[flag("APSeedToken")] = 0
        self.values[flag("APReceivedCursor")] = 0

        def request(_process, _cave, number, checkpoint, **kwargs):
            self.assertEqual(number, 0)
            self.assertEqual(kwargs, dict(
                custom_text=False, flow="Demo007_1", entry="APBindSession"))
            checkpoint({"status": "prepared"})
            self.values[flag("APSeedToken")] = 123
            return {"native_return": 1}

        result = self.backend(request).bind_session()
        self.assertEqual((result.status, result.cursor),
                         (DeliveryStatus.APPLIED, 0))

    def test_binding_refuses_foreign_or_nonempty_ledger_without_request(self):
        self.add_binding()
        calls = []
        for token, cursor in ((999, 0), (0, 1)):
            self.values[flag("APSeedToken")] = token
            self.values[flag("APReceivedCursor")] = cursor
            result = self.backend(lambda *_args, **_kwargs: calls.append(1)).bind_session()
            self.assertEqual(result.status, DeliveryStatus.SESSION_MISMATCH)
        self.assertFalse(calls)

    def test_binding_requires_matching_catalog_and_readiness(self):
        self.values[flag("APSeedToken")] = 0
        self.values[flag("APReceivedCursor")] = 0
        self.assertEqual(self.backend(lambda: None).bind_session().status,
                         DeliveryStatus.SESSION_MISMATCH)
        self.add_binding()
        backend = self.backend(lambda: None)
        backend._safe = lambda: False
        self.assertEqual(backend.bind_session().status, DeliveryStatus.DEFERRED)

    def test_the_title_screen_defers_the_binding_without_a_request(self):
        # Measured: on the title screen the delivery gate passes, and the binding
        # entry is accepted but never runs (no commit in 30 s, client stopped).
        self.add_binding()
        self.values[flag("APSeedToken")] = 0
        self.values[flag("APReceivedCursor")] = 0
        calls = []
        for in_world in (lambda: False, lambda: 1 / 0):
            result = self.backend(lambda *_args, **_kwargs: calls.append(1), in_world=in_world).bind_session()
            self.assertEqual((result.status, result.detail),
                             (DeliveryStatus.DEFERRED, "waiting for Link in the world"))
        self.assertFalse(calls)

    def test_a_drop_waits_for_the_pouch_full_message_to_close(self):
        # The entry shows the "pouch full" message after the rejection the
        # client saw: dropped at once, the item was refused, in a loop.
        import time
        import botw_client.native_delivery as module
        opened = time.monotonic()
        backend = self.backend(None, in_world=lambda: time.monotonic() - opened > 0.1)
        dropped = []

        def drop(*_args):
            dropped.append(time.monotonic() - opened)
            return "ok"
        with mock.patch.object(module, "DROP_SETTLE_SECONDS", 0.05), \
                mock.patch("botw_client.item_drop.drop", drop):
            self.assertEqual(backend.drop_item("Weapon_Sword_024"), "ok")
        self.assertGreaterEqual(dropped[0], 0.15)
        # Still out of the world once DROP_WAIT_SECONDS are over: why, to ask again.
        backend = self.backend(None, in_world=lambda: False)
        with mock.patch.object(module, "DROP_WAIT_SECONDS", 0.05), \
                mock.patch("botw_client.item_drop.drop", drop):
            self.assertEqual(backend.drop_item("Weapon_Sword_024"), "Link not in the world")
        self.assertEqual(len(dropped), 1)

    def test_a_binding_accepted_but_not_run_is_asked_again(self):
        # Seen at a new game's start, Link in the world: accepted, never run.
        # The entry writes only on a 0/0 ledger, so asking again is safe.
        self.add_binding()
        self.values[flag("APSeedToken")] = 0
        self.values[flag("APReceivedCursor")] = 0
        calls = []

        def request(*_args, **_kwargs):
            calls.append(1)
            if len(calls) == 2:
                self.values[flag("APSeedToken")] = 123
            return {"native_return": 1}

        backend = self.backend(request)
        backend.commit_timeout, backend.poll_seconds = 0.05, 0.005
        self.assertEqual(backend.bind_session().status, DeliveryStatus.DEFERRED)
        self.assertEqual(backend.bind_session().status, DeliveryStatus.APPLIED)
        self.assertEqual(calls, [1, 1])
        # The guard up at the deadline (an entry running): not asked again.
        self.values[flag("APSeedToken")] = 0

        def running(*_args, **_kwargs):
            self.values[flag("SaveProhibition")] = True
            return {"native_return": 1}

        backend = self.backend(running)
        backend.commit_timeout, backend.poll_seconds = 0.05, 0.005
        self.assertEqual(backend.bind_session().status, DeliveryStatus.UNCERTAIN)
        self.values[flag("SaveProhibition")] = False

    def test_foreign_catalog_blocks_even_an_already_bound_save(self):
        self.add_binding(token=999)
        calls = []
        backend = self.backend(lambda *_args, **_kwargs: calls.append(1))
        self.assertNotEqual((backend.checkpoint().seed, backend.checkpoint().slot),
                            ("seed", 2))
        self.assertEqual(backend.bind_session().status,
                         DeliveryStatus.SESSION_MISMATCH)
        self.assertEqual(DeliveryCoordinator(backend).deliver(
            DeliveryCommand("seed", 2, 7, "Core")).status,
            DeliveryStatus.SESSION_MISMATCH)
        self.assertFalse(calls)

    def test_binding_exception_after_prepare_is_quarantined_without_retry(self):
        self.add_binding()
        self.values[flag("APSeedToken")] = 0
        self.values[flag("APReceivedCursor")] = 0
        calls = []

        def request(_process, _cave, _number, checkpoint, **_kwargs):
            calls.append(1)
            checkpoint({"status": "prepared"})
            raise RuntimeError("lost acknowledgement")

        result = self.backend(request).bind_session()
        self.assertEqual(result.status, DeliveryStatus.UNCERTAIN)
        self.assertEqual(calls, [1])

    def test_impossible_native_cursor_is_a_contract_error(self):
        def request(*_args, **_kwargs):
            self.values[flag("APReceivedCursor")] += 2
            return {"native_return": 1}
        with self.assertRaises(BackendContractError):
            DeliveryCoordinator(self.backend(request)).deliver(
                DeliveryCommand("seed", 2, 7, "Set", step_count=2))


class _LeavingLock:
    """The invoker's lock, taken as Link leaves the world (a fade begins)."""
    def __init__(self, playing):
        self.playing = playing

    def __enter__(self):
        self.playing[0] = False
        return self

    def __exit__(self, *_args):
        return False


class _NullLock:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class _RuntimeCatalog:
    def steps(self, name, received_before=0):
        if name == "Set":
            return [dict(step=0), dict(step=1)]
        return [dict(step=0, tier=received_before)]


class _RuntimeBackend:
    def __init__(self, cursor=(1 << 8) | 1):
        self.current = DeliveryCheckpoint("seed", 1, cursor)
        self.catalog = _RuntimeCatalog()
        self.commands = []

    def checkpoint(self):
        return self.current

    def checked_locations(self):
        return set()

    def deliver(self, command):
        self.commands.append(command)
        self.current = DeliveryCheckpoint("seed", 1, command.next_cursor)
        return SimpleNamespace(status=DeliveryStatus.APPLIED,
                               cursor=command.next_cursor, detail="")


class _BindingRuntimeBackend(_RuntimeBackend):
    def __init__(self, result):
        super().__init__(0)
        self.current = DeliveryCheckpoint("token:0", -1, 0)
        self.result = result
        self.bind_calls = 0

    def bind_session(self):
        self.bind_calls += 1
        if self.result.status in (DeliveryStatus.APPLIED,
                                  DeliveryStatus.ALREADY_APPLIED):
            self.current = DeliveryCheckpoint("seed", 1, self.result.cursor)
        return self.result


class _FullPouchBackend(_RuntimeBackend):
    """Core's pouch is full: its entry says so; it can be dropped."""

    def __init__(self):
        super().__init__(0)
        self.catalog = SimpleNamespace(steps=lambda name, before=0: [dict(
            step=0, capacity_actor="Weapon_Shield_030", drop_entry="APD_CORE_00D")])
        self.drops = []
        self.drop_answer = "ok"

    def drop_item(self, actor):
        self.drops.append(actor)
        return self.drop_answer

    def deliver(self, command):
        if not command.drop:
            self.commands.append(command)
            return SimpleNamespace(status=DeliveryStatus.INVENTORY_FULL,
                                   cursor=command.cursor, detail="inventory full")
        return super().deliver(command)


class _HorseBackend(_RuntimeBackend):
    """Epona's step: written in a stable slot, or the stables full."""

    def __init__(self, answer):
        super().__init__(0)
        step = dict(step=0, flow="OperationGuide", drop_entry="APD_EPONA_00D", mutations=[
            {"kind": "register_horse", "target": "GameRomHorseEpona",
             "value": ["Horse_Link_Mane", "GameRomHorseSaddle_06", "GameRomHorseReins_06"]},
            {"kind": "set_bool", "target": "Horse_Is_Registration", "value": True}])
        self.catalog = SimpleNamespace(
            data={"horses": {"GameRomHorseEpona": {"EUen": "Epona", "EUfr": "Épona"}}},
            steps=lambda name, before=0: [step])
        self.answer, self.registrations, self.drops = answer, [], []

    def register_horse(self, *args):
        self.registrations.append(args)
        return self.answer

    def drop_item(self, actor, **place):
        self.drops.append((actor, place))
        return "ok"


class NativeDeliveryRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def epona(self, answer, restored=False):
        backend = _HorseBackend(answer)
        self.runtime.deliveries = DeliveryCoordinator(backend)
        self.runtime.game_language = "EUfr"
        self.runtime.ap.received_items = {0: SimpleNamespace(item=10)}
        self.runtime._discover_received()
        if restored:
            self.runtime.state["delivered_high"] = 1
        for _ in range(2):
            self.runtime._native_delivery_retry_after = 0.0
            await self.runtime._apply_one_received_native()
        self.assertEqual(self.runtime.state["apply_queue"], [])
        return backend

    async def test_epona_is_registered_under_the_games_name_then_committed(self):
        backend = await self.epona("registered")
        self.assertEqual(backend.registrations, [(
            "GameRomHorseEpona", "Épona", "Horse_Link_Mane", "GameRomHorseSaddle_06",
            "GameRomHorseReins_06")])
        self.assertEqual((len(backend.commands), backend.commands[0].drop, backend.drops), (1, False, []))

    async def test_full_stables_create_epona_by_link_once_then_commit_by_the_drop_entry(self):
        backend = await self.epona("full")
        self.assertEqual(backend.drops, [("GameRomHorseEpona", {"ahead": 4.0, "up": 1.0, "mode": 2})])
        self.assertTrue(backend.commands[-1].drop)

    async def test_given_back_to_full_stables_epona_is_not_created_again(self):
        backend = await self.epona("full", restored=True)
        self.assertEqual(backend.drops, [])
        self.assertTrue(backend.commands[-1].drop)

    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.game = SimpleNamespace(
            delivery_block_reason="", safe_for_delivery=lambda: True)
        self.runtime = BotwClientRuntime(
            "unused:1", "test", state_path=Path(self.temporary.name) / "state.json",
            game_factory=lambda: self.game, native_delivery=True, log=lambda _line: None)
        self.runtime._session_identity = ("seed", 0, 1, "checksum")
        self.runtime.state = self.runtime.state_store.select(
            *self.runtime._session_identity)
        self.runtime.ap = SimpleNamespace(
            items_synchronized=True,
            received_items={
                0: SimpleNamespace(item=10),
                1: SimpleNamespace(item=11),
            },
            item_name=lambda item: "Set" if item.item == 11 else "Core",
        )
        self.backend = _RuntimeBackend()
        self.runtime.deliveries = DeliveryCoordinator(self.backend)

    async def test_saved_cursor_drives_projection_and_next_substep(self):
        self.runtime._discover_received()
        self.assertEqual(self.runtime.state["applied"], [0])
        self.assertEqual(self.runtime.state["apply_queue"], [1])
        self.assertEqual(self.runtime.state["steps"], {"1": 1})

        await self.runtime._apply_one_received_native()
        self.assertEqual(len(self.backend.commands), 1)
        command = self.backend.commands[0]
        self.assertEqual((command.index, command.step, command.step_count),
                         (1, 1, 2))
        self.assertEqual(self.runtime.state["applied"], [0, 1])
        self.assertEqual(self.runtime.state["apply_queue"], [])
        self.assertEqual(self.runtime.state["steps"], {})

    async def test_a_full_pouch_drops_the_item_then_commits_it(self):
        backend = _FullPouchBackend()
        self.runtime.deliveries = DeliveryCoordinator(backend)
        self.runtime.ap.received_items = {0: SimpleNamespace(item=10)}
        self.runtime._discover_received()
        # Not dropped yet (Link busy): asked again, nothing committed.
        backend.drop_answer = "Link not in the world"
        await self.runtime._apply_one_received_native()
        self.assertEqual((backend.drops, self.runtime.state.get("drop_cursor")),
                         (["Weapon_Shield_030"], None))
        # Dropped: the next turn commits it by its drop entry, once.
        backend.drop_answer = "ok"
        self.runtime._native_delivery_retry_after = 0.0
        await self.runtime._apply_one_received_native()
        self.assertEqual(self.runtime.state["drop_cursor"], 0)
        await self.runtime._apply_one_received_native()
        self.assertEqual(len(backend.drops), 2)
        self.assertTrue(backend.commands[-1].drop)
        self.assertFalse(backend.commands[-1].pickup)
        self.assertNotIn("drop_cursor", self.runtime.state)
        self.assertEqual(self.runtime.state["apply_queue"], [])

    async def test_a_state_from_before_tracking_still_gives_back_silently(self):
        # A state saved before delivered_high existed, then the oldest
        # save loaded: its applied list is the last cursor it saw.
        self.runtime.state["applied"] = [0, 1]
        self.runtime.state.pop("delivered_high", None)
        self.backend.current = DeliveryCheckpoint("seed", 1, 0)
        self.runtime._discover_received()
        self.assertEqual(self.runtime.state["delivered_high"], 2)
        self.assertEqual(self.runtime.state["apply_queue"], [0, 1])

        await self.runtime._apply_one_received_native()
        self.assertTrue(self.backend.commands[0].quiet)

    async def test_a_reload_back_to_the_unbound_save_binds_it_again(self):
        # Seen in play: Link died on a new game just after its binding; the reload
        # went back to the save from before it (token 0, cursor 0).
        self.runtime._native_session_bound = True
        self.backend.current = DeliveryCheckpoint("token:0", -1, 0)
        self.runtime._discover_received()
        self.assertFalse(self.runtime._native_session_bound)
        # A save bound to another seed is still refused.
        self.backend.current = DeliveryCheckpoint("token:77", -1, 0)
        with self.assertRaises(FatalClientError):
            self.runtime._discover_received()

    async def test_joined_delivery_waits_for_its_native_presentation(self):
        self.runtime.native_presentations = True
        self.runtime._discover_received()

        await self.runtime._apply_one_received_native()
        self.assertFalse(self.backend.commands)

        self.runtime.state["presentation_completed"].append(1)
        await self.runtime._apply_one_received_native()
        self.assertEqual(len(self.backend.commands), 1)
        self.assertEqual(self.backend.commands[0].index, 1)

    async def recover_announcement(self, cursor, expected_steps):
        from botw_client.presentation_session import NativePresentationSession
        runtime = self.runtime
        runtime.native_presentations = True
        runtime.state['shown'] = [0]
        self.backend.current = DeliveryCheckpoint('seed', 1, cursor)
        self.game.item_map = {}
        runtime.ap.slot = 1
        runtime.ap.scouted_locations = {}
        runtime.ap.sender = lambda item: ('Other player', 'BOTW')
        runtime.ap.location_name = lambda location: str(location)
        for index, item in runtime.ap.received_items.items():
            item.player, item.location = 2, 200 + index
        runtime._discover_received()
        presentation = Mock()
        presentation.ready.return_value = True
        presentation.recovery_incarnation.return_value = 'old-cemu'
        presentation.submit.return_value = dict(status='accepted',session='old',generation=1)

        def open_session():
            session = NativePresentationSession(runtime.state_store.path,
                runtime._session_identity, self.game, backend=presentation)
            self.addCleanup(session.close)
            return session

        def advance(session):
            return session.advance(runtime.state, runtime.ap, self.game)

        session = open_session()
        self.assertEqual(advance(session)[0], 'accepted')
        session.close()  # Crash while the announcement was in flight.
        session = open_session()
        await runtime._apply_one_received_native()
        self.assertEqual(self.backend.commands, [])
        session.request_replay('received/1')
        self.assertEqual(advance(session)[0], 'uncertain')
        session.close()
        presentation.recovery_incarnation.return_value = 'new-cemu'
        presentation.submit.return_value = dict(status='accepted',session='new',generation=1)
        presentation.poll.return_value = dict(status='finished',session='new',generation=1)
        session = open_session()
        self.assertEqual(advance(session)[0], 'accepted')
        await runtime._apply_one_received_native()
        self.assertEqual(self.backend.commands, [])
        self.assertEqual(advance(session)[0], 'completed')
        await runtime._apply_one_received_native()
        self.assertEqual([c.step for c in self.backend.commands], expected_steps)
        self.assertTrue(all(c.index == 1 for c in self.backend.commands))
        # Lost client projection after a committed native grant is recovered
        # from the journal + save cursor, not by issuing another grant.
        session.close()
        runtime.state['presentation_completed'] = []
        runtime.state['apply_queue'] = [1]
        runtime._discover_received()
        session = open_session()
        advance(session)
        await runtime._apply_one_received_native()
        self.assertEqual([c.step for c in self.backend.commands], expected_steps)
        self.assertEqual(presentation.submit.call_count, 2)

    async def test_replayed_announcement_resumes_only_uncommitted_delivery_step(self):
        await self.recover_announcement((1 << 8) | 1, [1])

    async def test_replayed_announcement_never_regrants_item_past_saved_cursor(self):
        await self.recover_announcement(2 << 8, [])

    async def test_foreign_checkpoint_stops_before_queue_or_delivery(self):
        self.backend.current = DeliveryCheckpoint("other", 1, 0)
        with self.assertRaisesRegex(FatalClientError, "not bound"):
            self.runtime._discover_received()
        self.assertFalse(self.backend.commands)

    async def test_native_session_binding_gates_runtime_until_commit(self):
        backend = _BindingRuntimeBackend(
            DeliveryResult(DeliveryStatus.APPLIED, 0))
        self.runtime.deliveries = DeliveryCoordinator(backend)
        self.runtime._native_session_bound = False
        self.runtime.game.delivery_block_reason = 'native binding explicitly refused'
        self.assertTrue(await self.runtime._ensure_native_session())
        self.assertNotIn('refusee', self.runtime.game.delivery_block_reason)
        self.assertTrue(self.runtime._native_session_bound)
        self.assertEqual(backend.bind_calls, 1)
        self.assertTrue(await self.runtime._ensure_native_session())
        self.assertEqual(backend.bind_calls, 1)

    async def test_native_session_mismatch_stops_runtime(self):
        backend = _BindingRuntimeBackend(DeliveryResult(
            DeliveryStatus.SESSION_MISMATCH, 0, "foreign"))
        self.runtime.deliveries = DeliveryCoordinator(backend)
        self.runtime._native_session_bound = False
        with self.assertRaisesRegex(FatalClientError, "native binding refused"):
            await self.runtime._ensure_native_session()


if __name__ == "__main__":
    unittest.main()
