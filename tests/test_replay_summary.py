"""Items a reloaded save lost: given back silently, named in one AP summary."""
from __future__ import annotations

import asyncio
import unittest

from botw_client.backend import DeliveryResult, DeliveryStatus
from botw_client.protocol import NetworkItem
from botw_client.runtime import replay_summary_lines


class LayoutTests(unittest.TestCase):
    def test_counts_order_and_overflow(self):
        self.assertEqual(replay_summary_lines(["Zora Set", "Korok Seed", "Korok Seed"]),
                         ["Zora Set, Korok Seed x2"])
        many = [f"Item number {n}" for n in range(20)]
        lines = replay_summary_lines(many)
        self.assertEqual(len(lines), 4)
        self.assertTrue(all(len(line) <= 40 for line in lines))
        self.assertRegex(lines[-1], r"and \d+ more$")
        shown = sum(line.count("Item") for line in lines)
        self.assertEqual(int(lines[-1].rsplit("and ", 1)[1].split()[0]), 20 - shown)


class Backend:
    """Commits whatever it is asked, records the commands."""

    def __init__(self, runtime, catalog):
        self.runtime, self.catalog, self.commands = runtime, catalog, []

    def checkpoint(self):
        return type("C", (), {"cursor": self.runtime.cursor, "seed": "s", "slot": 1})()


class Catalog:
    def steps(self, name, before):
        quiet = None if name == "Heart Container" else "APD_Q"
        return [{"entry": "APD", "quiet_entry": quiet, "mutations": []}]


def runtime():
    from botw_client.runtime import BotwClientRuntime

    class Ap:
        items_synchronized = True
        received_items = {0: NetworkItem(1, -1, 2, 0), 1: NetworkItem(2, -1, 2, 0),
                          2: NetworkItem(3, -1, 2, 0)}

        def item_name(self, item):
            return {1: "Zora Set", 2: "Heart Container", 3: "Korok Seed"}[item.item]

    class Store:
        def save(self):
            pass

    r = BotwClientRuntime.__new__(BotwClientRuntime)
    r.ap, r.state_store, r.log = Ap(), Store(), lambda *_: None
    r.native_delivery, r.native_presentations = True, True
    r._native_delivery_retry_after = 0.0
    r._session_identity = ("s", 0, 1, "p")
    r._received_before = lambda index, name: 0
    r._message_blocks_items = lambda: False
    r._discover_received = lambda: None
    r.cursor = 0
    backend = Backend(r, Catalog())

    class Deliveries:
        def deliver(self, command):
            backend.commands.append(command)
            r.cursor = command.next_cursor
            return DeliveryResult(DeliveryStatus.APPLIED, r.cursor, "")

    r.deliveries = Deliveries()
    r.deliveries.backend = backend
    r.state = {"apply_queue": [0, 1, 2], "presentation_completed": [0, 1, 2],
               "delivered_high": 2}
    return r, backend


class ReplayTests(unittest.TestCase):
    def test_items_below_the_highest_delivery_come_back_silently_then_one_summary(self):
        r, backend = runtime()
        for _ in range(3):
            asyncio.run(r._apply_one_received_native())
            r.state["apply_queue"].pop(0)
            r._flush_replay_summary()
            if r.state.get("summary_queue"):
                break
        self.assertEqual([c.quiet for c in backend.commands], [True, True])
        # Hearts have no silent delivery: their own window, not in the summary.
        self.assertEqual(r.state["summary_queue"], [{
            "key": "summary/1", "title": "Items restored", "lines": ["Zora Set"]}])
        asyncio.run(r._apply_one_received_native())      # index 2: new, not given back
        self.assertFalse(backend.commands[-1].quiet)

    def test_a_new_reload_supersedes_a_summary_not_yet_shown(self):
        # Seen in play: a reload's window still waiting, then another reload;
        # the first was shown, then the items it named came back again.
        r, _backend = runtime()
        asked = []

        class Session:
            def withdraw(self, key):
                asked.append(key)
                return key != "summary/2"           # summary/2: already submitted

        r.presentations = Session()
        r.state.update(summary_queue=[
            {"key": "summary/1", "title": "Items restored", "lines": ["Zora Set"]},
            {"key": "summary/2", "title": "Items restored", "lines": ["Korok Seed"]},
            {"key": "summary/3", "title": "Items received", "lines": ["Korok Seed"]}],
            replay_batch=[])
        r._flush_replay_summary()
        self.assertEqual(asked, ["summary/1", "summary/2"])
        self.assertEqual([s["key"] for s in r.state["summary_queue"]], ["summary/2", "summary/3"])
        # Nothing given back: a waiting window stays.
        r.state["apply_queue"] = [5]
        asked.clear()
        r._flush_replay_summary()
        self.assertEqual(asked, [])

    def test_the_session_presents_the_summary_and_forgets_it_once_shown(self):
        from botw_client.presentation_session import NativePresentationSession
        enqueued, done = [], set()

        class Queue:
            def snapshot(self):
                return {"entries": [{"id": k, "status": "completed" if k in done else "queued"}
                                    for k in enqueued]}

            def enqueue(self, key, title, description):
                enqueued.append(key)
                return {"id": key}

            def tick(self, backend):
                return "idle"

        s = NativePresentationSession.__new__(NativePresentationSession)
        s.store = type("S", (), {"queue": Queue()})()
        s.blocked_head, s.backend = (lambda: None), None
        state = {"summary_queue": [{"key": "summary/1", "title": "Items restored",
                                    "lines": ["Zora Set"]}],
                 "display_queue": [], "location_display_queue": [], "shown": [],
                 "presentation_completed": [], "location_shown": [],
                 "location_presentation_completed": []}
        ap = type("A", (), {"received_items": {}, "scouted_locations": {}, "slot": 1})()
        game = type("G", (), {"item_map": {}})()
        s.advance(state, ap, game)
        self.assertEqual(enqueued, ["summary/1"])
        done.add("summary/1")
        s.advance(state, ap, game)
        self.assertEqual(state["summary_queue"], [])


class BulkTests(unittest.TestCase):
    """A release or a collect: its items come quietly, named in one AP window;
    a trap still strikes, a rune keeps its screen."""

    def test_the_protocol_times_live_items_and_records_the_notices(self):
        from botw_client.protocol import ArchipelagoClient
        ap = ArchipelagoClient("localhost:1", "test", log=lambda *_: None)
        ap.slot, ap.items_synchronized = 2, True
        item = [1, 5, 3, 0]
        asyncio.run(ap._packet({"cmd": "ReceivedItems", "index": 0, "items": [item]}))
        self.assertEqual(ap.received_at, {})              # a connection's items: not live
        asyncio.run(ap._packet({"cmd": "ReceivedItems", "index": 1, "items": [item, item]}))
        self.assertEqual(sorted(ap.received_at), [1, 2])
        for kind, slot in (("Release", 3), ("Collect", 4), ("Collect", 2), ("Goal", 2)):
            asyncio.run(ap._packet({"cmd": "PrintJSON", "type": kind, "slot": slot,
                                    "data": [{"text": kind}]}))
        self.assertEqual([world for _at, world in ap.bulk_notices], [3, None])

    def bulk_runtime(self):
        r, backend = runtime()
        names = {1: "Zora Set", 2: "Heart Container", 3: "Korok Seed", 4: "Rupoor", 5: "Stasis"}
        r.ap.item_name = lambda item: names[item.item]
        r.ap.slot = 1
        # 0: sent by world 2 with its release, 1: by world 3 at the same time,
        # 2: by world 2 a minute before; 3, 4: a trap and a rune of the release.
        r.ap.received_items = {0: NetworkItem(1, 10, 2, 0), 1: NetworkItem(3, 11, 3, 0),
                               2: NetworkItem(3, 12, 2, 0), 3: NetworkItem(4, 13, 2, 0),
                               4: NetworkItem(5, 14, 2, 0)}
        r.ap.received_at = {0: 100.0, 1: 100.0, 2: 40.0, 3: 100.0, 4: 100.0}
        r.ap.bulk_notices = [(101.0, 2)]
        r.game = type("G", (), {"item_map": {
            "Rupoor": {"delivery": {"kind": "trap"}}, "Stasis": {"delivery": {"kind": "rune"}}}})()
        r.state.update(apply_queue=[0, 1, 2, 3, 4], presentation_completed=[0, 1, 2, 3, 4],
                       delivered_high=0, message_queue=[])
        return r, backend

    def test_a_release_marks_the_items_of_its_world_that_came_with_it(self):
        r, _backend = self.bulk_runtime()
        r._mark_bulk()
        # The trap and the rune are marked, but keep their presentation.
        self.assertEqual(r.state["bulk"], [0, 3, 4])
        self.assertEqual([i for i in range(5) if r._bulk(i)], [0])

    def test_a_collect_marks_every_item_that_came_with_it(self):
        r, _backend = self.bulk_runtime()
        r.ap.bulk_notices = [(99.0, None)]
        r._mark_bulk()
        self.assertEqual([i for i in range(5) if r._bulk(i)], [0, 1])

    def test_the_item_that_reached_our_goal_keeps_its_window(self):
        # Our goal sent as item 0 came: our collect follows, item 1 with it.
        r, _backend = self.bulk_runtime()
        r.ap.bulk_notices = [(100.5, None)]
        r.ap.received_at = {0: 100.0, 1: 100.6}
        r._goal_sent_at = 100.2
        r._mark_bulk()
        self.assertEqual(r.state["bulk"], [1])

    def test_our_own_release_says_what_it_sent_in_one_line(self):
        import time
        from types import SimpleNamespace
        r, _backend = self.bulk_runtime()
        notes, queue = [], asyncio.Queue()
        r._journal_note = lambda markup, tag=None: notes.append(markup)
        r.log = lambda *_: None
        r.ap.messages = queue
        r.ap.bulk_notices = [(time.monotonic(), 1)]
        for receiving, sender in ((2, 1), (3, 1), (1, 1), (1, 2)):
            queue.put_nowait(SimpleNamespace(text=f"to {receiving}", kind="ItemSend", nodes=(),
                                             receiving=receiving, sender=sender, slot=None))
        r._collect_messages()
        # Ours to ourselves and another's to us stay; the two sent to others make one line.
        self.assertEqual([m["receiving"] for m in r.state["message_queue"]], [1, 1])
        self.assertEqual(notes, [])
        r._release_sends_at -= 3.0
        r._collect_messages()
        self.assertEqual(notes, ["{1}2 items{/} of your world sent to the other players"])

    def test_after_our_goal_our_collect_gives_its_progression_only(self):
        # Items 0-6 come with our collect after our goal; 3 alone is progression.
        r, backend = self.bulk_runtime()
        r.ap.received_items = {i: NetworkItem(3, 20 + i, 2, 1 if i == 3 else 0) for i in range(7)}
        r.ap.received_at = {i: 100.0 for i in range(7)}
        r.ap.bulk_notices = [(100.5, None)]
        r.state.update(goal_sent=True, apply_queue=list(range(7)), presentation_completed=list(range(7)))
        backend.catalog.skip_sizes = lambda: [1, 2, 4, 8]
        r._mark_bulk()
        self.assertEqual(r.state["bulk_own"], list(range(7)))
        while r.state["apply_queue"]:
            asyncio.run(r._apply_one_received_native())
            r.state["apply_queue"] = [i for i in range(7) if i >= r.cursor >> 8]
        # Skipped in powers of two, the progression item given quietly between.
        self.assertEqual([(c.index, c.skip) for c in backend.commands], [(0, 2), (2, 1), (3, 0), (4, 2), (6, 1)])
        self.assertTrue(backend.commands[2].quiet)
        r._flush_replay_summary()
        self.assertEqual(r.state["summary_queue"][0]["lines"], ["Korok Seed", "6 more not given: goal reached"])
        self.assertEqual(r.state["skipped_count"], 0)

    def test_a_runes_plus_before_the_rune_comes_with_it(self):
        r, backend = self.bulk_runtime()
        notes = []
        r._journal_note = lambda markup, tag=None: notes.append(markup)
        rune = "Progressive Remote Bomb"
        r.game.item_map = {"Remote Bomb+": {"delivery": {"kind": "rune_upgrade", "rune": rune}},
                           "Remote Bomb (Hebra)": {"delivery": {"kind": "regional_rune", "rune": rune}}}
        names = {6: "Remote Bomb+", 7: "Remote Bomb (Hebra)"}
        r.ap.item_name = lambda item: names[item.item]
        r.ap.received_items = {0: NetworkItem(6, 10, 2, 1), 1: NetworkItem(7, 11, 2, 1)}
        r.ap.bulk_notices = []
        r.state.update(apply_queue=[0, 1], presentation_completed=[0, 1])

        class Catalog:
            def skip_sizes(self):
                return [1, 2]

            def has_variant(self, name, variant):
                return name == "Remote Bomb (Hebra)" and variant == "upgraded"

            def steps(self, name, before, variant=""):
                step = {"entry": "APD", "quiet_entry": "APD_Q", "mutations": []}
                return [step, step] if variant == "upgraded" else [step]
        backend.catalog = Catalog()
        while r.state["apply_queue"]:
            asyncio.run(r._apply_one_received_native())
            r.state["apply_queue"] = [i for i in range(2) if i >= r.cursor >> 8]
        self.assertEqual([(c.index, c.step, c.skip, c.variant) for c in backend.commands],
                         [(0, 0, 1, ""), (1, 0, 0, "upgraded"), (1, 1, 0, "upgraded")])
        self.assertEqual(notes, ["{1}Remote Bomb+{/} comes with your first Remote Bomb",
                                 "{1}Remote Bomb+{/} given with it"])

    def plus_runtime(self, order):
        """The received items in `order`, with the real count of the copies received before."""
        r, backend = self.bulk_runtime()
        rune = "Progressive Remote Bomb"
        r.game.item_map = {"Remote Bomb+": {"delivery": {"kind": "rune_upgrade", "rune": rune}},
                           "Remote Bomb (Hebra)": {"delivery": {"kind": "regional_rune", "rune": rune}},
                           "Remote Bomb (Lake)": {"delivery": {"kind": "regional_rune", "rune": rune}}}
        ids = {name: number for number, name in enumerate(r.game.item_map, start=6)}
        r.ap.item_name = lambda item: {v: k for k, v in ids.items()}[item.item]
        r.ap.received_items = {i: NetworkItem(ids[name], 10 + i, 2, 1) for i, name in enumerate(order)}
        r.ap.bulk_notices = []
        del r._received_before
        r._journal_note = lambda markup, tag=None: None
        r.state.update(apply_queue=list(range(len(order))), presentation_completed=list(range(len(order))))

        class Catalog:
            def skip_sizes(self):
                return [1]

            def has_variant(self, name, variant):
                return name.startswith("Remote Bomb (") and variant == "upgraded"

            def steps(self, name, before, variant=""):
                step = {"entry": "APD", "quiet_entry": "APD_Q", "mutations": []}
                return [step, step] if variant == "upgraded" else [step]
        backend.catalog = Catalog()
        while r.state["apply_queue"]:
            asyncio.run(r._apply_one_received_native())
            r.state["apply_queue"] = [i for i in range(len(order)) if i >= r.cursor >> 8]
        return [(c.index, c.skip, c.variant, c.received_before) for c in backend.commands if c.step == 0]

    def test_a_plus_after_its_rune_is_given_as_it_comes(self):
        self.assertEqual(self.plus_runtime(["Remote Bomb (Hebra)", "Remote Bomb+"]),
                         [(0, 0, "", 0), (1, 0, "", 0)])

    def test_the_second_copy_after_a_plus_is_only_a_region_more(self):
        self.assertEqual(self.plus_runtime(["Remote Bomb+", "Remote Bomb (Hebra)", "Remote Bomb (Lake)"]),
                         [(0, 1, "", 0), (1, 0, "upgraded", 0), (2, 0, "", 1)])

    def test_after_our_goal_a_rune_copy_with_nothing_left_to_give_is_passed_and_named(self):
        r, backend = self.bulk_runtime()
        rune = "Progressive Remote Bomb"
        regional = {"delivery": {"kind": "regional_rune", "rune": rune}}
        r.game.item_map = {"Remote Bomb (Hebra)": regional, "Remote Bomb (Lake)": regional,
                           "Remote Bomb (Faron)": regional}
        order = ["Remote Bomb (Hebra)", "Remote Bomb (Lake)", "Korok Seed", "Remote Bomb (Faron)"]
        ids = {name: number for number, name in enumerate(order, start=6)}
        r.ap.item_name = lambda item: {v: k for k, v in ids.items()}[item.item]
        r.ap.received_items = {i: NetworkItem(ids[name], 10 + i, 2, 0 if name == "Korok Seed" else 1)
                               for i, name in enumerate(order)}
        r.ap.received_at = {i: 100.0 for i in range(4)}
        r.ap.bulk_notices = [(100.5, None)]
        r.state.update(goal_sent=True, apply_queue=list(range(4)), presentation_completed=list(range(4)))

        class Catalog:
            def skip_sizes(self):
                return [1, 2, 4]

            def has_variant(self, name, variant):
                return False

            def steps(self, name, before, variant=""):
                if name.startswith("Remote Bomb (") and before:
                    return [{"entry": "APD_1", "mutations": [{"kind": "already_owned"}]}]
                return [{"entry": "APD_0", "quiet_entry": "APD_0Q", "mutations": [{"kind": "rune_download"}]}]
        backend.catalog = Catalog()
        r._mark_bulk()
        while r.state["apply_queue"]:
            asyncio.run(r._apply_one_received_native())
            r.state["apply_queue"] = [i for i in range(4) if i >= r.cursor >> 8]
        self.assertEqual([(c.index, c.skip) for c in backend.commands], [(0, 0), (1, 2), (3, 1)])
        self.assertEqual(r.state["skipped_count"], 1)
        self.assertEqual(r.state["bulk_batch"], order[:2] + order[3:])

    def test_before_our_goal_nothing_is_skipped(self):
        r, backend = self.bulk_runtime()
        r.ap.bulk_notices = [(99.0, None)]
        backend.catalog.skip_sizes = lambda: [1, 2]
        r._mark_bulk()
        self.assertEqual(r.state["bulk_own"], [])
        self.assertEqual(r._skip_run(0, 0), 0)

    def test_after_our_goal_another_worlds_release_is_given_whole(self):
        # Only our own collect or release is passed over: world 2's comes as before.
        r, backend = self.bulk_runtime()
        r.state.update(goal_sent=True)
        backend.catalog.skip_sizes = lambda: [1, 2, 4]
        r._mark_bulk()
        self.assertEqual(r.state["bulk_own"], [])
        while r.state["apply_queue"]:
            asyncio.run(r._apply_one_received_native())
            r.state["apply_queue"] = [i for i in range(5) if i >= r.cursor >> 8]
        self.assertEqual([c.skip for c in backend.commands], [0] * len(backend.commands))
        self.assertEqual(sorted({c.index for c in backend.commands}), [0, 1, 2, 3, 4])
        self.assertEqual(int(r.state.get("skipped_count", 0)), 0)

    def test_released_items_come_quietly_then_one_summary(self):
        r, backend = self.bulk_runtime()
        r.ap.bulk_notices = [(99.0, None)]
        r._mark_bulk()
        r.state["apply_queue"] = [0, 1, 3]
        for _ in range(2):
            asyncio.run(r._apply_one_received_native())
            r.state["apply_queue"].pop(0)
        r._flush_replay_summary()
        self.assertEqual([c.quiet for c in backend.commands], [True, True])
        self.assertEqual(r.state["summary_queue"], [{
            "key": "summary/1", "title": "Items received", "lines": ["Zora Set, Korok Seed"]}])
        self.assertEqual(r.state.get("replay_batch", []), [])

    def test_the_journal_says_once_that_released_items_are_coming(self):
        r, _backend = self.bulk_runtime()
        notes = []
        r._journal_note = lambda markup, tag=None: notes.append(markup)
        r.ap.bulk_notices = [(99.0, None)]
        r._mark_bulk()
        r.state["apply_queue"] = [0, 1, 3]
        for _ in range(2):
            asyncio.run(r._apply_one_received_native())
            r.state["apply_queue"].pop(0)
        self.assertEqual(notes, ["{1}2 items{/} of a release on their way, listed once all are given"])

    def test_a_trap_between_released_items_does_not_split_the_summary(self):
        r, backend = self.bulk_runtime()
        items = r.ap.received_items
        items[1], items[3] = items[3], items[1]      # the trap at 1, between two items
        r.ap.received_at[2] = 100.0
        r.ap.bulk_notices = [(99.0, None)]
        r._mark_bulk()
        r.state["apply_queue"] = [0, 1, 2]
        for _ in range(3):
            asyncio.run(r._apply_one_received_native())
            r.state["apply_queue"].pop(0)
            r._flush_replay_summary()
        self.assertEqual([c.quiet for c in backend.commands], [True, False, True])
        self.assertEqual(r.state["summary_queue"], [{
            "key": "summary/1", "title": "Items received", "lines": ["Zora Set, Korok Seed"]}])

    def test_an_item_without_a_window_of_its_own_is_named_too(self):
        r, backend = self.bulk_runtime()
        r.ap.bulk_notices = [(99.0, None)]
        r._mark_bulk()
        r.deliveries.backend.catalog = type("C", (), {
            "data": {"flow": "Demo007_1"},
            "steps": lambda self, name, before: [{"entry": "APD", "flow": "OperationGuide",
                                                  "mutations": []}]})()
        r.state["apply_queue"] = [0, 1]
        for _ in range(2):
            asyncio.run(r._apply_one_received_native())
            r.state["apply_queue"].pop(0)
        r._flush_replay_summary()
        self.assertEqual(r.state["summary_queue"][0]["lines"], ["Zora Set, Korok Seed"])

    def test_a_released_item_has_no_line_nor_window(self):
        r, _backend = self.bulk_runtime()
        r._mark_bulk()
        line = {"kind": "ItemSend", "receiving": 1, "sender": 2,
                "nodes": [{"type": "item_id", "text": "1"}, {"type": "location_id", "text": "10"}]}
        other = dict(line, sender=3, nodes=[{"type": "item_id", "text": "3"},
                                            {"type": "location_id", "text": "11"}])
        r.state["message_queue"] = [line, other]
        self.assertEqual(r._received_announcement(0), "skip")
        self.assertEqual(r.state["message_queue"], [other])
        self.assertTrue(r._bulk_line(line))
        self.assertFalse(r._bulk_line(other))


class RoomRecordTests(unittest.TestCase):
    """A new client state (another PC, a deleted data folder) in a room where
    another state already gave items: they come back as after a reload."""

    def fresh(self, room):
        r, backend = runtime()
        r.state.update(delivered_high=0, presentation_completed=[], shown=[],
                       display_queue=[0, 1, 2], location_display_queue=[154])
        r.ap.slot = 1
        r.ap.received_items = dict(r.ap.received_items)
        r.ap.received_items[0] = NetworkItem(1, 154, 1, 0)    # found in this world
        r.ap.room_delivered_high = room
        r.logs = []
        r.log = r.logs.append
        stored = []

        async def store(value):
            stored.append(value)
            r.ap.room_delivered_high = value
        r.ap.store_delivered_high = store
        r.game = type("G", (), {"delivery_block_reason": ""})()
        return r, backend, stored

    def test_items_another_state_gave_come_back_quietly_without_their_windows(self):
        r, backend, stored = self.fresh(2)
        asyncio.run(r._sync_room_delivery_record())
        self.assertEqual(r.state["delivered_high"], 2)
        self.assertEqual(r.state["display_queue"], [2])      # no AP window for 0 and 1
        self.assertEqual((r.state["shown"], r.state["presentation_completed"]), ([0, 1], [0, 1]))
        # Its location was shown with it: checked again in the new save, no window.
        self.assertEqual((r.state["location_shown"], r.state["location_display_queue"]), ([154], []))
        for _ in range(2):
            asyncio.run(r._apply_one_received_native())
            r.state["apply_queue"].pop(0)
            r._flush_replay_summary()
        self.assertEqual([c.quiet for c in backend.commands], [True, True])
        self.assertEqual(r.state["summary_queue"], [{
            "key": "summary/1", "title": "Items restored", "lines": ["Zora Set"]}])
        asyncio.run(r._apply_one_received_native())          # index 2: its window first
        self.assertEqual(len(backend.commands), 2)
        self.assertEqual(stored, [])

    def test_nothing_is_given_before_the_room_record_is_read(self):
        r, backend, _stored = self.fresh(None)
        self.assertFalse(r._room_record_read())
        asyncio.run(r._sync_room_delivery_record())
        asyncio.run(r._apply_one_received_native())
        self.assertEqual(backend.commands, [])
        self.assertIn("room's record", r.game.delivery_block_reason)
        self.assertEqual(r.state["display_queue"], [0, 1, 2])

    def test_a_state_ahead_of_the_room_raises_its_record(self):
        r, _backend, stored = self.fresh(1)
        r.state["delivered_high"] = 3
        asyncio.run(r._sync_room_delivery_record())
        self.assertEqual(stored, [3])
        self.assertEqual(r.state["display_queue"], [0, 1, 2])  # its own projection untouched
        asyncio.run(r._sync_room_delivery_record())
        self.assertEqual(stored, [3])                         # once, until it moves again
        r.state["delivered_high"] = 4
        asyncio.run(r._sync_room_delivery_record())
        self.assertEqual(stored, [3, 4])
        # Told once a connection: the test's proof that the room got it.
        self.assertEqual(r.logs, ["room's record of the items given raised to #3"])


if __name__ == "__main__":
    unittest.main()
