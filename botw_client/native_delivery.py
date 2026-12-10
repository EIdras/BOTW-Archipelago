"""Cemu backend for generated, transaction-safe deliveries."""
from __future__ import annotations

from contextlib import nullcontext
import json
from pathlib import Path
import time
import zlib

from .backend import (
    BackendContractError,
    DeliveryCheckpoint,
    DeliveryCommand,
    DeliveryResult,
    DeliveryStatus,
)
from .rune_selection import equip_requirement, select_requirement


ROOT = Path(__file__).resolve().parent.parent
VERIFIED_BUILD = "8113c2ef27302dd8"
DEFAULT_CATALOG = (ROOT / ".build" / "ledger-validation" / VERIFIED_BUILD
                   / "delivery_catalog.json")
CURSOR_HASH = zlib.crc32(b"APReceivedCursor") & 0xFFFFFFFF
TOKEN_HASH = zlib.crc32(b"APSeedToken") & 0xFFFFFFFF
REJECT_HASH = zlib.crc32(b"APDeliveryRejectCounter") & 0xFFFFFFFF
GUARD_HASH = zlib.crc32(b"SaveProhibition") & 0xFFFFFFFF
# Frames left to the event that just committed to close. Its commit comes
# before GuardOFF and the event's own teardown; a request placed meanwhile was
# accepted and never ran (a step requested one frame after the previous commit,
# a Fairy requested 38 frames after a Heart Container's commit).
SETTLE_FRAMES = 90
# After a silent twin, the next step can come sooner: its entry neither pauses
# nor opens a window, and is over a few frames after its commit (see
# PICKUP_SETTLE_FRAMES). Many of them in a row: the items of a release.
QUIET_SETTLE_FRAMES = 20
# The longest wait for an accepted entry's commit, a window left open included.
COMMIT_LIMIT = 600.0
# The entry raises its reject counter, then shows the game's "pouch full"
# message: the client sees the rejection as the message opens. A drop waits
# for it to close, Link back in the world for DROP_SETTLE_SECONDS, at most
# DROP_WAIT_SECONDS; asked at once, it was refused, and the entry asked again
# showed the message again, in a loop (seen in play).
DROP_WAIT_SECONDS = 15.0
DROP_SETTLE_SECONDS = 0.5
# A wait for a commit says in the client's log, this often, what holds it.
WAIT_REPORT_SECONDS = 60.0
# The longest wait for the event manager to be free, Link in the world: the
# longest event measured so, a shrine lift, ran 15.8 s.
EVENT_WAIT_SECONDS = 60.0
# The game's pickup notification (the list on the right), as a real pickup asks
# for it: 0x03073C2C(SafeString* actor name) opens the PickUpWin screen and adds
# the line, with the game's duration.
# Demo_OpenPickup calls it too (its action, 0x02354048), but from our event it
# showed nothing; from the per-frame invoker, with Link in the world, it shows
# (measured). r3 = 1 once the screen took it.
SHOW_PICKUP = 0x03073C2C
SAFESTRING_VTABLE = 0x10263910     # {const char*, vtable}, as itemGet takes a name
PICKUP_NAME_ROOM = 0x38            # the name, then the SafeString, in the cave's 64-byte name buffer
# Frames after the commit before the notification: its entry (silent, quiet
# flowchart) is over a few frames after its guard is down.
PICKUP_SETTLE_FRAMES = 10


class NativeDeliveryCatalog:
    """Resolve one AP item/sub-step to an immutable generated EventFlow entry."""

    def __init__(self, source=DEFAULT_CATALOG):
        self.path = Path(source)
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"native catalog unreadable ({self.path}): {exc}") from exc
        if (self.data.get("schema") != 1 or self.data.get("cursor") !=
                "(received_index << 8) | step" or not self.data.get("flow")
                or not isinstance(self.data.get("items"), dict)):
            raise ValueError("unknown native catalog format")
        binding = self.data.get("binding")
        if binding is not None and (
                not isinstance(binding, dict)
                or not binding.get("entry")
                or not isinstance(binding.get("seed_token"), int)
                or not 0 < binding["seed_token"] <= 0x7FFFFFFF
                or binding.get("requires_cursor") != 0
                or binding.get("requires_token") != 0):
            raise ValueError("inconsistent native binding metadata")

    def binding(self) -> dict | None:
        value = self.data.get("binding")
        return dict(value) if value is not None else None

    def quest_entries(self) -> tuple[str, str] | None:
        """(start, finish): the seed pack's entries of the Archipelago quest
        (botw_patch/ap_quest.py), or None in a pack before it."""
        value = self.data.get("quest")
        if not isinstance(value, dict) or not value.get("start") or not value.get("finish"):
            return None
        return str(value["start"]), str(value["finish"])

    def status_entry(self) -> str | None:
        """The Archipelago key item entry of a pack before the quest (0.1)."""
        value = self.data.get("status_item")
        return str(value["entry"]) if isinstance(value, dict) and value.get("entry") else None

    def death_link_entry(self) -> tuple[str, str] | None:
        """(flow, entry) of the pack's DeathLink entry (botw_patch/death_link.py)."""
        value = self.data.get("death_link")
        if not isinstance(value, dict) or not value.get("entry") or not value.get("flow"):
            return None
        return str(value["flow"]), str(value["entry"])

    def pedestal_entry(self) -> tuple[str, str, tuple[str, ...]] | None:
        """(flow, entry, flags) of the pack's entry closing the Master Sword's
        pedestal (botw_patch/pedestal.py); None for a pack built before it."""
        value = self.data.get("pedestal")
        if not isinstance(value, dict) or not value.get("entry") or not value.get("flow"):
            return None
        return str(value["flow"]), str(value["entry"]), tuple(str(f) for f in value.get("flags", ()))

    def chest_removal(self) -> tuple[str, str] | None:
        """(flow, entry prefix) of the quiet entries that take a chest's AP item
        out of the pouch (botw_patch/chests.py: prefix + its number on 4 digits);
        None for a pack without chests."""
        value = self.data.get("chests")
        if not isinstance(value, dict) or not value.get("entry_prefix") or not value.get("flow"):
            return None
        return str(value["flow"]), str(value["entry_prefix"])

    def chest_holds_item(self, number: int) -> bool:
        """Whether the pack put the chest numbered `number` its AP item (its
        catalog's held ranges, botw_patch/chests.py): a shrine's keeps its treasure."""
        if self.chest_removal() is None:
            return False
        held = self.data["chests"].get("held", ())
        return any(int(first) <= number <= int(last) for first, last in held)

    def death_link_flag(self) -> str | None:
        """The volatile flag the DeathLink entry leaves set on the deaths it causes."""
        value = self.data.get("death_link")
        return str(value["flag"]) if isinstance(value, dict) and value.get("flag") else None

    def downpour_flag(self) -> str | None:
        """The volatile flag that marks a downpour (botw_patch/downpour.py)."""
        value = self.data.get("downpour")
        return str(value["flag"]) if isinstance(value, dict) and value.get("flag") else None

    def attacker_names(self) -> dict[str, str]:
        """{actor: English name} of what can kill Link, from the player's game files."""
        value = self.data.get("death_link")
        names = value.get("attackers") if isinstance(value, dict) else None
        return {str(k): str(v) for k, v in names.items()} if isinstance(names, dict) else {}

    def steps(self, item_name: str, received_before: int = 0, variant: str = "") -> list[dict]:
        item = self.data["items"].get(item_name)
        if item is None:
            reason = self.data.get("unsupported", {}).get(item_name,
                                                           "item missing from the catalog")
            raise KeyError(f"{item_name}: {reason}")
        variants = item.get("variants", {})
        if variant:
            if variant not in variants:
                raise ValueError(f"{item_name}: no {variant} variant")
            selected = variants[variant]
        elif "default" in variants:
            selected = variants["default"]
        else:
            tiers = sorted(int(key) for key in variants if key.isdigit())
            if not tiers:
                raise ValueError(f"{item_name}: no native variant")
            selected = variants[str(min(received_before, tiers[-1]))]
        if not isinstance(selected, list) or not selected:
            raise ValueError(f"{item_name}: empty native plan")
        count = len(selected)
        for number, step in enumerate(selected):
            if (step.get("step") != number or step.get("step_count") != count
                    or not step.get("entry") or not step.get("mutations")):
                raise ValueError(f"{item_name}: inconsistent step metadata")
        return selected

    def has_variant(self, item_name: str, variant: str) -> bool:
        return variant in self.data["items"].get(item_name, {}).get("variants", {})

    def skip_sizes(self) -> list[int]:
        """How many items one skip entry passes at once (a catalogue before them: none)."""
        return sorted(int(size) for size in self.data.get("skip", {}))

    def resolve(self, command: DeliveryCommand) -> tuple[str, dict]:
        if command.skip:
            step = self.data.get("skip", {}).get(str(command.skip))
            if step is None:
                raise BackendContractError(f"no catalog entry skipping {command.skip} items")
        else:
            steps = self.steps(command.item_name, command.received_before, command.variant)
            if command.step_count != len(steps) or command.step >= len(steps):
                raise BackendContractError(
                    f"{command.item_name}: command {command.step}/{command.step_count}, "
                    f"catalog {len(steps)} steps")
            step = steps[command.step]
        if int(step.get("cursor_delta", -1)) != command.next_cursor - command.cursor:
            raise BackendContractError(
                f"{command.item_name}: invalid catalog cursor delta")
        return str(self.data["flow"]), step


class CemuNativeDeliveryBackend:
    """Submit exactly once, then derive the outcome from BOTW's live ledger.

    A seed-specific catalog may bind a zero ledger through a guarded native
    EventFlow setter. Foreign tokens are always refused.
    """

    def __init__(self, game, seed: str, slot: int, token: int, *,
                 catalog=DEFAULT_CATALOG, request=None, lock_factory=None,
                 commit_timeout: float = 30.0, poll_seconds: float = 0.05,
                 safe=None, in_world=None, event_free=None, report=None):
        if not seed or not isinstance(slot, int) or not 0 < token <= 0x7FFFFFFF:
            raise ValueError("invalid native AP identity")
        self.game = game
        self.seed = seed
        self.slot = slot
        self.token = token
        self.catalog = (catalog if isinstance(catalog, NativeDeliveryCatalog)
                        else NativeDeliveryCatalog(catalog))
        self._request = request
        self._lock_factory = lock_factory
        self.commit_timeout = commit_timeout
        self.poll_seconds = poll_seconds
        self._safe = safe
        self._in_world = in_world
        self._event_free = event_free
        self._event_busy_since, self._event_busy_reported = None, False
        self._report = report
        self._committed_at = None
        # Frames the event that committed last needs to close (SETTLE_FRAMES).
        self._settle = SETTLE_FRAMES

    def _frame(self):
        tick = getattr(self.game, "frame_tick", None)
        try:
            return int(tick()) if tick else None
        except Exception:  # noqa: BLE001 - unreadable counter: no settle known
            return None

    def _frames_since_commit(self):
        """Frames of 1/30 s, the game's time, since the last commit: the cave's
        frames weighted by the game's delta (FPS++ at 60: two of x0.50 make one),
        so that a settle lasts as long at any pace; never fewer than counted."""
        now = self._frame()
        if self._committed_at is None or now is None:
            return None
        from .game_pace import delta_or_one
        return int(((now - self._committed_at) & 0xFFFFFFFF) * min(delta_or_one(self.game), 1.0))

    def _read_s32(self, hash_u32: int) -> int:
        live = getattr(self.game, "live", None)
        if live is None:
            raise RuntimeError("live GameData unavailable")
        value = live.get(hash_u32, "s32")
        if value is None:
            raise RuntimeError(f"native s32 flag not found ({hash_u32:08x})")
        return int(value)

    def _state(self) -> tuple[int, int, int]:
        return (self._read_s32(TOKEN_HASH), self._read_s32(CURSOR_HASH),
                self._read_s32(REJECT_HASH))

    def _guard(self) -> bool:
        live = getattr(self.game, "live", None)
        if live is None:
            raise RuntimeError("live GameData unavailable")
        value = live.get(GUARD_HASH, "bool")
        if value is None:
            raise RuntimeError("native save guard not found")
        return bool(value)

    def _busy(self) -> bool:
        """An entry running (its save guard up), or Link out of the world (a
        window, a menu, a dialogue); unreadable counts as busy."""
        try:
            return self._guard() or not self._link_in_world()
        except Exception:  # noqa: BLE001 - a loading: not idle
            return True

    def show_pickup(self, actor: str) -> bool | None:
        """The game's pickup notification for `actor`, nothing given: True
        shown, False not now (an entry closing, Link out of the world: ask
        again), None refused by the game."""
        raw = actor.encode("ascii") + b"\0"
        if len(raw) > PICKUP_NAME_ROOM:
            raise ValueError(f"actor name too long for the notification: {actor}")
        since = self._frames_since_commit()
        if self._busy() or (since is not None and since < PICKUP_SETTLE_FRAMES):
            return False
        _request, lock_factory = self._dependencies()
        process, cave = self.game.process, self.game.cave
        try:
            with (lock_factory(int(process.pid)) if lock_factory else nullcontext()):
                name = cave.guest(cave.name_buf)
                process.write(cave.name_buf, raw.ljust(PICKUP_NAME_ROOM, b"\0")
                              + name.to_bytes(4, "big") + SAFESTRING_VTABLE.to_bytes(4, "big"))
                before = int.from_bytes(process.read(cave.call_n, 4), "big")
                cave.call_pf(SHOW_PICKUP, name + PICKUP_NAME_ROOM)
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    if int.from_bytes(process.read(cave.call_n, 4), "big") != before:
                        return int.from_bytes(process.read(cave.call_ret, 4), "big") == 1 or None
                    time.sleep(0.01)
        except Exception:  # noqa: BLE001 - invoker busy or unreadable: not now
            return False
        return False

    def checkpoint(self) -> DeliveryCheckpoint:
        token, cursor, _ = self._state()
        binding = self.catalog.binding()
        if binding is not None and binding["seed_token"] != self.token:
            return DeliveryCheckpoint(f"catalog:{binding['seed_token']}", -1, cursor)
        if token == self.token:
            return DeliveryCheckpoint(self.seed, self.slot, cursor)
        return DeliveryCheckpoint(f"token:{token}", -1, cursor)

    def checked_locations(self) -> set[int]:
        return set()

    def _ready(self) -> bool:
        predicate = self._safe or getattr(self.game, "safe_for_delivery", None)
        try:
            return bool(predicate and predicate())
        except Exception:
            return False

    def _link_in_world(self) -> bool:
        try:
            return bool((self._in_world or self.playing)())
        except Exception:  # noqa: BLE001 - unreadable: not yet
            return False

    # Every event request waits for Link in the world, asked again inside the
    # invoker's lock, just before the request. A fast travel is an event
    # (Demo005_0), then a fade, then the change of scene, which waits for the
    # event manager to be free: an entry accepted in the frames between the
    # event's end and that change held the manager, the scene never changed,
    # and the game stayed on the loading screen (measured). The delivery gate
    # (safe_for_delivery) sees neither the fade nor the loading; this does, from
    # the fade on, ~46 frames before those frames.
    NOT_IN_WORLD = "Link not in the world (a menu, a dialogue, a fade or a loading)"
    EVENT_RUNNING = "an event running (a fast travel, a shrine lift...)"

    def _no_event_running(self) -> bool:
        """Every event request waits, too, for the game's event manager to run
        no event, asked inside the invoker's lock. Link is in the world during
        a fast travel's departure (Demo005_0) and a shrine lift; an entry
        accepted then is dropped at that event's end, never run, and the client
        waited COMMIT_TIMEOUT to ask again (measured). Unreadable: not now.
        Busy EVENT_WAIT_SECONDS on end with Link in the world, an event that
        never ends (never measured): the request goes ahead, logged."""
        try:
            if self._event_free is not None:
                free = bool(self._event_free())
            else:
                from tools.cemu.autonomous_eventflow import event_running
                free = not event_running(self.game.process, self.game.cave.base)
        except Exception:  # noqa: BLE001 - unreadable: not now
            return False
        now = time.monotonic()
        if free:
            self._event_busy_since = None
            return True
        if self._event_busy_since is None:
            self._event_busy_since, self._event_busy_reported = now, False
        if now - self._event_busy_since < EVENT_WAIT_SECONDS:
            return False
        if self._report and not self._event_busy_reported:
            self._event_busy_reported = True
            self._report(f"event manager busy for {now - self._event_busy_since:.0f} s "
                         "with Link in the world: requesting anyway")
        return True

    def _wait_reason(self, guard) -> str:
        """What holds a wait for a commit, for the client's log."""
        if guard is None:
            return "save guard unreadable (a loading?)"
        if guard:
            return "the entry is running (save guard up)"
        if self._in_world is None:
            try:
                from tools.cemu.presentation_ready import diagnose, summary
                return "Link not playing: " + summary(diagnose(
                    self.game.process, self.game.cave, self._playing_flags, allow_hudless=True))
            except Exception as exc:  # noqa: BLE001 - a diagnosis only
                return f"Link not playing (undiagnosed: {exc})"
        return "Link not playing"

    def _dependencies(self):
        request = self._request
        lock_factory = self._lock_factory
        if request is None:
            from tools.cemu.autonomous_eventflow import request
        if lock_factory is None:
            from .invoker_turn import publisher_turn
            lock_factory = publisher_turn
        return request, lock_factory

    def bind_session(self) -> DeliveryResult:
        """Persistently bind an untouched zero ledger to this AP identity."""
        token, cursor, _ = self._state()
        binding = self.catalog.binding()
        if binding is not None and binding["seed_token"] != self.token:
            return DeliveryResult(
                DeliveryStatus.SESSION_MISMATCH, cursor,
                f"catalog built for {binding['seed_token']}, token {self.token}")
        if token == self.token:
            return DeliveryResult(DeliveryStatus.ALREADY_APPLIED, cursor)
        if token != 0 or cursor != 0:
            return DeliveryResult(
                DeliveryStatus.SESSION_MISMATCH, cursor,
                f"BOTW ledger {token}/{cursor}; binding requires 0/0")
        if binding is None:
            return DeliveryResult(
                DeliveryStatus.SESSION_MISMATCH, cursor,
                "catalog without a native binding entry")
        if not self._ready():
            return DeliveryResult(
                DeliveryStatus.DEFERRED, cursor,
                getattr(self.game, "delivery_block_reason", "game busy"))
        # The title screen passes the delivery gate (Link "alive", saving
        # allowed, the game running), and accepts the binding entry, which
        # never runs there: a binding waits for Link in the world.
        if not self._link_in_world():
            return DeliveryResult(DeliveryStatus.DEFERRED, cursor, "waiting for Link in the world")

        request, lock_factory = self._dependencies()
        evidence = {}
        try:
            pid = int(self.game.process.pid)
            lock = lock_factory(pid) if lock_factory else nullcontext()
            with lock:
                if not self._link_in_world():
                    return DeliveryResult(DeliveryStatus.DEFERRED, cursor, "waiting for Link in the world")
                if not self._no_event_running():
                    return DeliveryResult(DeliveryStatus.DEFERRED, cursor, self.EVENT_RUNNING)
                try:
                    result = request(
                        self.game.process, self.game.cave, 0,
                        lambda value: evidence.update(value), custom_text=False,
                        flow=self.catalog.data["flow"], entry=binding["entry"])
                except Exception:
                    if evidence.get("status") in (None, "preflight", "not_ready"):
                        return DeliveryResult(
                            DeliveryStatus.DEFERRED, cursor,
                            "binding invoker not ready")
                    raise
                native_return = result.get("native_return")
                if native_return == 0:
                    token_now, cursor_now, _ = self._state()
                    if token_now != 0 or cursor_now != 0:
                        raise BackendContractError(
                            "ledger changed after an explicit binding refusal")
                    return DeliveryResult(
                        DeliveryStatus.DEFERRED, cursor_now,
                        "native binding explicitly refused")
                if native_return != 1:
                    return DeliveryResult(
                        DeliveryStatus.UNCERTAIN, cursor,
                        "unknown native binding acknowledgement")

                deadline = time.monotonic() + self.commit_timeout
                while time.monotonic() < deadline:
                    token_now, cursor_now, _ = self._state()
                    guard_now = self._guard()
                    if token_now == self.token and cursor_now == 0 and not guard_now:
                        return DeliveryResult(DeliveryStatus.APPLIED, cursor_now)
                    if cursor_now != 0 or token_now not in (0, self.token):
                        return DeliveryResult(
                            DeliveryStatus.UNCERTAIN, cursor_now,
                            f"ledger diverged during binding: {token_now}/{cursor_now}")
                    time.sleep(self.poll_seconds)
        except BackendContractError:
            raise
        except Exception as exc:
            # Once the native request was prepared, retrying could execute the
            # setter twice. Reconcile a completed write from the durable flags;
            # otherwise quarantine the result for the caller to stop safely.
            try:
                token_now, cursor_now, _ = self._state()
                guard_now = self._guard()
            except Exception:
                token_now, cursor_now, guard_now = token, cursor, True
            if token_now == self.token and cursor_now == 0 and not guard_now:
                return DeliveryResult(
                    DeliveryStatus.APPLIED, cursor_now,
                    f"binding committed despite an observation error: {exc}")
            return DeliveryResult(
                DeliveryStatus.UNCERTAIN, cursor_now,
                f"binding outcome unknown: {exc}")
        # Accepted, yet never run (seen at a new game's start, Link in the
        # world): the ledger still 0/0 and no entry holding the guard. Asking
        # again is safe, since the entry writes only on a 0/0 ledger: should the
        # first request still run, the second changes nothing.
        try:
            token_now, cursor_now, _ = self._state()
            idle = not self._guard()
        except Exception:  # noqa: BLE001 - unreadable: not asked again
            token_now, cursor_now, idle = token, cursor, False
        if token_now == 0 and cursor_now == 0 and idle:
            return DeliveryResult(
                DeliveryStatus.DEFERRED, cursor_now,
                "binding entry accepted but not run; asking again")
        return DeliveryResult(
            DeliveryStatus.UNCERTAIN, cursor,
            "binding entry accepted without an observed commit")

    def _refresh_rune_icon(self, step: dict, equip: int | None) -> str:
        """After a rune's "+" (its rune now in hand), have the HUD ask its icon
        again: it keeps the base one otherwise (botw_client/rune_icon.py)."""
        from .rune_icon import UPGRADE_FLAGS
        if equip is None or not any(m.get("kind") == "rune_power_up"
                                    or (m.get("kind") == "set_bool" and m.get("target") in UPGRADE_FLAGS)
                                    for m in step.get("mutations", ())):
            return ""
        refresh = getattr(self.game, "refresh_rune_icon", None)
        if refresh is None:
            return ""
        try:
            return refresh(equip)
        except Exception as exc:  # noqa: BLE001 - the commit is already durable
            return f"rune icon not refreshed: {type(exc).__name__}: {exc}"

    def _sync_selection(self, equip: int | None, selection: int | None = None) -> str:
        """After a commit that selected a rune, make the live game show it; or,
        for a rune selected only when none is in hand (the Master Cycle Zero),
        have the game select it then.

        The save is already coherent: whatever happens here, the step stays
        APPLIED and is never replayed. See botw_client/rune_selection.py.
        """
        if equip is None and selection is None:
            return ""
        sync = getattr(self.game, "sync_rune_selection", None)
        if sync is None:
            return "rune selection not synchronized: the game lacks this capability"
        try:
            if equip is None:
                return sync(select_if_none=selection).summary()
            return sync(equip).summary()
        except Exception as exc:  # noqa: BLE001 - the commit is already durable
            return f"rune selection not synchronized: {type(exc).__name__}: {exc}"

    def request_quest(self, finish: bool = False) -> bool | None:
        """Ask the quest's start (or finish) entry: True once the game took the
        request, False when it is to be asked again later, None when the pack
        has no quest. No cursor: each entry raises its flag only when it is
        down, harmless twice."""
        entries = self.catalog.quest_entries()
        if entries is None:
            return None
        return self._request_once(self.catalog.data["flow"], entries[1 if finish else 0]) is not False

    def request_status_item(self) -> bool | None:
        """Ask the idempotent key item entry once: True once the game took the
        request, False when it is to be asked again later, None when the pack
        has no such entry. No cursor: the entry grants the item only when the
        pouch does not hold it."""
        entry = self.catalog.status_entry()
        if entry is None:
            return None
        # Accepted or unknown: the entry is harmless twice.
        return self._request_once(self.catalog.data["flow"], entry) is not False

    def request_pedestal_close(self) -> bool | None:
        """Ask the pack's entry closing the pedestal: True once the game took
        the request, False when it is to be asked again later, None when the
        pack has no such entry. Setting its flags twice is harmless."""
        found = self.catalog.pedestal_entry()
        if found is None:
            return None
        return self._request_once(found[0], found[1]) is not False

    def request_death(self) -> bool | None:
        """Kill Link through the pack's DeathLink entry: True once the game took
        the request, False when it is to be asked again later, None when the
        pack has no such entry. An unknown outcome counts as taken: a death
        requested twice would kill twice. Asked only while Link is free, as a
        delivery, and armed: the game may still take the entry during an event
        (a cutscene, a shrine's terminal) and run it at its end, where a hit
        would freeze Link; the client then takes the arming back (runtime)."""
        found = self.catalog.death_link_entry()
        if found is None:
            return None
        if self._busy():
            self.death_wait_reason = "Link not free (a menu, a dialogue, an event, a loading)"
            return False
        self._set_death_flag("armed", True)
        self._set_death_flag("skipped", False)
        taken = self._request_once(*found) is not False
        if not taken:
            self.death_wait_reason = "the game did not take the request"
            self._set_death_flag("armed", False)
        return taken

    def _death_flag_name(self, key: str) -> str | None:
        value = self.catalog.data.get("death_link")
        return str(value[key]) if isinstance(value, dict) and value.get(key) else None

    def _set_death_flag(self, key: str, value: bool) -> None:
        """Write the entry's volatile flag `key` (catalog "armed", "skipped"),
        live; nothing for a pack without it. Raises when it does not read back."""
        name = self._death_flag_name(key)
        live = getattr(self.game, "live", None)
        if name is None or live is None:
            return
        flag = zlib.crc32(name.encode()) & 0xFFFFFFFF
        if not live.set(flag, value, "bool") or bool(live.get(flag, "bool")) != value:
            raise RuntimeError(f"{name}: not written")

    def death_link_state(self) -> tuple[bool, bool, bool] | None:
        """(armed, flag, skipped) of the DeathLink entry, or None: a pack
        without the arming (botw_patch/death_link.py)."""
        names = [self._death_flag_name(key) for key in ("armed", "flag", "skipped")]
        live = getattr(self.game, "live", None)
        if None in names or live is None:
            return None
        values = [live.get(zlib.crc32(name.encode()) & 0xFFFFFFFF, "bool") for name in names]
        return None if None in values else tuple(bool(value) for value in values)

    def disarm_death(self) -> None:
        """Take the arming back from an entry the game holds."""
        self._set_death_flag("armed", False)

    def clear_death_skip(self) -> None:
        self._set_death_flag("skipped", False)

    def request_chest_removal(self, number: int) -> bool | None:
        """Take chest `number`'s AP item out of the pouch by its quiet entry:
        True once the game took the request, False when it is to be asked again
        later, None when the pack has no chests or the outcome is unknown. The
        entry removes the item only when the pouch holds it: harmless twice."""
        found = self.catalog.chest_removal()
        if found is None:
            return None
        result = self._request_once(found[0], f"{found[1]}{number:04d}")
        return None if result is None else result

    def killed_by_death_link(self) -> bool | None:
        """Is the DeathLink entry's flag set (a death it caused)? None when the
        pack has no flag or it cannot be read."""
        flag = self.catalog.death_link_flag()
        live = getattr(self.game, "live", None)
        if flag is None or live is None:
            return None
        value = live.get(zlib.crc32(flag.encode()) & 0xFFFFFFFF, "bool")
        return None if value is None else bool(value)

    def death_cause(self, slot: str) -> str:
        """The DeathLink cause for Link's death (botw_client/death_cause.py),
        read at once: the game's own query, its raw value and the attacker."""
        from . import death_cause as dc
        process, cave = self.game.process, self.game.cave

        def read(guest, size):
            return process.read(cave.base + guest, size)

        actor = dc.player(read)
        killer = dc.attacker(read, actor)
        cause = self._call(dc.DEAD_CAUSE_QUERY, 0)
        raw = self._call(dc.DEAD_CAUSE_RAW, actor) if actor is not None else None
        if self._report:
            # What the game said, in the client's log only: an attacker without
            # a name (sent as "died in Hyrule") is told here.
            self._report(f"Link's death as the game tells it: cause {cause}, "
                         f"raw {'none' if raw is None else hex(raw)}, attacker {killer or 'none'}")
        return dc.death_text(slot, cause, raw, killer, self.catalog.attacker_names())

    def playing(self) -> bool:
        """Link in the world: no menu, inventory, dialogue, event or loading
        (the stateless guard of the presentations and the journal)."""
        from tools.cemu.presentation_ready import flag_reader, ready
        process, cave = self.game.process, self.game.cave
        if getattr(self, "_playing_for", None) is not process:
            self._playing_flags, self._playing_for = flag_reader(process, cave), process
        return ready(process, cave, self._playing_flags, allow_hudless=True)

    def cucco_swarm(self, stop=lambda: False, struck=lambda: None) -> dict[str, int]:
        """Play the Cucco Swarm trap (botw_client/cucco_swarm.py): {outcome: count};
        struck() once it is on Link."""
        from .cucco_swarm import CuccoSwarm
        process, cave = self.game.process, self.game.cave
        _request, lock_factory = self._dependencies()
        pid = int(process.pid)

        def read(guest, size):
            return process.read(cave.base + guest, size)

        def write(guest, data):
            if not process.write(cave.base + guest, data):
                raise RuntimeError(f"memory write failed at {guest:#x}")

        # One turn per attacker: the loop's deliveries and journal wait for
        # it, and never cut an attacker's calls in two (botw_client/invoker_turn.py).
        return CuccoSwarm(read, write, self._call,
                          turn=lambda: lock_factory(pid) if lock_factory else nullcontext(),
                          playing=self.playing).run(stop, struck)

    def paranoia(self, stop=lambda: False, struck=lambda: None) -> str:
        """Play the Paranoia trap (botw_client/paranoia.py): its outcome; struck()
        once its Guardian takes aim."""
        from .paranoia import Paranoia
        process, cave = self.game.process, self.game.cave
        _request, lock_factory = self._dependencies()
        pid = int(process.pid)

        def read(guest, size):
            return process.read(cave.base + guest, size)

        def write(guest, data):
            if not process.write(cave.base + guest, data):
                raise RuntimeError(f"memory write failed at {guest:#x}")

        return Paranoia(read, write, self._call,
                        turn=lambda: lock_factory(pid) if lock_factory else nullcontext(),
                        playing=self.playing, frames=getattr(self.game, "frame_tick", None)).run(stop, struck)

    def yiga_ambush(self) -> dict[str, int] | str:
        """Play the Yiga Ambush trap (botw_client/yiga_ambush.py), in one turn of
        the invoker: {outcome: count}, or why not now (Link out of the world)."""
        from .yiga_ambush import ambush
        reason = self._drop_blocked()
        if reason:
            return reason
        # Not while the trap's event is closing: created a second after its
        # commit, the armed Yiga vanished at once in a warp (seen in play, at
        # normal speed and on a faster pace); created with Link free, they stayed and
        # fought. As a delivery waits for the event before it.
        since = self._frames_since_commit()
        if since is not None and since < SETTLE_FRAMES:
            return f"the trap's event closing ({since}/{SETTLE_FRAMES} frames of 1/30 s)"
        outcome: dict[str, int] = {}

        def work(read, write):
            outcome.update(ambush(read, write, self._call))
            return "ok"
        status = self._in_one_turn(work)
        return outcome if status == "ok" else status

    def elemental_strike(self, effect: str) -> dict[str, int] | str:
        """Play the Freeze, Fire or Lightning Strike trap (botw_client/elemental_strike.py),
        in one turn of the invoker, with Link free as the Yiga Ambush: {outcome: count},
        or why not now."""
        from .elemental_strike import strike
        reason = self._drop_blocked()
        if reason:
            return reason
        since = self._frames_since_commit()
        if since is not None and since < SETTLE_FRAMES:
            return f"the trap's event closing ({since}/{SETTLE_FRAMES} frames of 1/30 s)"
        outcome: dict[str, int] = {}

        def work(read, write):
            outcome.update(strike(read, write, self._call, effect))
            return "ok"
        status = self._in_one_turn(work)
        return outcome if status == "ok" else status

    def downpour(self, kind: int, frames: int) -> bool:
        """Hold the weather `kind` for `frames` frames of the world (the Downpour
        trap, botw_client/downpour.py), and mark it in the game (APDownpour, down
        again at the next loaded save): False on a pack without the weather hold."""
        if not self.game.cave.force_weather(kind, frames):
            return False
        self._downpour_mark(True)
        return True

    def downpour_state(self) -> tuple[int | None, bool | None]:
        """The frames the downpour still lasts, and its mark (None: unreadable)."""
        return self.game.cave.weather_left(), self._downpour_mark()

    def end_downpour(self) -> bool:
        """The game's weather back at once."""
        return bool(self.game.cave.force_weather(0, 0))

    def _downpour_mark(self, value: bool | None = None) -> bool | None:
        """Read APDownpour, or write it; None when the pack or the game has none."""
        flag = self.catalog.downpour_flag()
        live = getattr(self.game, "live", None)
        if flag is None or live is None:
            return None
        key = zlib.crc32(flag.encode()) & 0xFFFFFFFF
        if value is not None and not live.set(key, value, "bool"):
            return None
        mark = live.get(key, "bool")
        return None if mark is None else bool(mark)

    def drop_item(self, actor: str, **place) -> str:
        """Create `actor` at Link's feet (botw_client/item_drop.py): 'ok' once
        the game took the request, else why not (to ask again: Link out of the
        world, an entry running, the invoker busy). First, the "pouch full"
        message closed (DROP_WAIT_SECONDS). `place`: item_drop.drop's ahead, up
        and mode (Epona, as the amiibo creates her)."""
        from .item_drop import drop
        deadline = time.monotonic() + DROP_WAIT_SECONDS
        free_since = None
        while True:
            reason = self._drop_blocked()
            now = time.monotonic()
            free_since = None if reason else (free_since or now)
            if free_since is not None and now - free_since >= DROP_SETTLE_SECONDS:
                break
            if now >= deadline:
                return reason or "Link not settled in the world"
            time.sleep(self.poll_seconds)
        return self._in_one_turn(lambda read, write: drop(read, write, self._call, actor, **place))

    def register_horse(self, actor: str, name: str, mane: str, saddle: str, reins: str) -> str:
        """Write `actor` in the first free stable slot, by the game's GameData
        setters (botw_client/horse_stable.py): 'registered', 'already', 'full',
        or why not now (to ask again)."""
        from .horse_stable import register
        reason = self._drop_blocked()
        if reason:
            return reason
        return self._in_one_turn(lambda read, write: register(
            read, write, self._call, actor, name, mane, saddle, reins))

    def open_travel_point(self, shrines) -> tuple[str, str] | None:
        """map_travel_points: the travel point of the first shrine due, opened
        by the game's GameData setters (botw_client/travel_points.py): (shrine,
        'opened', 'already' or why not now), None when none is due. `shrines`:
        (map's flag, shrine, terminal's flag), read from the game's flags."""
        from .travel_points import due, open_point
        live = getattr(self.game, "live", None)
        if live is None:
            return None

        def get(flag, kind):
            return live.get(zlib.crc32(flag.encode()) & 0xFFFFFFFF, kind)

        point = due(get, shrines)
        if point is None:
            return None
        reason = self._drop_blocked()
        if reason:
            return point[0], reason
        return point[0], self._in_one_turn(lambda read, write: open_point(
            read, write, self._call, get, *point))

    def place_rune_stamps(self, want) -> str:
        """regional_runes: the map's rune icons brought to `want` ({(rune, region): locked},
        botw_client/rune_stamps.py): 'none', 'styled N', 'placed N', 'pack' (a pack
        without them), or why not now (to ask again)."""
        from .rune_stamps import place
        reason = self._drop_blocked()
        if reason:
            return reason
        return self._in_one_turn(lambda read, write: place(read, write, self._call, want))

    def _in_one_turn(self, work) -> str:
        """work(read, write) in one turn of the invoker, as an attacker of the
        swarm: none of the client's other users comes between its calls."""
        process, cave = self.game.process, self.game.cave
        _request, lock_factory = self._dependencies()

        def read(guest, size):
            return process.read(cave.base + guest, size)

        def write(guest, data):
            if not process.write(cave.base + guest, data):
                raise RuntimeError(f"memory write failed at {guest:#x}")

        try:
            with (lock_factory(int(process.pid)) if lock_factory else nullcontext()):
                return work(read, write)
        except Exception as exc:  # noqa: BLE001 - invoker busy or unreadable: asked again
            return f"{type(exc).__name__}: {exc}"

    def _drop_blocked(self) -> str | None:
        """Why an item cannot be dropped now, or None."""
        try:
            if self._guard():
                return "an entry running"
        except Exception:  # noqa: BLE001 - a loading
            return "save guard unreadable"
        if not self._link_in_world():
            return "Link not in the world"
        return None

    def _call(self, address: int, *args, timeout: float = 1.0) -> int | None:
        """Call a game function from the cave's per-frame hook, as the event
        requests are made: its r3, or None when it could not be called."""
        process, cave = self.game.process, self.game.cave
        _request, lock_factory = self._dependencies()

        def word(host):
            raw = process.read(host, 4)
            return int.from_bytes(raw, "big") if raw and len(raw) == 4 else None

        try:
            with (lock_factory(int(process.pid)) if lock_factory else nullcontext()):
                if word(cave.pf_req) != 0:
                    return None
                before = word(cave.call_n)
                cave.call_pf(address, *args)
                try:
                    deadline = time.monotonic() + timeout
                    while time.monotonic() < deadline:
                        if word(cave.call_n) != before:
                            return word(cave.call_ret)
                        time.sleep(0.005)
                    return None
                finally:
                    process.write(cave.pf_req, bytes(4))
        except Exception:  # noqa: BLE001 - lock busy, stale patch: no cause
            return None

    def _request_once(self, flow: str, entry: str) -> bool | None:
        """Request an idempotent entry of the session's pack: False when it was
        not placed (to ask again), True when accepted, None when unknown."""
        token, _cursor, _rejected = self._state()
        since = self._frames_since_commit()
        if (token != self.token or not self._ready()
                or (since is not None and since < SETTLE_FRAMES)):
            return False
        request, lock_factory = self._dependencies()
        pid = int(self.game.process.pid)
        with (lock_factory(pid) if lock_factory else nullcontext()):
            if not self._link_in_world() or not self._no_event_running():
                return False
            try:
                result = request(self.game.process, self.game.cave, 0, lambda _value: None,
                                 custom_text=False, flow=flow, entry=entry)
            except Exception:  # noqa: BLE001 - not placed: asked again
                return False
        if result.get("native_return") == 0:
            return False
        # The next delivery lets this event run and close first.
        self._committed_at = self._frame()
        self._settle = SETTLE_FRAMES
        return True if result.get("native_return") == 1 else None

    def _disarm_map_opening(self) -> None:
        """No map opening armed: a tower's own event shows its tower."""
        clear = getattr(self.game, "clear_map_opening", None)
        if clear is None:
            return
        try:
            clear()
        except Exception:  # noqa: BLE001 - Cemu gone: the word goes with it
            pass

    def deliver(self, command: DeliveryCommand) -> DeliveryResult:
        token, cursor, rejected = self._state()
        binding = self.catalog.binding()
        if binding is not None and binding["seed_token"] != self.token:
            return DeliveryResult(
                DeliveryStatus.SESSION_MISMATCH, cursor,
                f"catalog built for {binding['seed_token']}, token {self.token}")
        flow, step = self.catalog.resolve(command)
        if command.drop and not step.get("drop_entry"):
            raise BackendContractError(f"{command.item_name}: no drop entry for step {command.step}")
        # Read before submitting: a malformed setter must fail before any call.
        equip, selection = equip_requirement(step), select_requirement(step)
        if token != self.token:
            return DeliveryResult(DeliveryStatus.SESSION_MISMATCH, cursor,
                                  f"BOTW token {token}, expected {self.token}")
        if cursor != command.cursor:
            raise BackendContractError(
                f"cursor changed before submission: {cursor}, expected {command.cursor}")
        if not self._ready():
            return DeliveryResult(DeliveryStatus.DEFERRED, cursor,
                                  getattr(self.game, "delivery_block_reason", "game busy"))
        if not self._link_in_world():
            return DeliveryResult(DeliveryStatus.DEFERRED, cursor, self.NOT_IN_WORLD)
        if not self._no_event_running():
            return DeliveryResult(DeliveryStatus.DEFERRED, cursor, self.EVENT_RUNNING)
        since = self._frames_since_commit()
        if since is not None and since < self._settle:
            return DeliveryResult(DeliveryStatus.DEFERRED, cursor,
                                  f"previous event closing ({since}/{self._settle} frames of 1/30 s)")
        map_target = None
        if not (command.quiet and step.get("quiet_entry")) and any(
                m.get("kind") in ("rune_download", "rune_power_up", "map_open",
                                  "sensor_download", "sensor_power_up")
                for m in step.get("mutations", ())):
            # The download screen needs the pause menu built at once, or the
            # menu clears its request and the event waits forever
            # (botw_client/pause_menu.py); so may the map's opening, a screen
            # of the same menu, and the Sensor's downloads, which play on the map.
            try:
                ready, reason = self.game.pause_menu_ready()
            except Exception as exc:  # noqa: BLE001 - unreadable: not now
                ready, reason = False, f"pause menu unreadable ({exc})"
            if not ready:
                return DeliveryResult(DeliveryStatus.DEFERRED, cursor,
                                      f"pause menu not ready: {reason}")
            opening = next((m for m in step.get("mutations", ()) if m.get("kind") == "map_open"), None)
            if opening is not None:
                map_target = opening["target"]

        # The map's opening shows the tower the client names, even near another
        # tower (tools/build_tower_maps_native.py): armed just before the
        # request, disarmed on the way out, or a tower's own event would take it.
        arm_map = getattr(self.game, "prepare_map_opening", None) if map_target else None
        request, lock_factory = self._dependencies()
        evidence = {}
        try:
            pid = int(self.game.process.pid)
            lock = lock_factory(pid) if lock_factory else nullcontext()
            with lock:
                if not self._link_in_world():
                    return DeliveryResult(DeliveryStatus.DEFERRED, command.cursor, self.NOT_IN_WORLD)
                if not self._no_event_running():
                    return DeliveryResult(DeliveryStatus.DEFERRED, command.cursor, self.EVENT_RUNNING)
                if arm_map is not None:
                    arm_map(map_target)
                try:
                    # Silent twins and steps without a window live in their
                    # own flowchart, registered not to pause the game
                    # (botw_patch/delivery_flow.host_of); older catalogues
                    # kept them in the delivery flow.
                    twin = ("drop" if command.drop else
                            "quiet" if (command.quiet or command.pickup)
                            and step.get("quiet_entry") else None)
                    result = request(
                        self.game.process, self.game.cave, command.index + 1,
                        lambda value: evidence.update(value), custom_text=False,
                        flow=(step.get(f"{twin}_flow", flow) if twin
                              else step.get("flow", flow)),
                        entry=step[f"{twin}_entry"] if twin else step["entry"])
                except Exception:
                    # Before "prepared", no call was placed. Once prepared, the
                    # request outcome can only be reconciled from the ledger.
                    if evidence.get("status") in (None, "preflight", "not_ready"):
                        return DeliveryResult(DeliveryStatus.DEFERRED, command.cursor,
                                              "native invoker not ready")
                    raise
                native_return = result.get("native_return")
                if native_return == 0:
                    token_now, cursor_now, _ = self._state()
                    if token_now != self.token or cursor_now != command.cursor:
                        raise BackendContractError(
                            "state changed after an explicit native refusal")
                    return DeliveryResult(DeliveryStatus.DEFERRED, cursor_now,
                                          "native request explicitly refused")
                if native_return != 1:
                    return DeliveryResult(DeliveryStatus.UNCERTAIN, command.cursor,
                                          "unknown native acknowledgement")

                # The commit comes at the entry's end, after the game's window,
                # which waits for the player: while the entry runs (its save
                # guard up) or a window or menu is open, the wait goes on; only
                # COMMIT_TIMEOUT of Link playing, nothing running, ends it.
                started = idle_since = time.monotonic()
                # Every mutation of an entry comes after its save guard goes up
                # (botw_patch/delivery_flow.py), the reject counter apart: an
                # entry never seen raising it, nothing committed nor rejected,
                # never started, and is asked again rather than suspected.
                ran = False
                reported = started
                while True:
                    now = time.monotonic()
                    if now - started > COMMIT_LIMIT:
                        break
                    try:
                        guard = self._guard()
                    except Exception:  # noqa: BLE001 - unreadable: a loading, busy
                        guard = None
                    try:
                        token_now, cursor_now, rejected_now = self._state()
                    except Exception:  # noqa: BLE001 - a loading: the table comes back after it
                        idle_since = now
                        time.sleep(self.poll_seconds)
                        continue
                    ran = ran or bool(guard)
                    if guard is not False or not self._link_in_world():
                        idle_since = now
                        if self._report and now - reported >= WAIT_REPORT_SECONDS:
                            reported = now
                            self._report(f"native step #{command.index}/{command.step} waiting "
                                         f"{now - started:.0f} s for its commit: "
                                         f"{self._wait_reason(guard)}")
                    elif now - idle_since >= self.commit_timeout:
                        break
                    if token_now != self.token:
                        return DeliveryResult(
                            DeliveryStatus.UNCERTAIN, cursor_now,
                            "save token changed during the delivery")
                    if cursor_now == command.next_cursor:
                        self._committed_at = self._frame()
                        # A trap's twin is spent without its strike: silent too.
                        self._settle = QUIET_SETTLE_FRAMES if twin or command.skip else SETTLE_FRAMES
                        detail = "; ".join(filter(None, (
                            self._sync_selection(equip, selection),
                            self._refresh_rune_icon(step, equip))))
                        return DeliveryResult(DeliveryStatus.APPLIED, cursor_now, detail)
                    if cursor_now != command.cursor:
                        raise BackendContractError(
                            f"impossible native commit: {cursor_now}, expected "
                            f"{command.cursor} or {command.next_cursor}")
                    if rejected_now != rejected:
                        if rejected_now == rejected + 1:
                            self._committed_at = self._frame()
                            self._settle = SETTLE_FRAMES
                            return DeliveryResult(
                                DeliveryStatus.INVENTORY_FULL, cursor_now,
                                f"inventory full for {step.get('capacity_actor')}")
                        raise BackendContractError(
                            f"reject counter advanced from {rejected} to {rejected_now}")
                    time.sleep(self.poll_seconds)
        except BackendContractError:
            raise
        except Exception:
            raise
        finally:
            if arm_map is not None:
                self._disarm_map_opening()
        self._settle = SETTLE_FRAMES
        if not ran:
            self._committed_at = self._frame()
            return DeliveryResult(DeliveryStatus.DEFERRED, command.cursor,
                                  "entry accepted but never started: asked again"
                                  + (f" (requested {since} frames of 1/30 s after the previous commit)"
                                     if since is not None else ""))
        return DeliveryResult(DeliveryStatus.UNCERTAIN, command.cursor,
                              "entry accepted without an observed commit"
                              + (f" (requested {since} frames of 1/30 s after the previous commit)"
                                 if since is not None else ""))
