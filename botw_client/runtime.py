"""Resilient 5 Hz bridge between a BOTW process and an AP room."""
from __future__ import annotations

import asyncio
import copy
import json
import threading
import time
from collections import Counter
from pathlib import Path

from .backend import DeliveryCommand, DeliveryCoordinator, DeliveryStatus
from .compatibility import CLIENT_SCHEMAS
from .delivery_plan import UPGRADED
from .items import TRIFORCE_PIECE, delivery_key, triforce_line
from .game import BotwGame, GameNotReady, game_starting
from .locations import (BOSS_NAMES, CHEST_NUMBERS, CHESTS_SENT_WITH, KOROK_NAMES, OFFERING_NAMES, QUEST_NAMES, RETIRED_LOCATIONS,
                        SCHEMA_LOCATION_COUNTS,
                        load_targets, tower_activation_flag)
from .paths import DATA
from .elemental_strike import NAMES as ELEMENTS
from . import master_mode
from .master_mode import SaveMode
from .pouch_watch import StrayShopItems
from .protocol import ArchipelagoClient, DeathLinkEvent, LocationInfo
from .session import session_token
from .message_text import clip_units, literal_metadata, literal_text, queued_text

POLL_SECONDS = 0.2
CHECK_RESEND_SECONDS = 2.0
# The pouch's safety net (botw_client/pouch_watch.py) reads the pouch this often.
POUCH_POLL_SECONDS = 2.0
# A chest's AP item still in the pouch this long, Link in the world, is taken
# out by its entry: one its flag's request missed, or the client was away.
CHEST_HOLD_SECONDS = 5.0
BLOCK_REFRESH_SECONDS = 0.5
MESSAGE_MAX_CHARS = 39
MESSAGE_SETTLE_SECONDS = 4.0
# Reading time of a received item's journal line before its window.
JOURNAL_LEAD_SECONDS = 2.0
# Ticks a pickup notification may wait for Link back in the world (a menu, an
# entry closing) before it is given up.
PICKUP_ATTEMPTS = 600
# How long a received item waits for the server's own line before ours.
JOURNAL_SERVER_WAIT_SECONDS = 3.0
# How long a received item waits for its journal line to be shown: the tip
# frame can stay taken (the heat warning, as long as Link is in the heat); the
# item then comes without it, and its line follows once the frame is free.
JOURNAL_BLOCK_SECONDS = 8.0
# A release or a collect: the server's notice (PrintJSON Release, Collect) and
# the items it sends come within this many seconds of each other.
BULK_WINDOW_SECONDS = 15.0
# The lines of our own release are said in one once none came for this long.
RELEASE_SENDS_QUIET_SECONDS = 2.0
# The game not there yet at launch is waited for quietly; after this long, the
# player is told what to try.
GAME_START_PATIENCE_SECONDS = 300.0
# A received DeathLink kills Link as soon as he is free, unannounced; its
# journal line comes after (read once he is back, after the reload). The entry
# sets its flag before the hit and leaves it set on the death it causes
# (botw_patch/death_link.py): a death while the request is pending and the flag
# set is never sent back, however late (the game may run a request it took only
# once an event ends; measured: the flag set at every such death). A
# death with the flag off is Link's own and is sent, even right after the
# request: the entry has not run yet. The flag seen set, then off with Link
# alive: he survived it, the request is spent. A pack without the flag falls
# back on DEATHLINK_ECHO_SECONDS. A death still waiting after
# DEATHLINK_EXPIRY_SECONDS (Link busy in an event...) is dropped, and logged;
# so is one still waiting when Link dies of his own.
# The request arms the entry. Not started within DEATHLINK_HOLD_FRAMES (or
# DEATHLINK_HOLD_SECONDS without the frame counter), the game holds it behind
# another event (a cutscene, a shrine's terminal, a menu), where a strike as
# that event ends would freeze Link: the client takes the arming back, the
# entry then only marks its skip, and the death is asked again once Link is free.
DEATHLINK_HOLD_FRAMES = 10
DEATHLINK_HOLD_SECONDS = 0.5
DEATHLINK_ECHO_SECONDS = 5.0
DEATHLINK_EXPIRY_SECONDS = 120.0
# A Yiga Ambush or an elemental trap committed while Link was leaving the world (a menu opened in
# between) waits for him; after this long, it is given up.
NATIVE_TRAP_PATIENCE_SECONDS = 120.0
# A travel point opened, the next waits for the game to show the shrine's name;
# one that failed is asked again after as long.
TRAVEL_SPACING_SECONDS = 5.0
# Why a travel point waits: not failures, not logged.
TRAVEL_WAITS = ("an entry running", "Link not in the world", "save guard unreadable")
# region_lock: the sign at a closed region's border, read and written so often
# (botw_client/region_border.py: the fog's timer and the message's passes run ahead).
BORDER_SECONDS = 0.1
# regional_runes: the rune gate's mask written from Link's region (botw_client/regional_runes.py).
RUNE_SECONDS = 0.5
# regional_runes: the map's rune icons checked so often (botw_client/rune_stamps.py),
# sooner while some are being placed or restyled.
STAMP_SECONDS = 3.0
STAMP_BUSY_SECONDS = 0.5
STATE_PATH = DATA / "client-state.json"
GOAL_LOCATION = "Defeat Calamity Ganon"
STATE_SCHEMA = 3
CLIENT_SCHEMA = 2
# The client schemas of BOTW seeds this client plays.
BOTW_CLIENT_SCHEMAS = CLIENT_SCHEMAS


def package_mismatch(expected: set[str], available: set[str]) -> str | None:
    """How the server's locations differ from this client's, or None. An earlier version's
    data package (and this one's) also has the retired locations."""
    missing = sorted(expected - available)
    extra = sorted(available - expected - set(RETIRED_LOCATIONS))
    if missing or extra:
        return f"{len(expected)} locations expected; missing={missing[:4]}, extra={extra[:4]}"
    return None
# The mutations that present the item themselves: no AP window before them.
VANILLA_WINDOWS = ("get_demo_actor", "champion_actor", "rune_download", "rune_power_up", "trap",
                   "native_trap",
                   "get_demo_bundle", "cook", "pouch_slot", "map_open",
                   "sensor_download", "sensor_power_up")
# The location of an item Link starts with (the start inventory, a world's
# starting map): Archipelago's server sends it from player 0, at location -2.
START_INVENTORY = -2
TERMINAL_ITEMS = {
    "Magnesis Terminal": "Magnesis",
    "Remote Bombs Terminal": "Progressive Remote Bomb",
    "Stasis Terminal": "Progressive Stasis",
    "Cryonis Terminal": "Cryonis",
}
RUNE_NAMES = tuple(TERMINAL_ITEMS.values())


def event_settle_seconds(name: str) -> float:
    """Fallback timing until a verified in-demo signal is instrumented."""
    if name.endswith(" Shrine"):
        # The scout cache removes the server round-trip: present while the
        # player is still in the shrine as soon as its clear flag rises.
        return 0.5
    if name.endswith(" Tower") or name.startswith("Divine Beast"):
        return 15.0
    if name.endswith(" Terminal"):
        return 8.0
    return 3.0


class FatalClientError(RuntimeError):
    """A deterministic error for which reconnecting would not help."""


def _session_defaults() -> dict:
    return {
        "applied": [],
        "shown": [],
        "steps": {},
        "apply_queue": [],
        "display_queue": [],
        "pending_checks": [],
        "location_display_queue": [],
        "location_shown": [],
        "presentation_completed": [],
        "location_presentation_completed": [],
        "message_queue": [],
        "pending_deathlinks": [],
        "pending_outgoing_death": False,
        "last_death_link": 0.0,
        "scouts": {},
        "goal_sent": False,
        "goal_observed": False,
        "observed_checks": [],
    }


def offline_duration(since: float | None, now: float | None = None) -> str:
    """How long the AP outage lasted, for the journal line."""
    if since is None:
        return ""
    seconds = int((time.monotonic() if now is None else now) - since)
    if seconds < 60:
        return f"after {max(seconds, 1)} s offline"
    return f"after {seconds // 60} min {seconds % 60:02d} s offline"


def replay_summary_lines(names: list[str], width: int = 40, lines: int = 4) -> list[str]:
    """Names with their counts, in order, wrapped into the AP window; what
    does not fit is counted on the last line ("and N more")."""
    counts: dict[str, int] = {}
    for name in names:
        counts[name] = counts.get(name, 0) + 1
    labels = [f"{name} x{count}" if count > 1 else name for name, count in counts.items()]
    rows: list[list[str]] = []
    for label in labels:
        if rows and len(", ".join(rows[-1] + [label])) <= width:
            rows[-1].append(label)
        else:
            rows.append([label[:width]])
    if len(rows) <= lines:
        return [", ".join(row) for row in rows]
    kept = rows[:lines]
    shown = sum(len(row) for row in kept)
    while True:
        rest = len(labels) - shown
        suffix = f"and {rest} more"
        last = ", ".join(kept[-1])
        if kept[-1] and len(f"{last} {suffix}") <= width:
            kept[-1] = [f"{last} {suffix}"]
            break
        if not kept[-1]:
            kept[-1] = [suffix]
            break
        kept[-1].pop()
        shown -= 1
    return [", ".join(row) for row in kept]


class StateStore:
    def __init__(self, path: Path = STATE_PATH):
        self.path = path
        try:
            self.data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.data = {"schema": STATE_SCHEMA, "sessions": {}}
        except (OSError, ValueError) as exc:
            raise FatalClientError(f"client state unreadable ({path}): {exc}") from exc
        schema = self.data.get("schema")
        if schema not in (1, 2, STATE_SCHEMA) or not isinstance(
                self.data.get("sessions"), dict):
            raise FatalClientError(f"unknown client state format: {path}")
        if schema in (1, 2):
            self.data["schema"] = STATE_SCHEMA
        self.current = None

    def select(self, seed: str, team: int, slot: int,
               data_package_checksum: str = "legacy"):
        key = json.dumps([seed, team, slot, data_package_checksum],
                         ensure_ascii=False)
        legacy_key = json.dumps([seed, team, slot], ensure_ascii=False)
        if (data_package_checksum == "legacy" and key not in self.data["sessions"]
                and legacy_key in self.data["sessions"]):
            self.data["sessions"][key] = copy.deepcopy(
                self.data["sessions"][legacy_key])
        self.current = self.data["sessions"].setdefault(key, _session_defaults())
        for field, default in _session_defaults().items():
            self.current.setdefault(field, copy.deepcopy(default))
        return self.current

    def save(self):
        if self.current is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        temporary.replace(self.path)


class BotwClientRuntime:
    def __init__(self, server: str, slot: str, password: str | None = None,
                 state_path: Path = STATE_PATH, log=print, *,
                 game_name: str | None = None, game_factory=BotwGame,
                 native_presentations=False, presentation_factory=None,
                 native_delivery=False, delivery_factory=None,
                 delivery_catalog_path=None, game_process_alive=None,
                 tip_factory=None, journal_chat=True, journal_everyone=False,
                 game_language="EUen"):
        # The game's language (tools/cemu_profile.console_language): the name a
        # stable gives a delivered horse (botw_client/horse_stable.py).
        self.game_language = game_language
        # AP journal in the game's tip frame (botw_client/tip_channel.py).
        self.tip_factory = tip_factory
        self.tips = None
        self.journal_chat, self.journal_everyone = journal_chat, journal_everyone
        self._journal_notes: list[tuple[str, int | None]] = []
        self._journal_pages: list[tuple[str, int | None]] = []
        # Received items: their journal line goes before their presentation.
        self._journal_queued: set[int] = set()
        self._journal_times: dict[int, float] = {}
        self._journal_waiting: dict[int, float] = {}
        self._journal_queued_at: dict[int, float] = {}
        # A received trap's server line, kept until the trap has struck: nothing
        # announces a trap before it (seen in play: the journal named Paranoia
        # before its Guardian came).
        self._trap_lines: dict[int, str] = {}
        self._journal_current = None
        self._journal_retry_after = 0.0
        self._journal_started = time.time()
        self._journal_connected_once = False
        self.log = log
        self.game_process_alive = game_process_alive
        self.ap = ArchipelagoClient(server, slot, password, log=log)
        if game_name is not None:
            self.ap.game = game_name
        self.game = game_factory()
        # Native presentation path. No grants/ledger or legacy display
        # writes are enabled by choosing this path; DeathLink goes through
        # the native delivery backend.
        self.native_presentations = native_presentations
        self.native_delivery = native_delivery
        self.native_mode = native_presentations or native_delivery
        self.game.native_presentation_mode = self.native_mode
        self.presentation_factory = presentation_factory
        self.presentations = None
        self.delivery_factory = delivery_factory
        self.delivery_catalog_path = delivery_catalog_path
        self.deliveries = None
        self._stray_shop_items = StrayShopItems()
        self._pouch_poll_after = 0.0
        # Chests' AP items to take out of the pouch (_chest_tick): their numbers,
        # and those seen in the pouch with when they were first.
        self._chest_removals: list[int] = []
        self._chest_pouch: dict[int, float] = {}
        self._chest_poll_after = 0.0
        self._presentation_status = None
        self._presentation_recovery_request = None
        self._ap_session_ready = False
        self.state_store = StateStore(state_path)
        self.state = None
        self.stop_event = asyncio.Event()
        self.safe_after = 0.0
        self.last_check_send = 0.0
        self._last_dead = None
        self._alive_seen = False
        self._reconnect_task = None
        self._reconnect_delay = 1.0
        # Start of the current AP outage (monotonic), announced once.
        self._offline_since = None
        # The Archipelago quest (botw_patch/ap_quest.py) is started once per
        # game connection, and completed once the goal is sent.
        self._quest_started = self._quest_finished = False
        # Towers activated up to 0.2.5 without APTower_NN (_tower_repair_tick):
        # those seen unactivated on this connection, those repaired (logged once).
        self._towers_unactivated, self._towers_repaired = set(), set()
        self._tower_retry_after = 0.0
        self._tower_error = None
        # The HUD's AP logo (botw_client/hud_indicator.py): colour when
        # connected, grey otherwise.
        self.hud = None
        self._hud_next = 0.0
        self._hud_error = None
        self._quest_retry_after = 0.0
        # The Master Sword's pedestal to close (botw_patch/pedestal.py): its
        # flags while it is to be checked, the request made, the next try.
        self._pedestal_flags = None
        self._pedestal_requested = False
        self._pedestal_retry_after = 0.0
        # The sanctum's gate: checked every second; off for a pack without it.
        self._gate_unavailable = False
        self._gate_retry_after = 0.0
        # map_travel_points: (map's flag, shrine, terminal's flag) of the slot.
        self._travel_shrines = None
        self._travel_retry_after = 0.0
        self._travel_failure = None
        # region_lock: the border's sign (None until the slot asks for it), its
        # last zone logged, why it cannot run (logged once).
        self._border = None
        self._border_areas = None
        self._border_zone = None
        self._border_return = None
        self._border_missed = self._border_closures = 0
        # The longest time between two ticks since /ap-border last told it: the
        # fog's and the message's leases must outlast it.
        self._border_gap = 0.0
        self._border_failure = None
        # PopTracker's UAT (_feed_loop): why Link's position cannot be read (logged once).
        self._feed_failure = None
        self._rune_failure = None
        # regional_runes: Link in the MainField (from _rune_loop), the map's rune icons'
        # next check, why they wait (logged once), off for a pack without them.
        self._rune_field = False
        self._stamp_retry_after = 0.0
        self._stamp_failure = None
        self._stamps_unavailable = False
        self._session_identity = None
        self._session_locations = None
        self.lease_error = None
        self._next_message_after = 0.0
        self._last_game_cursor = None
        self._session_token = None
        self._deathlink_retry_after = 0.0
        self._deathlink_wait = None            # why the received death waits, as last logged
        self._death_requested_at = None
        self._death_flag_seen = False
        self._death_request = None            # the received death asked, till it strikes
        self._death_struck = False
        self._death_disarmed = False
        self._death_request_tick = None
        # Native traps (botw_client/cucco_swarm.py, yiga_ambush.py, downpour.py, elemental_strike.py):
        # the committed ones waiting to be played, since when the first one
        # waits for Link, and the swarm playing.
        self._native_traps: list[str] = []
        # Their journal lines, in the same order, shown once each has struck.
        self._native_trap_notes: list[list[str]] = []
        self._native_trap_task_notes: list[str] = []
        self._native_trap_since: float | None = None
        # A downpour this client started, watched until it ends: at a death or
        # a reload, the client ends it (the pack would hold it on).
        self._downpour_active = False
        self._downpour_started: float | None = None
        # The game's pace, logged when first measured and when it changes
        # (botw_client/game_pace.py).
        self._pace = None
        # Pickup notifications of fillers received again, shown once their
        # delivery has committed and Link is back in the world.
        self._pickups: list[tuple[str, int]] = []
        self._native_trap_task = None
        self._swarm_stop = threading.Event()
        # Set by the swarm or the Guardian once on Link: their journal lines then.
        self._native_trap_strike = threading.Event()
        self._next_delivery_wait_log = 0.0
        self._native_delivery_retry_after = 0.0
        self._native_session_bound = False
        # master_mode: the save's mode, read before binding it (botw_client/master_mode.py).
        self._save_mode = SaveMode()
        self._master_mode_said = False
        self._played_until = 0.0

    def stop(self):
        self.stop_event.set()

    def _process_exit_error(self, exc):
        """Only classify known process-access failures after confirmed exit."""
        if self.game_process_alive is None or self.game_process_alive():
            return False
        current = exc
        seen = set()
        while current is not None and id(current) not in seen:
            seen.add(id(current))
            if ((type(current) is RuntimeError and str(current) == 'Cemu process exited')
                    or (type(current) is TypeError and str(current) ==
                        "cannot convert 'NoneType' object to bytes")):
                self.log('Cemu closed: memory access ended, client stopping.')
                self.stop()
                return True
            current = current.__cause__
        return False

    async def _wait_or_stop(self, seconds: float):
        try:
            await asyncio.wait_for(self.stop_event.wait(), seconds)
        except asyncio.TimeoutError:
            pass

    def _restore_cached_scouts(self, expected_ids: set[int]) -> bool:
        raw = self.state.get("scouts", {})
        try:
            restored = {
                int(key): LocationInfo(*(int(value) for value in values))
                for key, values in raw.items()
            }
        except (TypeError, ValueError):
            return False
        if set(restored) != expected_ids:
            return False
        if any(info.location != location_id or not self.ap.item_name(info)
               for location_id, info in restored.items()):
            return False
        self.ap.scouted_locations = restored
        return True

    async def _load_scouts(self, names: list[str]):
        expected_ids = {self.ap.location_id_by_name[name] for name in names}
        if self._restore_cached_scouts(expected_ids):
            self.log(f"seed cache: {len(expected_ids)} placements")
            return
        try:
            scouts = await self.ap.scout_locations(names)
        except Exception as exc:
            raise ConnectionError(
                "cannot get the seed cache; AP session refused") from exc
        if set(scouts) != expected_ids:
            raise FatalClientError(
                f"incomplete scouts: {len(scouts)}/{len(expected_ids)}")
        self.state["scouts"] = {
            str(location_id): [info.item, info.location, info.player, info.flags]
            for location_id, info in scouts.items()
        }
        self.state_store.save()
        self.log(f"seed cache saved: {len(scouts)} placements")

    async def _connect_ap(self):
        self._ap_session_ready = False
        await self.ap.connect()
        try:
            await asyncio.wait_for(self.ap.data_package_event.wait(), 15.0)
        except asyncio.TimeoutError as exc:
            raise ConnectionError("BOTW data package not received within 15 s") from exc
        world_schema = self._world_schema()
        target_names = [target.name for target in load_targets(world_schema=world_schema)]
        slot_schema = int(self.ap.slot_data.get("client_schema", 0))
        expected_schema = (BOTW_CLIENT_SCHEMAS if self.ap.game == "Breath of the Wild"
                           else (CLIENT_SCHEMA,))
        if slot_schema not in expected_schema:
            raise FatalClientError(
                f"slot_data client_schema={slot_schema}; expected {expected_schema}. "
                + self._versions_hint())
        expected = set(target_names)
        if self.ap.game == "Breath of the Wild":
            expected.discard(GOAL_LOCATION)
        mismatch = package_mismatch(expected, set(self.ap.location_id_by_name))
        if mismatch:
            raise FatalClientError("data package incompatible: " + mismatch)
        identity = (self.ap.seed_name or "unknown-seed", self.ap.team,
                    self.ap.slot, self.ap.data_package_checksum)
        if self._session_identity is not None and identity != self._session_identity:
            raise FatalClientError(
                "the room or the slot changed during the game; restart the client")
        self._session_identity = identity
        # Options may leave locations out of the seed (shops): only those of
        # the seed are scouted and sent.
        seed = getattr(self.ap, "seed_locations", set())
        target_names = [name for name in target_names
                        if name == GOAL_LOCATION or not seed
                        or self.ap.location_id_by_name[name] in seed]
        self._session_locations = set(target_names)
        self.state = self.state_store.select(*identity)
        self.ap.last_death_link = max(
            self.ap.last_death_link,
            float(self.state.get("last_death_link") or 0.0))
        await self._load_scouts(
            [name for name in target_names if name != GOAL_LOCATION])
        self._acknowledge_checks()
        self._resend_unknown_checks()
        self._send_retired_checks()
        await self.ap.sync()
        if self.state.get("goal_sent"):
            # Sent to another room of this seed, maybe: said again, once per connection.
            await self.ap.send_goal()
        self._ap_session_ready = True

    async def _connect_game(self):
        self._quest_started = self._quest_finished = False
        self._towers_unactivated, self._towers_repaired = set(), set()
        self._tower_retry_after = 0.0
        connect_task = asyncio.create_task(asyncio.to_thread(self.game.connect, self.log))
        try:
            await asyncio.shield(connect_task)
        except asyncio.CancelledError:
            # Indexing still owns the process handle until its worker returns.
            await connect_task
            raise
        token = session_token(self._session_identity)
        self._session_token = token
        if self.native_mode:
            from .presentation_session import NativePresentationSession
            self._close_presentations()
            try:
                if self.native_presentations:
                    factory = self.presentation_factory or NativePresentationSession
                    self.presentations = factory(
                        self.state_store.path, self._session_identity, self.game)
                if self.native_delivery:
                    from .native_delivery import CemuNativeDeliveryBackend
                    factory = self.delivery_factory or CemuNativeDeliveryBackend
                    kwargs = ({"catalog": self.delivery_catalog_path}
                              if self.delivery_catalog_path is not None else {})
                    if factory is CemuNativeDeliveryBackend:
                        kwargs["report"] = self.log
                    backend = factory(
                        self.game, self._session_identity[0],
                        self._session_identity[2], token, **kwargs)
                    self.deliveries = DeliveryCoordinator(backend)
                    checkpoint = backend.checkpoint()
                    self._native_session_bound = (
                        (checkpoint.seed, checkpoint.slot)
                        == (self._session_identity[0], self._session_identity[2]))
                if getattr(self.game, "cave", None) is not None:
                    from .hud_indicator import HudIndicator
                    self.hud = HudIndicator(self.game.process, self.game.cave)
                if self.tip_factory is not None:
                    self.tips = self.tip_factory(self.game)
                    self.log("AP journal: tip frame active")
                    # A tip on screen when the game loop restarted is shown
                    # again, not lost with the previous channel object.
                    if self._journal_current is not None:
                        self._journal_pages.insert(0, self._journal_current)
                        self._journal_current = None
                    # Announced once the game can show it (the AP connection
                    # comes first, while Cemu is still loading).
                    if not self._journal_connected_once:
                        self._journal_connected_once = True
                        self._journal_note(f"{{1}}Connected{{/}} to Archipelago: slot "
                                           f"{{2}}{self.ap.slot_name or self.ap.slot}{{/}}")
            except Exception as exc:
                self._close_presentations()
                raise FatalClientError(f'native mode unavailable: {exc}') from exc
            if self.native_delivery and self._native_session_bound:
                await self._reconcile_rune_selection()
            self.game.locations.previous = None
            self.safe_after = time.monotonic() + 2.0
            return
        try:
            await asyncio.to_thread(self.game.bind_ap_session, token)
        except RuntimeError as exc:
            raise FatalClientError(str(exc)) from exc
        # Start disarmed. _lease_loop only enables the mailbox 0x0BADF00E
        # selective Obj_DungeonClearSeal filter after all guards passed.
        self.game.set_blocking(False)
        self.game.cave.sub_disarm()
        self.game.locations.previous = None
        self.safe_after = time.monotonic() + 2.0

    async def _reconcile_rune_selection(self):
        """Repair a rune committed while no companion was there to sync it.

        A step is APPLIED once its cursor is saved and is never replayed, so a
        companion stopped between the commit and the selection sync would
        leave the running game without the rune on its wheel until a reload.
        The check is idempotent: it only acts when the live selection object
        disagrees with PlayerEquipItemType (botw_client/rune_selection.py).
        """
        sync = getattr(self.game, "sync_rune_selection", None)
        if sync is None:
            return
        try:
            outcome = await asyncio.to_thread(sync)
        except Exception as exc:  # noqa: BLE001 - a repair must not block the session
            self.log(f"connection: rune selection not checked ({exc})")
            return
        if outcome.status not in ("no_rune", "in_sync"):
            self.log(f"connection: {outcome.summary()}")

    async def _ensure_native_session(self) -> bool:
        if not self.native_delivery or self.deliveries is None:
            return True
        if self._native_session_bound:
            self._say_master_mode_played()
            return True
        if time.monotonic() < self._native_delivery_retry_after:
            return False
        if not self._save_mode_allows_binding():
            return False
        binder = getattr(self.deliveries.backend, "bind_session", None)
        if binder is None:
            raise FatalClientError("native backend without session binding")
        result = await asyncio.to_thread(binder)
        if result.status in (DeliveryStatus.APPLIED,
                             DeliveryStatus.ALREADY_APPLIED):
            self._native_session_bound = True
            self._native_delivery_retry_after = 0.0
            self.game.delivery_block_reason = 'session bound; waiting for the presentation conditions'
            self.log("BOTW save bound to the AP session")
            self._played_until = time.monotonic() + master_mode.PLAYED_SECONDS
            self._say_master_mode_played()
            return True
        if result.status is DeliveryStatus.DEFERRED:
            self.game.delivery_block_reason = (
                'binding deferred; automatic retry'
                + (f' ({result.detail})' if result.detail else ''))
            self._native_delivery_retry_after = time.monotonic() + 0.5
            return False
        raise FatalClientError(
            f"native binding refused ({result.status.value}): {result.detail}")

    def _slot_master_mode(self) -> bool:
        """The seed's Master Mode chests are locations (the world's master_mode)."""
        slot = getattr(self.ap, "slot_data", None)
        return isinstance(slot, dict) and bool(slot.get("master_mode"))

    def _say_master_mode_played(self) -> None:
        """A seed without master_mode in a Master Mode save: said once, the mode read
        for PLAYED_SECONDS after binding (a load writes it a frame after the rest)."""
        if self._master_mode_said or time.monotonic() > self._played_until or self._slot_master_mode():
            return
        if master_mode.read(self.game):
            self._master_mode_said = True
            self.log(master_mode.PLAYED)

    def _save_mode_allows_binding(self) -> bool:
        """master_mode (botw_client/master_mode.py): a save is bound once its mode,
        read with Link in the world, stays Master Mode a second; a Normal mode save
        stops the client. Other seeds bind as before."""
        if not self._slot_master_mode():
            return True
        in_world = getattr(self.deliveries.backend, "_link_in_world", None)
        if in_world is not None and not in_world():
            self._save_mode.reset()
            self.game.delivery_block_reason = "binding deferred; waiting for Link in the world"
            self._native_delivery_retry_after = time.monotonic() + 0.5
            return False
        mode = self._save_mode.settled(master_mode.read(self.game), time.monotonic())
        if mode is None:
            self.game.delivery_block_reason = "binding deferred; reading the save's mode"
            self._native_delivery_retry_after = time.monotonic() + 0.25
            return False
        if not mode:
            raise FatalClientError(master_mode.REFUSAL)
        return True

    async def _lease_loop(self):
        """Renew the selective shrine-reward lease; disarm on every exit."""
        try:
            while not self.stop_event.is_set() and self.game.cave:
                if self.native_mode:
                    await asyncio.sleep(BLOCK_REFRESH_SECONDS)
                    continue
                if self.game.healthy():
                    self.game.set_blocking(True)
                else:
                    self.game.set_blocking(False)
                await asyncio.sleep(BLOCK_REFRESH_SECONDS)
        except Exception as exc:
            self.lease_error = exc
        finally:
            try:
                self.game.set_blocking(False)
                if self.game.cave and not self.native_mode:
                    self.game.cave.sub_disarm()
            except Exception:
                pass

    async def _border_loop(self):
        """region_lock: the sign at a closed region's border (botw_client/region_border.py),
        every BORDER_SECONDS from Link's position and the game's flags; let go at the end."""
        retry_after, ticked = 0.0, None
        try:
            while not self.stop_event.is_set() and self.game.cave:
                await asyncio.sleep(BORDER_SECONDS)
                now = time.monotonic()
                if ticked is not None:
                    self._border_gap = max(self._border_gap, now - ticked)
                ticked = now
                slot = getattr(self.ap, "slot_data", None)
                slot = slot if isinstance(slot, dict) else {}
                if (not self.native_delivery or not slot.get("region_lock")
                        or time.monotonic() < retry_after):
                    continue
                try:
                    if self._border is None:
                        self._border = await asyncio.to_thread(self._make_border, slot)
                    state = await asyncio.to_thread(self._border.tick)
                except Exception as exc:  # noqa: BLE001 - the sign must not stop the session
                    failure = f"{type(exc).__name__}: {exc}"
                    if failure != self._border_failure:
                        self.log(f"region border unavailable: {failure}")
                        self._border_failure = failure
                    retry_after = time.monotonic() + 5.0
                    if self._border is not None:     # a return under way: the flag back at once
                        try:
                            await asyncio.to_thread(self._border.release)
                        except Exception:  # noqa: BLE001 - tried again at the next tick
                            pass
                    continue
                self._log_border(state)
        finally:
            if self._border is not None:
                try:
                    self._border.release()
                except Exception:  # noqa: BLE001 - Cemu may be gone: the timers lapse alone
                    pass
                self._border = None

    async def _feed_loop(self):
        """PopTracker's UAT (botw_client/uat.py): Link's region and position in the MainField,
        read every FEED_SECONDS, nothing written; the server closed at the end. Universal
        Tracker's map reads them from the room (RoomThrottle: seldom)."""
        from .region_border import FieldReader, load_areas
        from .uat import FEED_SECONDS, RoomThrottle, UatServer, room_set, whereabouts
        server, room = UatServer(log=self.log), RoomThrottle()
        if await server.start() is not None:
            self.log(f"PopTracker (UAT): Link's whereabouts at port {server.port}")
        reader = None
        try:
            while not self.stop_event.is_set() and self.game.cave:
                await asyncio.sleep(FEED_SECONDS)
                try:
                    if reader is None:
                        process, cave = self.game.process, self.game.cave
                        reader = FieldReader(lambda guest, size: process.read(cave.base + guest, size))
                    if self._border_areas is None:
                        self._border_areas = await asyncio.to_thread(load_areas)
                    (_kind, _name, field, position), heading = await asyncio.to_thread(
                        lambda: (reader.where(), reader.heading()))
                    values = whereabouts(field, position, self._border_areas, heading)
                except Exception as exc:  # noqa: BLE001 - the tracker must not stop the session
                    failure = f"{type(exc).__name__}: {exc}"
                    if failure != self._feed_failure:
                        self.log(f"PopTracker (UAT): Link's position unavailable: {failure}")
                        self._feed_failure = failure
                    await asyncio.sleep(5.0)
                    continue
                if not values:
                    continue
                await server.set(**values)
                ap = self.ap
                if getattr(ap, "connected", False) and getattr(ap, "slot", None) is not None and room.due(values):
                    try:
                        await ap.send(room_set(ap.team, ap.slot, values))
                        room.sent(values)
                    except Exception:  # noqa: BLE001 - sent again at the next move
                        pass
        finally:
            await server.close()

    async def _rune_loop(self):
        """regional_runes: the rune gate's mask from the runes received for Link's region
        (botw_client/regional_runes.py), every RUNE_SECONDS; out of the MainField (a shrine, a
        Divine Beast) the last region stands, kept with the state. A line in the journal on
        entering a region, once a regional rune is received."""
        from .region_border import FieldReader, load_areas
        from .regional_runes import allowed, line, mask, regional_items
        reader, written, told = None, None, None
        while not self.stop_event.is_set() and self.game.cave:
            await asyncio.sleep(RUNE_SECONDS)
            slot = getattr(self.ap, "slot_data", None)
            if (not self.native_delivery or not isinstance(slot, dict) or not slot.get("regional_runes")
                    or not getattr(self.ap, "items_synchronized", False)):
                continue
            try:
                cave = self.game.cave
                if reader is None:
                    process = self.game.process
                    reader = FieldReader(lambda guest, size: process.read(cave.base + guest, size))
                if self._border_areas is None:
                    self._border_areas = await asyncio.to_thread(load_areas)
                _kind, _name, field, position = await asyncio.to_thread(reader.where)
                self._rune_field = bool(field)
                here = self._border_areas.region_at(position[0], position[2]) if field and position else None
                if here and here != self.state.get("rune_region"):
                    self.state["rune_region"] = here
                    self.state_store.save()
                region = self.state.get("rune_region")
                received = [self.ap.item_name(item) for item in self.ap.received_items.values()]
                value = mask(received, region, self.game.item_map)
                if not await asyncio.to_thread(cave.set_rune_mask, value):
                    continue                        # a pack without the gate
                if value != written:
                    self.log(f"regional runes: {region or 'no region yet'}, refused mask {value:#04x}")
                    written = value
                works = allowed(received, region, self.game.item_map)
                if region and region != told and set(received) & set(regional_items(self.game.item_map)):
                    self._journal_note(line(region, works))
                    told = region
            except Exception as exc:  # noqa: BLE001 - the runes must not stop the session
                failure = f"{type(exc).__name__}: {exc}"
                if failure != self._rune_failure:
                    self.log(f"regional runes unavailable: {failure}")
                    self._rune_failure = failure
                await asyncio.sleep(5.0)

    def _make_border(self, slot):
        import zlib
        from .region_border import RegionBorder, load_areas
        from .region_return import RegionReturn
        from .region_lock import map_flags, reached
        from .travel_points import PARAGLIDER
        if self._border_areas is None:
            self._border_areas = load_areas()
        areas, maps = self._border_areas, map_flags(self.game.item_map)
        process, cave = self.game.process, self.game.cave

        def read(guest, size):
            return process.read(cave.base + guest, size)

        def write(guest, data):
            return bool(process.write(cave.base + guest, data))

        def get(flag, kind):
            live = self.game.live
            return live.get(zlib.crc32(flag.encode()) & 0xFFFFFFFF, kind) if live else None

        def closed():
            # Before the Paraglider the game keeps Link on the Plateau itself: no fog nor
            # message there. A return lowers the flag a moment, the Paraglider still held.
            if not back.lowered and not get(PARAGLIDER, "bool"):
                return None
            opened = reached(slot, get, maps)
            return None if opened is None else areas.regions - opened

        def set_flag(flag, value):
            live, hash_u32 = self.game.live, zlib.crc32(flag.encode()) & 0xFFFFFFFF
            guest = live.index["bool"].get(hash_u32) if live else None
            if guest is None or read(guest + 8, 4) != hash_u32.to_bytes(4, "big"):
                return False        # the flag's object checked before a raw write
            return bool(live.set(hash_u32, value))

        def playing():
            """Link in the world (no menu, dialogue, event or loading: the delivery
            backend's guard), alive, and no event running: a fast travel's departure
            (Demo005_0) leaves Link in the world, and closes the message at every frame
            as soon as it starts, its sound each time, before the hold sees it shown."""
            from tools.cemu.autonomous_eventflow import event_running
            life = get("CurrentHart", "s32")
            in_world = getattr(getattr(getattr(self, "deliveries", None), "backend", None), "playing", None)
            return (life is not None and life > 0 and (in_world is None or bool(in_world()))
                    and not event_running(process, cave.base))

        back = RegionReturn(read, write, get, set_flag, areas)
        return RegionBorder(read, write, cave.hold_center, areas, closed, back=back, playing=playing,
                            closures=getattr(cave, "center_closures", None))

    def _log_border(self, state):
        nearest = state.get("nearest")
        zone = None
        if nearest:
            # By distance: a menu or a window near the border logs nothing.
            zone = (nearest[0], "message" if state.get("near") else "fog")
        if zone != self._border_zone:
            self._border_zone = zone
            if zone:
                self.log(f"region border: {nearest[0]} closed, {nearest[1]:.0f} m away: {zone[1]}")
            else:
                self.log("region border: no closed region near")
        closures = state.get("closures") or 0
        if closures > self._border_closures:
            self.log(f"region border: the game closed the held message ({closures} so far): "
                     f"asked again in {max(state.get('backoff') or 0.0, 0.0):.0f} s")
        self._border_closures = closures
        back = state.get("back") or {}
        phase, result = back.get("phase"), back.get("result")
        before, said = self._border_return or (None, None)
        busy = ("aimed", "landing")
        if phase == "aimed" and before not in busy:
            target = ", ".join(f"{c:.1f}" for c in back["target"])
            self.log(f"region lock: no safe ground known outside, Link sent to the Great Plateau's clifftop ({target})"
                     if back.get("fallback") else f"region lock: Link sent back to ({target})")
        if result and (result != said or (before in busy and phase not in busy)):
            self.log(f"region lock: {result}")
            if result == "returned":
                self._border_note(back.get("region"))
        self._border_return = (phase, result)
        missed = back.get("missed") or (0, {})
        if missed[0] != self._border_missed:
            self._border_missed = missed[0]
            why = ", ".join(f"{reason} {ticks * BORDER_SECONDS:.1f} s" for reason, ticks in missed[1].items())
            self.log(f"region lock: in a closed region without a return: {why}")

    def _border_note(self, region):
        """The journal's line once Link is sent back out of `region`: what opens it. Not twice
        while it waits to be shown (a few returns in a row)."""
        import zlib
        from .ap_journal import region_locked_line
        from .region_lock import INNER_REGIONS, map_flags
        if not region:
            return
        outer = INNER_REGIONS.get(region)
        flag = map_flags(self.game.item_map).get(outer or region)
        live = self.game.live
        held = bool(flag and live and live.get(zlib.crc32(flag.encode()) & 0xFFFFFFFF, "bool"))
        line = region_locked_line(region, held, outer)
        if all(markup != line for markup, _tag in getattr(self, "_journal_notes", ())):
            self._journal_note(line)

    def _border_report(self) -> str:
        from .region_return import report as return_report
        state = self._border.state if self._border is not None else None
        if not state:
            slot = getattr(self.ap, "slot_data", None)
            slot = slot if isinstance(slot, dict) else {}
            return ("region border: region_lock is off in this slot" if not slot.get("region_lock")
                    else "region border: not started yet")
        position = state["position"]
        where = ("(" + ", ".join(f"{c:.1f}" for c in position) + ")") if position else "unreadable"
        nearest = state["nearest"]
        closed = state["closed"]
        gap, self._border_gap = self._border_gap, 0.0
        return "\n".join((
            "region border:",
            f"  stage {state['stage']!r}, map {state['map']!r}, in the MainField: {state['field']}",
            f"  Link at {where}, region {state['region']}",
            f"  closed: {', '.join(closed) if closed else ('none' if closed is not None else 'unknown')}",
            f"  nearest closed: {f'{nearest[0]}, {nearest[1]:.1f} m' if nearest else 'none near'}",
            f"  fog {tuple(round(v, 2) for v in state['fog']) if state['fog'] else 'none'},"
            f" message {'held' if state['message'] else 'none'}",
            return_report(state.get("back")),
            f"  longest gap between two ticks since the last /ap-border: {gap:.2f} s"
            f" (every {BORDER_SECONDS} s asked)"))

    def _received_before(self, index: int, name: str) -> int:
        # A regional rune counts the copies of its rune of every region (items.delivery_key).
        item_map = getattr(getattr(self, "game", None), "item_map", None) or {}
        key = delivery_key(item_map, name)
        return sum(
            1 for prior_index, prior in self.ap.received_items.items()
            if prior_index < index and delivery_key(item_map, self.ap.item_name(prior)) == key)

    def _has_save_ledger(self) -> bool:
        # Test doubles predating the optional fallback represent the ledger
        # implementation; the real BotwGame states availability explicitly.
        return bool(getattr(self.game, "save_ledger_available", True))

    def _delivery_position(self) -> tuple[int, int]:
        if self._has_save_ledger():
            return self.game.delivery_position()
        applied = {int(value) for value in self.state["applied"]}
        index = 0
        while index in applied:
            index += 1
        return index, int(self.state["steps"].get(str(index), 0))

    def _set_delivery_position(self, index: int, step: int = 0):
        if self._has_save_ledger():
            self.game.set_delivery_position(index, step)
            return
        self.state["steps"].clear()
        if step:
            self.state["steps"][str(index)] = step

    def _discover_received(self):
        if not getattr(self.ap, "items_synchronized", True):
            return
        if self.native_delivery:
            if self.deliveries is None:
                raise FatalClientError("native delivery backend missing")
            checkpoint = self.deliveries.backend.checkpoint()
            expected = (self._session_identity[0], self._session_identity[2])
            if (checkpoint.seed, checkpoint.cursor) == ("token:0", 0):
                # Seen in play: Link died on a new game just after its binding, and
                # the reload went back to the save from before it, untouched
                # again: it is bound again, as a new game is.
                if self._native_session_bound:
                    self.log("BOTW save reloaded from before its binding: binding it again")
                self._native_session_bound = False
                self._quest_started = self._quest_finished = False    # the quest is gone with it
                return
            if (checkpoint.seed, checkpoint.slot) != expected:
                raise FatalClientError(
                    "BOTW save not bound to this AP session: "
                    f"{checkpoint.seed}/{checkpoint.slot}, expected "
                    f"{expected[0]}/{expected[1]}")
            cursor_index, cursor_step = checkpoint.cursor >> 8, checkpoint.cursor & 0xFF
            if cursor_index > len(self.ap.received_items):
                return
            # Highest index ever delivered: after a save reload moved the
            # cursor back, what lies below it is given back, not new. A state
            # written before this was tracked still knows its applied list:
            # the cursor it last saw.
            known = [int(value) for value in self.state["applied"]]
            high = max(cursor_index, max(known, default=-1) + 1)
            if high > int(self.state.get("delivered_high", 0)):
                self.state["delivered_high"] = high
                self.state_store.save()
            applied = set(range(cursor_index))
            desired_apply = [index for index in sorted(self.ap.received_items)
                             if index >= cursor_index]
            changed = self.state["apply_queue"] != desired_apply
            self.state["apply_queue"] = desired_apply
            if set(int(value) for value in self.state["applied"]) != applied:
                self.state["applied"] = sorted(applied)
                changed = True
            desired_steps = ({str(cursor_index): cursor_step}
                             if cursor_step else {})
            if self.state["steps"] != desired_steps:
                self.state["steps"] = desired_steps
                changed = True
            shown = {int(value) for value in self.state["shown"]}
            queued = {int(value) for value in self.state["display_queue"]}
            for index in sorted(self.ap.received_items):
                if index not in shown and index not in queued:
                    self.state["display_queue"].append(index)
                    queued.add(index)
                    changed = True
            if changed:
                self.state["display_queue"].sort()
                self.state_store.save()
            return
        if not self.native_presentations:
            try:
                self.game.bind_ap_session(self._session_token)
            except RuntimeError as exc:
                raise FatalClientError(str(exc)) from exc
        if self.native_presentations or not self._has_save_ledger():
            applied = {int(value) for value in self.state["applied"]}
            desired_apply = [index for index in sorted(self.ap.received_items)
                             if index not in applied]
            changed = self.state["apply_queue"] != desired_apply
            self.state["apply_queue"] = desired_apply
            shown = {int(value) for value in self.state["shown"]}
            queued = {int(value) for value in self.state["display_queue"]}
            for index in sorted(self.ap.received_items):
                if index not in shown and index not in queued:
                    self.state["display_queue"].append(index)
                    queued.add(index)
                    changed = True
            if changed:
                self.state["display_queue"].sort()
                self.state_store.save()
            return
        cursor_index, cursor_step = self._delivery_position()
        if self._last_game_cursor is not None and cursor_index < self._last_game_cursor:
            self.log(f"BOTW rollback detected: AP items resume at #{cursor_index}")
        self._last_game_cursor = cursor_index
        if cursor_index > len(self.ap.received_items):
            # ReceivedItems may still be arriving after Sync.
            return
        applied = set(range(cursor_index))
        shown = {int(value) for value in self.state["shown"]}
        display_queue = {int(value) for value in self.state["display_queue"]}
        desired_apply = [index for index in sorted(self.ap.received_items)
                         if index >= cursor_index]
        changed = self.state["apply_queue"] != desired_apply
        self.state["apply_queue"] = desired_apply
        if set(int(value) for value in self.state["applied"]) != applied:
            self.state["applied"] = sorted(applied)
            changed = True
        self.state["steps"] = ({str(cursor_index): cursor_step}
                               if cursor_step else {})
        for index in sorted(self.ap.received_items):
            if index not in shown and index not in display_queue:
                self.state["display_queue"].append(index)
                display_queue.add(index)
                changed = True
        if changed:
            self.state["display_queue"].sort()
            self.state_store.save()

    def _safe_now(self) -> bool:
        now = time.monotonic()
        if now < self.safe_after:
            self.game.delivery_block_reason = (
                f"event settling {self.safe_after - now:.1f}s")
            return False
        return self.game.safe_for_delivery()

    def _log_delivery_wait(self):
        queues = sum(len(self.state[name]) for name in (
            "apply_queue", "display_queue", "location_display_queue"))
        now = time.monotonic()
        if queues and now >= self._next_delivery_wait_log:
            reason = self.game.delivery_block_reason
            session = getattr(self, 'presentations', None)
            backend = getattr(session, 'backend', None)
            submission = getattr(backend, 'last_submission', None)
            native_wait = getattr(backend, 'wait_reason', None)
            if self._presentation_status in ('queued', 'waiting_ready') and isinstance(native_wait, str):
                # The client's gate may say ready while the presentation's holds:
                # its own reason, with what it sees.
                reason = native_wait
                detail = getattr(backend, 'wait_detail', None)
                detail = detail() if callable(detail) else None
                if isinstance(detail, str):
                    reason += f' ({detail})'
                elif native_wait.startswith('game not yet stable'):
                    # The client's gate said no: its reason.
                    reason += f' ({self.game.delivery_block_reason})'
            if (self._presentation_status in ('queued', 'waiting_ready')
                    and isinstance(submission, dict) and submission.get('status') == 'deferred'):
                reason = ('native resource unavailable; announcement not submitted, '
                          'automatic retry pending')
            elif (self._presentation_status in ('queued', 'waiting_ready')
                    and isinstance(submission, dict) and submission.get('status') == 'refused'):
                reason = ('native refusal without action; automatic retry once the '
                          'presentation conditions are back')
            if self._presentation_status in ('refused', 'uncertain'):
                reason = ('presentation queue blocked (' + self._presentation_status
                          + '); follow the /ap-replay command given')
                session = getattr(self, 'presentations', None)
                head = session.blocked_head() if session is not None else None
                if head and 'replay_after_incarnation' in head:
                    reason = ('replay already authorized; waiting for the restart '
                              'and the native presentation conditions; '
                              'do not repeat /ap-replay')
            self.log(f"deliveries waiting ({queues}): "
                     f"{reason}")
            self._next_delivery_wait_log = now + 5.0

    async def _apply_one_received(self):
        if not getattr(self.ap, "items_synchronized", True):
            return
        if not self.state["apply_queue"] or not self._safe_now():
            return
        index = int(self.state["apply_queue"][0])
        item = self.ap.received_items.get(index)
        if item is None:
            return
        name = self.ap.item_name(item)
        if not name:
            raise FatalClientError(f"AP item {item.item} without a name in the data package")
        if name not in self.game.item_map:
            raise FatalClientError(f"AP item without a BOTW action: {name}")
        before = self._received_before(index, name)
        cursor_index, step = self._delivery_position()
        if cursor_index != index:
            return
        action_count = self.game.item_action_count(name, before)
        if step > action_count:
            raise FatalClientError(
                f"AP cursor #{index}: invalid step {step}/{action_count}")
        if step < action_count:
            await asyncio.to_thread(self.game.apply_item_step, name, step, before)
            step += 1
            if step < action_count:
                await asyncio.to_thread(self._set_delivery_position, index, step)
            self.state_store.save()
        if step == action_count:
            await asyncio.to_thread(self._set_delivery_position, index + 1, 0)
            if index not in self.state["applied"]:
                self.state["applied"].append(index)
                self.state["applied"].sort()
            self.state["apply_queue"].remove(index)
            self.state["steps"].clear()
            self.state_store.save()
            self.log(f"item applied #{index}: {name}")

    async def _apply_one_received_native(self):
        if (not self.native_delivery or self.deliveries is None
                or not getattr(self.ap, "items_synchronized", True)
                or not self.state["apply_queue"]
                or time.monotonic() < self._native_delivery_retry_after):
            return
        if not self._room_record_read():
            self.game.delivery_block_reason = "reading the room's record of the items already given"
            return
        checkpoint = await asyncio.to_thread(self.deliveries.backend.checkpoint)
        index, step = checkpoint.cursor >> 8, checkpoint.cursor & 0xFF
        if int(self.state["apply_queue"][0]) != index:
            return
        if (self.native_presentations
                and index not in self.state["presentation_completed"]):
            return
        item = self.ap.received_items.get(index)
        if item is None:
            return
        name = self.ap.item_name(item)
        if not name:
            raise FatalClientError(f"AP item {item.item} without a name in the data package")
        run = 1 if step == 0 and self._upgrade_waits(index, name) else self._skip_run(index, step)
        if run:
            await self._skip_items(index, name, run)
            return
        before = self._received_before(index, name)
        variant = self._rune_variant(index, name, before)
        try:
            steps = (self.deliveries.backend.catalog.steps(name, before, variant) if variant
                     else self.deliveries.backend.catalog.steps(name, before))
        except (KeyError, ValueError) as exc:
            raise FatalClientError(f"AP item without a native delivery: {exc}") from exc
        if step >= len(steps):
            raise FatalClientError(
                f"AP cursor #{index}: invalid step {step}/{len(steps)}")
        restored = index < int(self.state.get("delivered_high", 0))
        quiet = restored or self._bulk(index)
        # A region's map opens on the game's map, which the Slate has only once
        # the Great Plateau's tower gave it one (a starting map comes right after
        # the intro): before, its silent twin reveals it, its journal line alone.
        # So does the Sheikah Sensor, whose download plays on the map, as the
        # first tower gives it (Demo004_0).
        unmapped = False
        if not quiet and any(m.get("kind") in ("map_open", "sensor_download", "sensor_power_up")
                             for m in steps[step].get("mutations", ())):
            has_map = getattr(self.game, "slate_has_map", None)
            unmapped = has_map is not None and not await asyncio.to_thread(has_map)
        # A step hosted in the quiet flowchart has no window of its own
        # (horse gear): given quietly, it is named by the summary.
        catalog_flow = getattr(self.deliveries.backend.catalog, "data", {}).get("flow")
        windowless = steps[step].get("flow") not in (None, catalog_flow)
        silent = quiet and (bool(steps[step].get("quiet_entry")) or windowless)
        if (not restored and self._bulk(index) and not self.state.get("bulk_batch")
                and not getattr(self, "_bulk_told", False)):
            # Their lines are not shown: the journal says they are coming.
            count = sum(1 for value in self.state["apply_queue"]
                        if self._bulk(int(value)) and not self._skippable(int(value)))
            self._journal_note(f"{{1}}{count} items{{/}} of a release on their way, "
                               "listed once all are given")
            self._bulk_told = True
        # Dropped at Link's feet, the pouch full: what is left is the commit.
        dropped = (self.state.get("drop_cursor") == checkpoint.cursor
                   and bool(steps[step].get("drop_entry")))
        horse = next((m for m in steps[step].get("mutations", ())
                      if m.get("kind") == "register_horse"), None)
        if horse is not None and not dropped:
            # Written in a stable slot first, then its entry commits. The
            # stables full, its drop twin commits: the horse created by Link
            # the first time, not again when given back.
            outcome = await self._register_horse(horse, name, restored)
            if outcome is None:
                return
            if outcome == "full":
                self.state["drop_cursor"] = checkpoint.cursor
                self.state_store.save()
                self._native_delivery_retry_after = 0.0
                return
        command = DeliveryCommand(
            self._session_identity[0], self._session_identity[2], index, name,
            step, len(steps), before, quiet=quiet or unmapped,
            pickup=self._repeat_filler(index) and not dropped, drop=dropped, variant=variant)
        result = await asyncio.to_thread(self.deliveries.deliver, command)
        if result.status in (DeliveryStatus.APPLIED,
                             DeliveryStatus.ALREADY_APPLIED):
            if dropped:
                self.state.pop("drop_cursor", None)
                self.state_store.save()
            trap = next((m for m in steps[step].get("mutations", ())
                         if m.get("kind") in ("trap", "native_trap")), None)
            if trap is not None:
                announcement = self._trap_announcement(index)
                if not silent:
                    # The trap has no window, and nothing announced it: once it
                    # has struck, the journal names it (the server's line) and
                    # says what it did, in one tip. Given back after a reload,
                    # it is spent without effect and without a word.
                    from .ap_journal import trap_note
                    notes = [trap_note(announcement, name, trap["value"])]
                    if trap["kind"] == "native_trap":
                        # Committed: the client plays it (_native_trap_tick), and
                        # names it once it has struck.
                        self._native_traps.append(trap["target"])
                        self._native_trap_notes.append(notes)
                    else:
                        for line in notes:
                            self._journal_note(line)
            elif silent and step == 0:
                # Given back, or sent by a release, without its window: named
                # in one AP summary.
                batch = "replay_batch" if restored else "bulk_batch"
                self.state.setdefault(batch, []).append(name)
                self.state_store.save()
            elif command.pickup:
                actor = self._pickup_actor(name)
                if actor:
                    self._pickups.append((actor, PICKUP_ATTEMPTS))
            if variant and step == len(steps) - 1 and not restored:
                self._journal_note(f"{{1}}{' / '.join(self._rune_upgrades(name))}{{/}} given with it")
            self._native_delivery_retry_after = 0.0
            self._discover_received()
            self.log(f"native step committed #{index}/{step}: {name}"
                     + (f" ({result.detail})" if result.detail else ""))
            return
        if result.status is DeliveryStatus.DEFERRED:
            self.game.delivery_block_reason = (
                'delivery deferred; automatic retry'
                + (f' ({result.detail})' if result.detail else ''))
            self._native_delivery_retry_after = time.monotonic() + 0.5
            return
        if result.status is DeliveryStatus.INVENTORY_FULL:
            self.game.delivery_block_reason = result.detail or "inventory full"
            actor = steps[step].get("capacity_actor")
            if steps[step].get("drop_entry") and actor:
                # The game said "pouch full": the item falls at Link's feet
                # and the queue goes on (botw_client/item_drop.py). Created
                # first, committed after: a crash between gives it twice.
                outcome = await asyncio.to_thread(self.deliveries.backend.drop_item, actor)
                if outcome == "ok":
                    self.state["drop_cursor"] = checkpoint.cursor
                    self.state_store.save()
                    self._journal_note(f"Pouch full: {{1}}{name}{{/}} fell at your feet")
                    self.log(f"native step #{index}/{step}: {name} dropped at Link's feet")
                    self._native_delivery_retry_after = 0.0
                else:
                    self.log(f"native step #{index}/{step}: {name} not dropped ({outcome})")
                    self._native_delivery_retry_after = time.monotonic() + 5.0
                return
            self._native_delivery_retry_after = time.monotonic() + 5.0
            return
        raise FatalClientError(
            f"native delivery #{index}/{step} blocked ({result.status.value}): "
            f"{result.detail}")

    def _rune_upgrades(self, name: str) -> list[str]:
        """regional_runes: the "+" of the rune `name` is a copy of (Remote Bomb+)."""
        item_map = getattr(getattr(self, "game", None), "item_map", None) or {}
        rune = item_map.get(name, {}).get("delivery", {}).get("rune")
        return [other for other, entry in item_map.items()
                if rune and entry.get("delivery") == {"kind": "rune_upgrade", "rune": rune}]

    def _upgrade_waits(self, index: int, name: str) -> bool:
        """regional_runes: a rune's "+" before any copy of the rune would leave its
        icon on the HUD and an empty slot, the rune unusable: passed over, it comes
        with the rune's first copy (_rune_variant)."""
        item_map = getattr(getattr(self, "game", None), "item_map", None) or {}
        delivery = item_map.get(name, {}).get("delivery", {})
        if delivery.get("kind") != "rune_upgrade" or self._received_before(index, delivery["rune"]):
            return False
        catalog = self.deliveries.backend.catalog
        copy = next((other for other, entry in item_map.items()
                     if entry.get("delivery", {}).get("kind") == "regional_rune"
                     and entry["delivery"].get("rune") == delivery["rune"]), None)
        return (1 in getattr(catalog, "skip_sizes", lambda: [])() and copy is not None
                and catalog.has_variant(copy, UPGRADED))

    def _rune_variant(self, index: int, name: str, before: int) -> str:
        """The first copy of a rune whose "+" came before it (_upgrade_waits):
        the rune, then the "+" without its window."""
        upgrades = self._rune_upgrades(name) if not before else []
        has = getattr(self.deliveries.backend.catalog, "has_variant", None)
        if not upgrades or has is None or not has(name, UPGRADED):
            return ""
        return UPGRADED if any(prior < index and self.ap.item_name(item) in upgrades
                               for prior, item in self.ap.received_items.items()) else ""

    def _skippable(self, index: int, before: int | None = None) -> bool:
        """After our goal, an item of our own collect (or release) that is not
        progression: not given (a thousand items or more, at two seconds each).
        Nor one with nothing left to give: a regional rune after its first copy
        (its region is read from the received items, by regional_runes and the
        map's icons), each copy a full event of 3 s. `before`: the copies of its
        kind received before it (_received_before)."""
        if not self.state.get("goal_sent") or index not in self.state.get("bulk_own", ()):
            return False
        item = self.ap.received_items.get(index)
        if item is None:
            return False
        if not item.flags & 1:
            return True
        name = self.ap.item_name(item)
        return self._gives_nothing(name, self._received_before(index, name) if before is None else before)

    def _gives_nothing(self, name: str, before: int) -> bool:
        """Every step of `name`'s delivery, at that tier, has no effect in the game."""
        try:
            steps = self.deliveries.backend.catalog.steps(name, before)
        except Exception:  # noqa: BLE001 - not in the catalogue: given as it comes
            return False
        return bool(steps) and all(
            step.get("mutations") and all(m.get("kind") == "already_owned" for m in step["mutations"])
            for step in steps)

    def _skip_run(self, index: int, step: int) -> int:
        """How many items, from `index`, one skip entry passes: the largest the
        catalogue has among the skippable items in a row; 0 to give this one."""
        sizes = getattr(self.deliveries.backend.catalog, "skip_sizes", lambda: [])()
        if step or not sizes or not self.state.get("goal_sent"):
            return 0
        # As one item, none passed before its AP presentation is done (_apply_one_received_native).
        presented = (set(self.state.get("presentation_completed", ()))
                     if getattr(self, "native_presentations", False) else None)
        item_map = getattr(getattr(self, "game", None), "item_map", None) or {}

        def kind(at: int) -> str:
            return delivery_key(item_map, self.ap.item_name(self.ap.received_items[at]))
        # The copies received before each item, counted once (_received_before for each is long).
        copies: Counter | None = None
        count = 0
        for expected, value in enumerate(self.state["apply_queue"], start=index):
            if int(value) != expected or (presented is not None and expected not in presented):
                break
            item = self.ap.received_items.get(expected)
            if item is not None and item.flags & 1 and copies is None:
                copies = Counter(kind(at) for at in self.ap.received_items if at < expected)
            if not self._skippable(expected, None if copies is None else copies[kind(expected)]):
                break
            if copies is not None:
                copies[kind(expected)] += 1
            count += 1
        return max((size for size in sizes if size <= count), default=0)

    async def _skip_items(self, index: int, name: str, run: int) -> None:
        command = DeliveryCommand(self._session_identity[0], self._session_identity[2], index, name,
                                  skip=run)
        restored = index < int(self.state.get("delivered_high", 0))
        upgrade = self._upgrade_waits(index, name)
        result = await asyncio.to_thread(self.deliveries.deliver, command)
        if result.status in (DeliveryStatus.APPLIED, DeliveryStatus.ALREADY_APPLIED):
            if upgrade:
                if not restored:
                    self._journal_note(f"{{1}}{name}{{/}} comes with your first {name.rstrip('+')}")
                self.log(f"native skip committed #{index}: {name} waits for its rune")
            elif not restored:
                # Counted by the release's summary (_flush_summaries); passed over again after a
                # reload, they are not news. A copy with nothing left to give is named there.
                items = [self.ap.received_items[at] for at in range(index, index + run)]
                kept = [self.ap.item_name(item) for item in items if item.flags & 1]
                self.state["skipped_count"] = int(self.state.get("skipped_count", 0)) + run - len(kept)
                self.state.setdefault("bulk_batch", []).extend(kept)
            if not upgrade:
                self.log(f"native skip committed #{index}-#{index + run - 1}: {run} items of our "
                         "collect after our goal, not given or with nothing left to give")
            self.state_store.save()
            self._native_delivery_retry_after = 0.0
            self._discover_received()
            return
        if result.status is DeliveryStatus.DEFERRED:
            self.game.delivery_block_reason = (
                'delivery deferred; automatic retry'
                + (f' ({result.detail})' if result.detail else ''))
            self._native_delivery_retry_after = time.monotonic() + 0.5
            return
        raise FatalClientError(f"native skip #{index} (+{run}) blocked ({result.status.value}): "
                               f"{result.detail}")

    async def _register_horse(self, mutation: dict, name: str, restored: bool) -> str | None:
        """A delivered horse (Epona, a Progressive Horse's) in the first free stable slot, under the
        name a stable gives it in the game's language (the pack's catalog):
        'registered' or 'already' (its entry commits next), 'full' (its drop
        twin commits; created by Link unless given back), None to ask again."""
        backend = self.deliveries.backend
        actor = mutation["target"]
        mane, saddle, reins = mutation["value"]
        names = getattr(getattr(backend, "catalog", None), "data", {}).get("horses", {}).get(actor, {})
        english = next((text for language, text in names.items() if language.endswith("en")), None)
        horse_name = names.get(self.game_language) or english or name
        # The journal names the horse in English, as the AP items: a Progressive Horse's own.
        shown = english or name
        outcome = await asyncio.to_thread(backend.register_horse, actor, horse_name, mane, saddle, reins)
        if outcome == "registered":
            self.log(f"{name} registered at the stables as {horse_name}")
            if not restored:
                self._journal_note(f"{{1}}{shown}{{/}} waits for you at the stables")
            return outcome
        if outcome == "already":
            return outcome
        if outcome == "full":
            if restored:
                self.log(f"{name}: the stables are full, not created again (given back)")
                return outcome
            # As the amiibo creates her (botw_client/item_drop.py).
            created = await asyncio.to_thread(backend.drop_item, actor, ahead=4.0, up=1.0, mode=2)
            if created == "ok":
                self.log(f"{name}: the stables are full, created by Link")
                self._journal_note(f"Stables full: {{1}}{shown}{{/}} waits for you here")
                return outcome
            outcome = f"not created by Link: {created}"
        self.log(f"{name} not registered yet ({outcome})")
        self._native_delivery_retry_after = time.monotonic() + 5.0
        return None

    async def _show_one_location_reward(self) -> bool:
        if self.native_presentations:
            raise RuntimeError('Legacy display is disabled in native presentation mode')
        if not self.state["location_display_queue"] or not self._safe_now():
            return False
        location_id = int(self.state["location_display_queue"][0])
        info = self.ap.scouted_locations.get(location_id)
        if info is None:
            return False
        name = self.ap.item_name(info)
        if not name:
            name = f"Item #{info.item}"
        recipient, recipient_game = self.ap.sender(info)
        location = self.ap.location_name(location_id) or str(location_id)
        displayed = await asyncio.to_thread(
            self.game.show_location_reward, name, recipient, recipient_game, location)
        if displayed:
            self.state["location_display_queue"].remove(location_id)
            if location_id not in self.state["location_shown"]:
                self.state["location_shown"].append(location_id)
                self.state["location_shown"].sort()
            self.state_store.save()
            self.log(f"reward shown: {location} -> {name} ({recipient})")
            return True
        return False

    async def _show_one_received(self):
        if self.native_presentations:
            raise RuntimeError('Legacy display is disabled in native presentation mode')
        if not self.state["display_queue"] or not self._safe_now():
            return False
        index = int(self.state["display_queue"][0])
        item = self.ap.received_items.get(index)
        if item is None:
            return False
        # A local item found at one of our locations was already presented
        # using LocationInfo. Apply it, but do not open a duplicate window.
        if (item.player == self.ap.slot
                and item.location in {int(value) for value in self.state["location_shown"]}):
            displayed = True
        else:
            name = self.ap.item_name(item)
            sender, sender_game = self.ap.sender(item)
            delivery = self.game.item_map[name]["delivery"]
            extra = delivery.get("text") if delivery["kind"] == "manual_prompt" else None
            displayed = await asyncio.to_thread(
                self.game.show_received, name, sender, sender_game, extra)
        if displayed:
            self.state["display_queue"].remove(index)
            if index not in self.state["shown"]:
                self.state["shown"].append(index)
                self.state["shown"].sort()
            self.state_store.save()
            self.log(f"item shown #{index}: {self.ap.item_name(item)}")
            return True
        return False

    def _queue_location_display(self, name: str):
        location_id = self.ap.location_id_by_name[name]
        # Victory locations have no randomized item and cannot be scouted.
        if location_id not in self.ap.scouted_locations:
            return
        shown = {int(value) for value in self.state["location_shown"]}
        queued = {int(value) for value in self.state["location_display_queue"]}
        if location_id not in shown and location_id not in queued:
            self.state["location_display_queue"].append(location_id)

    def _acknowledge_checks(self):
        pending = self.state.get("pending_checks", [])
        kept = [name for name in pending
                if self.ap.location_id_by_name.get(name) not in self.ap.checked_locations]
        if kept != pending:
            self.state["pending_checks"] = kept
            self.state_store.save()

    def _resend_unknown_checks(self):
        """The checks this game saw that the room does not have (another room of
        the same seed got them, e.g. a second server on this computer): sent
        again, without their windows. The client's state is the seed's, not the
        room's, and a check it saw is never detected twice."""
        pending = self.state["pending_checks"]
        lost = [name for name in self.state.get("observed_checks", [])
                if name in self.ap.location_id_by_name and name in (self._session_locations or ())
                and self.ap.location_id_by_name[name] not in self.ap.checked_locations
                and name not in pending]
        if lost:
            pending.extend(lost)
            self.state_store.save()
            self.log(f"{len(lost)} checks seen in this game but not in this room: sent again "
                     f"({', '.join(lost[:5])}{', ...' if len(lost) > 5 else ''})")

    def _send_retired_checks(self):
        """The retired locations a seed of an earlier version still has (chests nobody can
        reach): sent as found, without windows, so that their items are not lost."""
        pending, seed = self.state["pending_checks"], getattr(self.ap, "seed_locations", set())
        retired = [name for name in RETIRED_LOCATIONS
                   if self.ap.location_id_by_name.get(name) in seed
                   and self.ap.location_id_by_name[name] not in self.ap.checked_locations
                   and name not in pending]
        if retired:
            pending.extend(retired)
            self.state_store.save()
            self.log(f"{len(retired)} chests this version removed (nobody can reach them) sent as found: "
                     + ", ".join(retired))

    async def _flush_checks(self):
        if not self.ap.connected:
            return
        self._acknowledge_checks()
        if not self.state["pending_checks"]:
            return
        now = time.monotonic()
        if now - self.last_check_send < CHECK_RESEND_SECONDS:
            return
        unresolved = await self.ap.send_checks(list(self.state["pending_checks"]))
        if unresolved:
            raise FatalClientError(
                "locations missing from the data package: " + ", ".join(unresolved))
        self.last_check_send = now

    def _versions_hint(self) -> str:
        """What to do when this version cannot play the room's seed."""
        from .version import VERSION
        made = self.ap.slot_data.get("world_version", "an earlier version")
        return (f"The seed was generated with the Breath of the Wild world {made}; this is {VERSION}: "
                "play it with the BOTW Archipelago release of the seed's version.")

    def _world_schema(self) -> int:
        """Location schema of the connected seed (see botw_client/locations.py)."""
        if self.ap.game == "Breath of the Wild":
            # Absent only in slot data older than the schema field: the oldest.
            schema = int(self.ap.slot_data.get("world_schema", 1))
            if schema not in SCHEMA_LOCATION_COUNTS:
                raise FatalClientError(
                    f"slot_data world_schema={schema}; {sorted(SCHEMA_LOCATION_COUNTS)} "
                    "accepted. " + self._versions_hint())
            return schema
        # Manual declares no schema: its data package tells which rows it has
        # (the newest schema all of whose names it knows).
        known = set(self.ap.location_id_by_name) | {GOAL_LOCATION}
        return max(schema for schema in SCHEMA_LOCATION_COUNTS
                   if schema == 1 or {target.name for target in load_targets(
                       world_schema=schema)} <= known)

    async def _poll_shops(self):
        """Seeing a Beedle's list hints the AP items he sells, looking at a
        stall's AP medallion hints its item (once per location)."""
        seed = getattr(self.ap, "seed_locations", set())
        poll = getattr(self.game, "poll_shop", None)
        if not seed or poll is None:
            return
        seen = await asyncio.to_thread(poll)
        hinted = self.state.setdefault("shop_hints", [])
        new = sorted((set(seen) & seed) - set(hinted) - self.ap.checked_locations)
        if new:
            await self.ap.send_hints(new)
            hinted.extend(new)
            self.state_store.save()
            self.log(f"shop seen: hints for {len(new)} item(s)")

    async def _poll_pouch(self):
        """The safety net of a shop purchase the game did not record
        (botw_client/pouch_watch.py): an AP shop item of this seed left in the
        pouch, its location unchecked and its flag 0, for the hold time with
        Link in the world, sends its location."""
        now = time.monotonic()
        seed = getattr(self.ap, "seed_locations", set())
        read = getattr(self.game, "pouch_shop_items", None)
        playing = getattr(getattr(self.deliveries, "backend", None), "playing", None)
        if now < self._pouch_poll_after or not seed or read is None or playing is None:
            return
        self._pouch_poll_after = now + POUCH_POLL_SECONDS
        # Link in the world first: an item read in the pouch after it was may
        # not be one a purchase's event still holds (StrayShopItems).
        in_world = await asyncio.to_thread(playing)
        found = await asyncio.to_thread(read) if in_world else {}
        if found is None:
            return
        known = self._known_checks() | set(self.state["pending_checks"])
        items = {location: values for location, values in found.items()
                 if location in seed and location not in self.ap.checked_locations
                 and self.ap.location_name(location) not in known}
        due = self._stray_shop_items.observe(
            {location: values["flag"] for location, values in items.items()}, now, in_world)
        for location in due:
            name = self.ap.location_name(location)
            values = items[location]
            self.log(f"shop item left in the pouch: {name}, its flag {values['flag']}, "
                     f"shown flag {values['shown']}: the purchase was not recorded, its check is sent")
            self.state["observed_checks"].append(name)
            self.state["pending_checks"].append(name)
            self._queue_location_display(name)
            self.log(f"check detected: {name}")
        if due:
            self.state_store.save()
            await self._flush_checks()

    async def _poll_locations(self):
        names = await asyncio.to_thread(self.game.poll_locations)
        # A freed Divine Beast's chests left inside, which no one can open now: sent
        # with it, without a window (they were not opened) nor a removal.
        left = self._chests_left_with(names) if names else []
        names = list(names) + left if names else names
        if names and self._session_locations is not None:
            # A check absent from this seed (older world schema) is not sent.
            ignored = [name for name in names if name not in self._session_locations]
            # A save's open chests, found Koroks, finished quests, offerings and defeated bosses in
            # a seed without them: tracked by every client, said by none.
            said = [name for name in ignored if name not in CHEST_NUMBERS and name not in KOROK_NAMES
                    and name not in QUEST_NAMES and name not in OFFERING_NAMES and name not in BOSS_NAMES]
            if said:
                self.log("not in this seed, ignored: " + ", ".join(said))
            if ignored:
                names = [name for name in names if name in self._session_locations]
        left = [name for name in left if name in (names or ())]
        if left:
            self.log("sent with a freed Divine Beast, left inside: " + ", ".join(left))
        if names:
            for name in names:
                if name not in self.state["observed_checks"]:
                    self.state["observed_checks"].append(name)
                if name == GOAL_LOCATION and self.ap.game == "Breath of the Wild":
                    self.state["goal_observed"] = True
                    continue
                vanilla_rune = TERMINAL_ITEMS.get(name)
                owns_rune = vanilla_rune and any(
                    self.ap.item_name(item) == vanilla_rune
                    for item in self.ap.received_items.values())
                if vanilla_rune and not owns_rune and not self.native_mode:
                    await asyncio.to_thread(self.game.suppress_terminal_rune, name)
                    self.log(f"vanilla rune suppressed: {vanilla_rune}")
                if name == "Great Plateau Tower" and not self.native_mode:
                    owns_sensor = any(
                        self.ap.item_name(item) == "Progressive Sheikah Sensor"
                        for item in self.ap.received_items.values())
                    if not owns_sensor:
                        await asyncio.to_thread(self.game.suppress_tower_sensor)
                        self.log("vanilla shrine sensor suppressed")
                chest_item = (name in CHEST_NUMBERS and name not in left
                              and self._chest_holds_ap_item(CHEST_NUMBERS[name]))
                if chest_item and CHEST_NUMBERS[name] not in self._chest_removals:
                    # Its AP item, shown by the chest's own window, out of the pouch.
                    self._chest_removals.append(CHEST_NUMBERS[name])
                if name not in self.state["pending_checks"]:
                    self.state["pending_checks"].append(name)
                    if not chest_item and name not in left:
                        self._queue_location_display(name)
                    self.log(f"check detected: {name}")
                if name == "Master Sword Pedestal":
                    await self._close_pedestal()
            self.safe_after = max(
                self.safe_after,
                time.monotonic() + max(event_settle_seconds(name)
                                       for name in names))
            self.state_store.save()
        await self._flush_checks()
        if self._goal_reached() and self.ap.connected and not self.state.get("goal_sent"):
            await self.ap.send_goal()
            self.state["goal_sent"] = True
            self.state_store.save()
            self._goal_sent_at = time.monotonic()
            self.log("Archipelago goal sent")

    def _known_checks(self) -> set[str]:
        known = set(self.state.get("observed_checks", []))
        known.update(self.ap.location_name(i) for i in self.ap.checked_locations)
        return known

    def _goal_reached(self) -> bool:
        """The seed's goal (botw_world/options.py): Ganon defeated, the four
        Divine Beasts freed, the goal's shrines cleared, or its Triforce Pieces received."""
        slot_data = getattr(self.ap, "slot_data", None) or {}
        if "goal" in slot_data:                     # client schema 5
            goal, known = int(slot_data["goal"]), self._known_checks()
            if goal == 1:
                return sum(bool(n and n.startswith("Divine Beast")) for n in known) >= 4
            if goal == 2:
                return (sum(bool(n and n.endswith(" Shrine")) for n in known)
                        >= int(slot_data.get("goal_shrines", 60)))
            if goal == 3:
                return self._triforce_pieces() >= int(slot_data.get("goal_triforce_pieces", 1))
        ganon = (self.state.get("goal_observed")
                 or GOAL_LOCATION in self.state["pending_checks"])
        return bool(ganon) and all(have >= need for _w, have, need in self._sanctum_requirements())

    def _triforce_pieces(self) -> int:
        """The Triforce Pieces received: their number, what the goal and the sanctum count
        (the inventory's, botw_patch/triforce_piece.py, only shows it)."""
        return sum(self.ap.item_name(item) == TRIFORCE_PIECE
                   for item in (getattr(self.ap, "received_items", None) or {}).values())

    def _sanctum_requirements(self) -> list[tuple[str, int, int]]:
        """What the seed asks before Ganon's sanctum opens, met or not: (what,
        have, need). Seeds of client schema 4 asked it through goal_type."""
        slot_data = getattr(self.ap, "slot_data", None) or {}
        if "goal" in slot_data:
            beasts = int(slot_data.get("sanctum_divine_beasts", 0))
            shrines = int(slot_data.get("sanctum_shrines", 0))
            sword = bool(slot_data.get("sanctum_master_sword"))
            runes = bool(slot_data.get("sanctum_runes"))
        else:
            goal_type = int(slot_data.get("goal_type", 0))
            beasts = int(slot_data.get("divine_beasts_required", 4)) if goal_type == 1 else 0
            shrines = int(slot_data.get("shrines_required", 40)) if goal_type == 2 else 0
            sword = bool(slot_data.get("ganon_master_sword"))
            runes = bool(slot_data.get("ganon_runes"))
        known = self._known_checks()
        received = {self.ap.item_name(item) for item in
                    (getattr(self.ap, "received_items", None) or {}).values()}
        out = []
        if beasts:
            out.append(("Divine Beasts freed",
                        sum(bool(n and n.startswith("Divine Beast")) for n in known), beasts))
        if shrines:
            out.append(("shrines cleared", sum(bool(n and n.endswith(" Shrine")) for n in known), shrines))
        if runes:
            # A regional rune counts as its rune, whichever its region.
            item_map = getattr(getattr(self, "game", None), "item_map", None) or {}
            owned = {delivery_key(item_map, name) for name in received if name}
            out.append(("runes", len(owned & set(RUNE_NAMES)), len(RUNE_NAMES)))
        if sword:
            out.append(("Master Sword", int("Master Sword" in received), 1))
        pieces = int(slot_data.get("sanctum_triforce_pieces", 0))
        if pieces:
            out.append(("Triforce Pieces", self._triforce_pieces(), pieces))
        return out

    async def _close_pedestal(self):
        """Its sword maybe taken without the pull (botw_client/locations.ALTERNATE_FLAGS):
        the pedestal is closed as the pull closes it, by the pack's entry
        (botw_patch/pedestal.py), asked by _pedestal_tick when the game is
        ready. A pack built before it: the flag written live, for this session."""
        backend = getattr(self.deliveries, "backend", None) if self.deliveries else None
        catalog = getattr(backend, "catalog", None)
        found = catalog.pedestal_entry() if catalog is not None and hasattr(catalog, "pedestal_entry") else None
        if found is not None:
            if self._pedestal_flags is None:
                self._pedestal_flags, self._pedestal_requested = found[2], False
            return
        close = getattr(self.game, "close_master_sword_pedestal", None)
        if close is None:
            return
        try:
            if await asyncio.to_thread(close):
                self.log("Master Sword pedestal: its sword taken without the pull, pull marked done")
        except Exception as exc:  # noqa: BLE001 - the check is sent anyway
            self.log(f"Master Sword pedestal not closed: {exc}")

    async def _pedestal_tick(self):
        """The pedestal's entry asked while one of the pull's flags is unset,
        after the deliveries; checked again until the flags are all set."""
        flags = self._pedestal_flags
        if (not flags or self.deliveries is None or self.state is None or self.state["apply_queue"]
                or time.monotonic() < self._pedestal_retry_after):
            return
        try:
            still_open = await asyncio.to_thread(self.game.master_sword_pedestal_open, flags)
        except Exception as exc:  # noqa: BLE001 - asked again later
            self.log(f"Master Sword pedestal not read: {exc}")
            self._pedestal_retry_after = time.monotonic() + 5.0
            return
        if not still_open:
            if self._pedestal_requested:
                self.log("Master Sword pedestal closed: no pull from the next load of its area on")
            self._pedestal_flags = None
            return
        result = await asyncio.to_thread(self.deliveries.backend.request_pedestal_close)
        if result is False:
            self._pedestal_retry_after = time.monotonic() + 2.0
            return
        if not self._pedestal_requested:
            self.log("Master Sword pedestal: its sword taken without the pull, closing it as the pull does")
        self._pedestal_requested = True
        # Read again once the entry has run; asked again if it did not.
        self._pedestal_retry_after = time.monotonic() + 10.0

    def _chests_hold_ap_items(self) -> bool:
        """chest_sanity's ap_items: the pack put each chest's AP item in it (its
        catalog has the entries that take them out of the pouch), which the
        chest's own window shows. With check_only, a chest keeps its contents
        and the client's window says what it sent."""
        backend = getattr(self.deliveries, "backend", None) if self.deliveries else None
        catalog = getattr(backend, "catalog", None)
        return (catalog is not None and hasattr(catalog, "chest_removal")
                and catalog.chest_removal() is not None)

    def _chests_left_with(self, names: list[str]) -> list[str]:
        """The chests sent with locations among `names` (a Divine Beast freed) that
        were never seen open: neither among `names` nor checked before."""
        seen = set(names) | set(self.state["observed_checks"]) | set(self.state["pending_checks"])
        return [chest for name in names for chest in CHESTS_SENT_WITH.get(name, ()) if chest not in seen]

    def _chest_holds_ap_item(self, number: int) -> bool:
        """Whether the chest numbered `number` holds its AP item: with ap_items, the
        surface's do and a shrine's keeps its treasure (the pack's catalog says)."""
        catalog = getattr(getattr(self.deliveries, "backend", None), "catalog", None) if self.deliveries else None
        return self._chests_hold_ap_items() and catalog.chest_holds_item(number)

    async def _chest_tick(self):
        """chest_sanity's ap_items (botw_patch/chests.py): a chest's AP item out
        of the pouch by its quiet entry, once its flag is seen; and, as a safety
        net, any one the pouch still holds after CHEST_HOLD_SECONDS with Link in
        the world (at connection, a request the game missed, a chest that is no
        location). One request a tick."""
        if not self._chests_hold_ap_items():
            return
        backend = self.deliveries.backend
        now = time.monotonic()
        read = getattr(self.game, "pouch_chest_items", None)
        playing = getattr(backend, "playing", None)
        if read is not None and playing is not None and now >= self._chest_poll_after:
            self._chest_poll_after = now + POUCH_POLL_SECONDS
            held = await asyncio.to_thread(read) if await asyncio.to_thread(playing) else None
            if held is not None:
                self._chest_pouch = {number: self._chest_pouch.get(number, now) for number in held}
                for number, since in self._chest_pouch.items():
                    if now - since >= CHEST_HOLD_SECONDS and number not in self._chest_removals:
                        self._chest_removals.append(number)
        if not self._chest_removals:
            return
        number = self._chest_removals[0]
        result = await asyncio.to_thread(backend.request_chest_removal, number)
        if result is False:
            return                          # asked again at the next tick
        self._chest_removals.pop(0)
        if number in self._chest_pouch:
            self._chest_pouch[number] = now     # held again only if this request did nothing
        self.log(f"chest item {number:04d} taken out of the pouch"
                 + ("" if result else " (request outcome unknown)"))

    async def _travel_tick(self):
        """map_travel_points: the travel point of the shrine each map held
        opens, once the Paraglider is held (botw_client/travel_points.py). Read
        from the game's flags, so a reload to an earlier save is repaired; one
        shrine at a time, its name shown by the game before the next."""
        travel = (getattr(self.ap, "slot_data", None) or {}).get("travel_shrines")
        opener = getattr(getattr(self.deliveries, "backend", None), "open_travel_point", None)
        if not travel or opener is None or time.monotonic() < self._travel_retry_after:
            return
        self._travel_retry_after = time.monotonic() + 1.0
        try:
            if self._travel_shrines is None:
                self._travel_shrines = [(self.game.item_map[name]["delivery"]["flag"], shrine, terminal)
                                        for name, (shrine, terminal) in sorted(travel.items())]
            outcome = await asyncio.to_thread(opener, self._travel_shrines)
        except Exception as exc:  # noqa: BLE001 - a travel point must not stop the session
            outcome = ("travel point", f"{type(exc).__name__}: {exc}")
        if outcome is None or outcome[1] in TRAVEL_WAITS + ("already",):
            return
        shrine, status = outcome
        if status == "opened":
            self.log(f"travel point opened: {shrine}")
            self._travel_failure = None
            self._travel_retry_after = time.monotonic() + TRAVEL_SPACING_SECONDS
        else:
            # Asked again later (each attempt takes a little of the game's
            # heap), the other shrines first: a failing one holds none back.
            self._travel_retry_after = time.monotonic() + TRAVEL_SPACING_SECONDS
            if self._travel_shrines:
                self._travel_shrines.sort(key=lambda entry: entry[1] == shrine)
            if outcome != self._travel_failure:
                self._travel_failure = outcome
                self.log(f"travel point of {shrine} not opened yet ({status})")

    async def _stamp_tick(self):
        """regional_runes: a map icon for each regional rune of the seed, by its region's
        tower, dark until the rune is received for that region, then green
        (botw_client/rune_stamps.py). Read from the map, so a reload to an earlier save is
        repaired; a few at a time, in the MainField; off for a pack without them."""
        slot = getattr(self.ap, "slot_data", None)
        placer = getattr(getattr(self.deliveries, "backend", None), "place_rune_stamps", None)
        if (self._stamps_unavailable or placer is None or not isinstance(slot, dict)
                or not slot.get("regional_runes") or not getattr(self.ap, "items_synchronized", False)
                or not self._rune_field or time.monotonic() < self._stamp_retry_after):
            return
        from .rune_stamps import wanted
        received = [self.ap.item_name(item) for item in self.ap.received_items.values()]
        try:
            outcome = await asyncio.to_thread(placer, wanted(received, self.game.item_map))
        except Exception as exc:  # noqa: BLE001 - the icons must not stop the session
            outcome = f"{type(exc).__name__}: {exc}"
        busy = outcome.startswith(("styled", "placed"))
        self._stamp_retry_after = time.monotonic() + (STAMP_BUSY_SECONDS if busy else STAMP_SECONDS)
        if outcome == "pack":
            self._stamps_unavailable = True
            self.log("this pack has no rune icons for the map: rebuild it with tools/play_seed.py")
        elif busy:
            self.log(f"rune icons on the map: {outcome}")
            self._stamp_failure = None
        elif outcome != "none" and outcome not in TRAVEL_WAITS and outcome != self._stamp_failure:
            self._stamp_failure = outcome
            self.log(f"rune icons on the map not placed yet ({outcome})")

    async def _ganon_gate_tick(self):
        """The sanctum's gate (botw_patch/ganon_gate.py): opened once the seed's
        requirements are met; a refusal is explained in the AP journal."""
        if (self._gate_unavailable or time.monotonic() < self._gate_retry_after
                or not getattr(self.ap, "slot_data", None)):
            return
        self._gate_retry_after = time.monotonic() + 1.0
        gate = getattr(self.game, "ganon_gate", None)
        try:
            state = await asyncio.to_thread(gate) if gate is not None else None
        except Exception as exc:  # noqa: BLE001 - the gate must not stop the session
            self.log(f"sanctum gate unreadable: {exc}")
            return
        if state is None:
            self._gate_unavailable = True
            self.log("this pack has no sanctum gate: rebuild it with tools/play_seed.py")
            return
        is_open, refused = state
        missing = [need for need in self._sanctum_requirements() if need[1] < need[2]]
        if not missing and not is_open:
            await asyncio.to_thread(self.game.open_ganon_gate)
            self.log("sanctum unsealed: the seed's requirements are met")
        if refused:
            from .ap_journal import ganon_sealed_line
            self._journal_note(ganon_sealed_line(missing))
            await asyncio.to_thread(self.game.clear_ganon_refusal)
            self.log("sanctum refused: " + (", ".join(f"{h}/{n} {w}" for w, h, n in missing)
                                           or "now open"))

    async def _tower_repair_tick(self):
        """A tower activated up to 0.2.5 with the game's own map units
        (locations.TOWER_TERMINALS) has its terminal's flag but not APTower_NN:
        its check comes from the terminal, and APTower_NN is set live for its
        icon and its travel point, again after a reload (the save does not keep
        it). Not for a tower seen unactivated on this connection: activated
        now, its terminal's flag comes before its event sets APTower_NN."""
        if time.monotonic() < self._tower_retry_after:
            return
        self._tower_retry_after = time.monotonic() + 1.0
        states = None
        try:
            states = await asyncio.to_thread(self.game.tower_states)
            for map_flag, (terminal, tower) in states.items():
                if not terminal:
                    self._towers_unactivated.add(map_flag)
                elif not tower and map_flag not in self._towers_unactivated:
                    await asyncio.to_thread(self.game.mark_tower_activated, map_flag)
                    if map_flag not in self._towers_repaired:
                        self._towers_repaired.add(map_flag)
                        self.log(f"{tower_activation_flag(map_flag)} set: tower activated before 0.2.6, "
                                 "its icon and travel point given back")
            self._tower_error = None
        except Exception as exc:  # noqa: BLE001 - a tower must not stop the session
            if str(exc) != self._tower_error:
                self._tower_error = str(exc)
                self.log(f"towers unreadable: {exc}")
        if states == {}:
            self._tower_retry_after = float("inf")      # no APTower_NN: maps are not items

    @staticmethod
    def _message_pages(text: str) -> list[str]:
        """Return one safe center-channel message; never paginate a packet."""
        clean = " ".join(literal_text(text).split())
        if not clean:
            return []
        if len(clean.encode('utf-16-be')) > MESSAGE_MAX_CHARS * 2:
            clean = clip_units(clean, MESSAGE_MAX_CHARS - 3).rstrip() + "..."
        return [clean]

    def _collect_messages(self):
        changed = False
        while True:
            try:
                message = self.ap.messages.get_nowait()
            except asyncio.QueueEmpty:
                break
            text = queued_text(message.text)
            if text and self._own_release_send(message):
                # Our own release: hundreds of lines, said in one (_flush_release_sends).
                self._release_sends = getattr(self, "_release_sends", 0) + 1
                self._release_sends_at = time.monotonic()
                continue
            if text:
                self.state["message_queue"].append({
                    "text": text, "kind": literal_text(message.kind),
                    "nodes": literal_metadata(message.nodes), "received_at": time.time(),
                    "receiving": getattr(message, "receiving", None),
                    "sender": getattr(message, "sender", None),
                    "slot": getattr(message, "slot", None)})
            self.state["message_queue"] = self.state["message_queue"][-100:]
            changed = True
        if changed:
            self.state_store.save()
        self._flush_release_sends()

    def _own_release_send(self, message) -> bool:
        """An item of our world sent to another player by our own release (or with it)."""
        if (message.kind != "ItemSend" or getattr(message, "sender", None) != self.ap.slot
                or getattr(message, "receiving", None) in (None, self.ap.slot)):
            return False
        now = time.monotonic()
        return any(world == self.ap.slot and abs(now - at) <= BULK_WINDOW_SECONDS
                   for at, world in getattr(self.ap, "bulk_notices", ()))

    def _flush_release_sends(self):
        """The items our own release sent to the other players, in one journal line once
        they stopped coming."""
        count = getattr(self, "_release_sends", 0)
        if count and time.monotonic() - self._release_sends_at > RELEASE_SENDS_QUIET_SECONDS:
            self._release_sends = 0
            self._journal_note(f"{{1}}{count} items{{/}} of your world sent to the other players")
            self.log(f"own release: {count} items sent to the other players, said in one line")

    async def _show_one_message(self):
        # The historical center channel has no owned lifecycle. Keep this guard
        # here as well as in the caller so a future scheduler cannot enable it.
        if (self.native_mode or not self.state["message_queue"] or not self._safe_now()
                or time.monotonic() < self._next_message_after):
            return
        entry = self.state["message_queue"][0]
        text = entry.get("text", "") if isinstance(entry, dict) else str(entry)
        pages = self._message_pages(text)
        if not pages or await asyncio.to_thread(self.game.show_ap_message, pages[0]):
            self.state["message_queue"].pop(0)
            self._next_message_after = time.monotonic() + MESSAGE_SETTLE_SECONDS
            self.state_store.save()

    async def _deathlink_tick(self):
        """DeathLink, both ways (native delivery only).

        Out: Link's death (game.is_dead, measured) is sent once, on its edge,
        or when AP comes back if it happened offline, with what killed him
        (botw_client/death_cause.py). A death the received DeathLink caused is
        not sent back.
        In: the latest received death waits for a safe moment, is announced
        in the journal, then kills Link through the pack's entry
        (botw_patch/death_link.py). The game's protections apply: Mipha's
        Grace or a fairy may save him, which spends the DeathLink."""
        state = self.state
        changed = False
        while True:
            try:
                event = self.ap.deathlinks.get_nowait()
            except asyncio.QueueEmpty:
                break
            if event.timestamp <= float(state.get("last_death_link") or 0.0):
                continue
            state["last_death_link"] = event.timestamp
            self.log(f"DeathLink received from {event.source}: {event.cause or '(no cause)'}")
            if self.ap.death_link_enabled:
                # Deaths received while one waits are one death.
                state["pending_deathlinks"] = [{
                    "time": event.timestamp, "source": event.source,
                    "cause": event.cause, "received_at": time.time()}]
            changed = True
        if changed:
            self.state_store.save()

        try:
            dead = await asyncio.to_thread(self.game.is_dead)
        except Exception:  # noqa: BLE001 - health unreadable (loading): next tick
            return
        if not dead:
            self._alive_seen = True
        if (self.ap.death_link_enabled and self._alive_seen and dead
                and self._last_dead is False):
            if await self._killed_by_death_link():
                self.log("Link died of the received DeathLink: not sent back")
            else:
                if state["pending_deathlinks"]:
                    self.log("DeathLink waiting dropped: Link died of his own")
                    state["pending_deathlinks"] = []
                    self.state_store.save()
                cause = await self._death_cause()
                if self.ap.connected:
                    await self.ap.send_death(cause)
                else:
                    state["pending_outgoing_death"] = cause
                    self.state_store.save()
        self._last_dead = dead
        await self._death_request_follow(dead)

        pending_out = state["pending_outgoing_death"]
        if self.ap.connected and self.ap.death_link_enabled and pending_out:
            await self.ap.send_death(pending_out if isinstance(pending_out, str)
                                     else f"{self.ap.slot_name} died in Hyrule")
            state["pending_outgoing_death"] = False
            self.state_store.save()

        pending = state["pending_deathlinks"]
        if (not pending or dead or self._swarming()
                or time.monotonic() < self._deathlink_retry_after
                or (self._death_requested_at is not None and not self._death_struck)):
            return
        event = pending[0]
        received = event.get("received_at")
        if (not self.ap.death_link_enabled or type(received) not in (int, float)
                or time.time() - received > DEATHLINK_EXPIRY_SECONDS):
            if self.ap.death_link_enabled:
                self.log(f"DeathLink from {event.get('source')} dropped: Link was not free "
                         f"within {DEATHLINK_EXPIRY_SECONDS:.0f} s")
            pending.clear()
            self.state_store.save()
            return
        if not await asyncio.to_thread(self.game.safe_for_delivery):
            self._deathlink_waiting(f"game not ready ({getattr(self.game, 'delivery_block_reason', '?')})")
            return
        backend = getattr(self.deliveries, "backend", None)
        request = getattr(backend, "request_death", None)
        result = await asyncio.to_thread(request) if request is not None else None
        if result is False:
            self._deathlink_waiting(getattr(backend, "death_wait_reason", None) or "not taken")
            self._deathlink_retry_after = time.monotonic() + 1.0
            return
        self._deathlink_wait = None
        if result is None:
            pending.clear()
            self.state_store.save()
            self.log("DeathLink not applied: this pack has no DeathLink entry; "
                     "rebuild it with tools/play_seed.py")
            return
        self._death_requested_at = time.monotonic()
        self._death_flag_seen = False
        self._death_request = dict(event)
        self._death_struck = self._death_disarmed = False
        self._death_request_tick = await self._frame_tick()
        if await self._death_link_state() is None:
            await self._death_struck_now(None)    # a pack without the arming
        else:
            await self._death_request_follow(False)

    def _deathlink_waiting(self, reason: str):
        """Why the received death is not asked yet, logged when it changes."""
        if reason != self._deathlink_wait:
            self._deathlink_wait = reason
            self.log(f"DeathLink waiting: {reason}")

    async def _frame_tick(self) -> int | None:
        """The cave's frame counter, or None."""
        tick = getattr(self.game, "frame_tick", None)
        try:
            return await asyncio.to_thread(tick) if tick is not None else None
        except Exception:  # noqa: BLE001 - unreadable: the time decides
            return None

    async def _death_link_state(self):
        """(armed, flag, skipped) of the entry, or None: a pack without the
        arming, or unreadable."""
        ask = getattr(getattr(self.deliveries, "backend", None), "death_link_state", None)
        try:
            return await asyncio.to_thread(ask) if ask is not None else None
        except Exception:  # noqa: BLE001 - unreadable: as a pack without it
            return None

    async def _death_struck_now(self, frames: int | None):
        """The entry struck: the received death is spent, then told."""
        event = self._death_request or {}
        self._death_struck = True
        self.state["pending_deathlinks"] = []
        self.state_store.save()
        self.log(f"DeathLink applied: {event.get('source')}"
                 + (f" ({frames} frames after the request)" if frames is not None else ""))
        from .ap_journal import death_link_line
        self._journal_note(death_link_line(event.get("source", ""), event.get("cause", "")))

    async def _death_request_follow(self, dead: bool):
        """Follow the request: struck (the arming taken, or the flag set), held
        by the game (disarmed, then asked again once its skip is marked), and,
        struck, survived (the flag seen set, then off with Link alive: Mipha's
        Grace, a fairy)."""
        if self._death_requested_at is None:
            return
        if not self._death_struck:
            state = await self._death_link_state()
            if state is None:
                return
            armed, flag, skipped = state
            tick = await self._frame_tick()
            frames = (None if tick is None or self._death_request_tick is None
                      else (tick - self._death_request_tick) & 0xFFFFFFFF)
            if flag or (armed is False and not self._death_disarmed):
                self._death_flag_seen = bool(flag)
                await self._death_struck_now(frames)
            elif self._death_disarmed:
                if skipped:
                    clear = getattr(self.deliveries.backend, "clear_death_skip", None)
                    if clear is not None:
                        await asyncio.to_thread(clear)
                    self._death_requested_at = self._death_request = None
                    self.log("DeathLink held by the game skipped its strike: asked again "
                             "once Link is free")
                return
            elif (frames >= DEATHLINK_HOLD_FRAMES if frames is not None else
                  time.monotonic() - self._death_requested_at >= DEATHLINK_HOLD_SECONDS):
                await asyncio.to_thread(self.deliveries.backend.disarm_death)
                self._death_disarmed = True
                self.log(f"DeathLink held by the game ({frames} frames, an event running): "
                         "disarmed")
                return
            else:
                return
        if dead:
            return
        flag = await self._death_link_flag()
        if flag:
            self._death_flag_seen = True
        elif flag is False and self._death_flag_seen:
            self._death_requested_at = None
            self.log("Link survived the DeathLink: a later death is sent")

    async def _death_link_flag(self) -> bool | None:
        """The entry's flag (set from the request to a survival), or None: no
        flag in this pack, or unreadable."""
        ask = getattr(getattr(self.deliveries, "backend", None), "killed_by_death_link", None)
        try:
            return await asyncio.to_thread(ask) if ask is not None else None
        except Exception:  # noqa: BLE001 - unreadable: the time decides
            return None

    def _pickup_actor(self, name: str) -> str | None:
        """The actor of the game's pickup notification for this item, if the
        item map opts in ("pickup": rupees have their counter)."""
        entry = getattr(self.game, "item_map", {}).get(name) or {}
        return entry.get("display_actor") if entry.get("pickup") else None

    async def _pickup_tick(self):
        """One pickup notification per tick, once Link is back in the world.
        Never fatal: a notification refused or lost is only not seen."""
        if not self._pickups:
            return
        show = getattr(getattr(self.deliveries, "backend", None), "show_pickup", None)
        if show is None:
            self._pickups.clear()
            return
        actor, attempts = self._pickups[0]
        shown = await asyncio.to_thread(show, actor)
        if shown is False and attempts > 1:
            self._pickups[0] = (actor, attempts - 1)
            return
        self._pickups.pop(0)
        if shown is not True:
            self.log(f"pickup notification not shown: {actor}")

    async def _native_trap_tick(self):
        """Plays the committed native traps, one at a time. Not kept across a
        restart of the client: a trap committed but not played is spent. The
        swarm and the Paranoia's Guardian play on a thread of their own, and
        are named in the journal as they strike (their first attacker, the
        Guardian taking aim), not once over; the ambush and the downpour at once."""
        task = self._native_trap_task
        if task is not None:
            if not task.done():
                if self._native_trap_strike.is_set() and self._native_trap_task_notes:
                    self._native_trap_struck(self._native_trap_task_notes)
                    self._native_trap_task_notes = []
                return
            self._native_trap_task = None
            try:
                self.log(f"{task.get_name()} played: {task.result()}")
            except Exception as exc:  # noqa: BLE001 - a trap never stops the client
                self.log(f"{task.get_name()} failed: {exc!r}")
            self._native_trap_struck(self._native_trap_task_notes)
            self._native_trap_task_notes = []
            return
        if not self._native_traps:
            return
        backend = getattr(self.deliveries, "backend", None)
        effect = self._native_traps[0]
        if effect == "cucco_swarm":
            play = getattr(backend, "cucco_swarm", None)
            self._native_traps.pop(0)
            notes = self._native_trap_notes.pop(0) if self._native_trap_notes else []
            if play is None:
                self._native_trap_struck(notes)
                return
            self._native_trap_task_notes = notes
            # No safety check of its own: the trap is queued at its commit,
            # which happened at a safe moment; the swarm waits out the menus.
            self._swarm_stop.clear()
            self._native_trap_strike.clear()
            self._native_trap_task = asyncio.create_task(
                asyncio.to_thread(play, self._swarm_should_stop, self._native_trap_strike.set),
                name="Cucco Swarm")
        elif effect == "paranoia":
            play = getattr(backend, "paranoia", None)
            self._native_traps.pop(0)
            notes = self._native_trap_notes.pop(0) if self._native_trap_notes else []
            if play is None:
                self._native_trap_struck(notes)
                return
            self._native_trap_task_notes = notes
            # Its Guardian deleted at once if Link dies or the client stops.
            self._swarm_stop.clear()
            self._native_trap_strike.clear()
            self._native_trap_task = asyncio.create_task(
                asyncio.to_thread(play, self._swarm_should_stop, self._native_trap_strike.set),
                name="Paranoia")
        elif effect == "yiga_ambush" or effect in ELEMENTS:
            # Played in one turn of the invoker, once Link is free.
            if effect == "yiga_ambush":
                name, play = "Yiga Ambush", getattr(backend, "yiga_ambush", None)
            else:
                name, strike = ELEMENTS[effect], getattr(backend, "elemental_strike", None)
                play = (lambda: strike(effect)) if strike is not None else None
            result = await asyncio.to_thread(play) if play is not None else None
            if isinstance(result, str):
                # Link out of the world, an entry running, the invoker busy:
                # asked again, for a while.
                if self._native_trap_since is None:
                    self._native_trap_since = time.monotonic()
                if time.monotonic() - self._native_trap_since < NATIVE_TRAP_PATIENCE_SECONDS:
                    return
                self.log(f"{name} given up: {result}")
            elif result is not None:
                self.log(f"{name} played: {result}")
            self._native_traps.pop(0)
            self._native_trap_since = None
            self._native_trap_struck(self._native_trap_notes.pop(0) if self._native_trap_notes else [])
        elif effect == "downpour":
            self._native_traps.pop(0)
            self._native_trap_struck(self._native_trap_notes.pop(0) if self._native_trap_notes else [])
            play = getattr(backend, "downpour", None)
            if play is None:
                return
            from .downpour import FRAMES_PER_SECOND, choose, name
            from .game_pace import delta_or_one
            kind, frames = choose()
            # Frames of the world at the game's pace: FPS++ at 60 runs two of
            # x0.50 for one of 1/30 s.
            delta = await asyncio.to_thread(delta_or_one, self.game)
            held = round(frames / delta)
            if await asyncio.to_thread(play, kind, held):
                self._downpour_active = True
                self._downpour_started = time.monotonic()
                self.log(f"Downpour played: {name(kind)} for {frames // FRAMES_PER_SECOND} s of game time "
                         f"({held} frames at x{delta:.2f})")
            else:
                self.log("Downpour not played: this pack has no weather hold; "
                         "rebuild it with tools/play_seed.py")
        else:
            self._native_traps.pop(0)
            self._native_trap_struck(self._native_trap_notes.pop(0) if self._native_trap_notes else [])
            self.log(f"native trap without an effect in this client: {effect}")

    def _native_trap_struck(self, notes: list[str]) -> None:
        """A trap the client played has struck (or could not): its journal lines."""
        for line in notes:
            self._journal_note(line)

    async def _downpour_tick(self):
        """A death or a reload ends the downpour: Link dead, or its mark down (a
        loaded save resets it; a fast travel does not)."""
        if not self._downpour_active:
            return
        backend = getattr(self.deliveries, "backend", None)
        state = getattr(backend, "downpour_state", None)
        if state is None:
            self._downpour_active = False
            return
        try:
            frames, mark = await asyncio.to_thread(state)
        except Exception:  # noqa: BLE001 - unreadable (a loading): next tick
            return
        if frames == 0:
            self._downpour_active = False       # over by itself
            if self._downpour_started is not None:
                self.log(f"Downpour over by itself after {time.monotonic() - self._downpour_started:.0f} s")
            return
        try:
            dead = bool(await asyncio.to_thread(self.game.is_dead))
        except Exception:  # noqa: BLE001 - health unreadable: the mark decides
            dead = False
        if not dead and mark is not False:
            return
        await asyncio.to_thread(backend.end_downpour)
        self._downpour_active = False
        self.log("Downpour ended: " + ("Link died" if dead else "a save was loaded"))

    def _swarming(self) -> bool:
        """A swarm (or the Paranoia's Guardian) is playing: it has the invoker,
        the loop's events wait."""
        task = self._native_trap_task
        return task is not None and not task.done()

    def _swarm_should_stop(self) -> bool:
        """Asked by the swarm's thread before each attacker, and by the
        Paranoia's while its Guardian waits: stopped, it is deleted at once."""
        if self.stop_event.is_set() or self._swarm_stop.is_set():
            return True
        try:
            return bool(self.game.is_dead())
        except Exception:  # noqa: BLE001 - unreadable: the stop of the loop decides
            return False

    async def _end_swarm(self):
        """The loop leaves: the swarm stops at its next attacker, the Paranoia's
        Guardian is deleted, and either is waited for, so that it never uses a
        game connection being closed."""
        task = self._native_trap_task
        if task is None:
            return
        self._swarm_stop.set()
        await asyncio.wait([task])
        await self._native_trap_tick()

    async def _killed_by_death_link(self) -> bool:
        """Did the DeathLink we requested cause this death? Only while one is
        pending, with its flag set (a pack without the flag: within
        DEATHLINK_ECHO_SECONDS of it). A death without a pending request is
        always sent, whatever the flag. Any death spends the request."""
        if self._death_requested_at is None:
            return False
        since = time.monotonic() - self._death_requested_at
        flag = await self._death_link_flag()
        ours = flag is True or (flag is None and since < DEATHLINK_ECHO_SECONDS)
        if ours and not self._death_struck:
            await self._death_struck_now(None)    # died before its strike was followed
        self.log(f"death {since:.0f} s after the DeathLink applied, its flag {flag}: "
                 f"{'its own' if ours else 'not its own'}")
        self._death_requested_at = self._death_request = None
        return ours

    async def _death_cause(self) -> str:
        """The cause sent with Link's death: what killed him, when the game says."""
        default = f"{self.ap.slot_name} died in Hyrule"
        read = getattr(getattr(self.deliveries, "backend", None), "death_cause", None)
        if read is None:
            return default
        try:
            return await asyncio.to_thread(read, self.ap.slot_name) or default
        except Exception:  # noqa: BLE001 - memory unreadable: the plain cause
            return default

    async def _reconnect_after(self, delay: float):
        await self._wait_or_stop(delay)
        if self.stop_event.is_set():
            return
        await self._connect_ap()

    async def _reconnect_tick(self):
        if self._reconnect_task is None:
            if self.ap.connected:
                self._reconnect_delay = 1.0
                return
            if self._offline_since is None:
                # Once per outage, not once per retry.
                self._offline_since = time.monotonic()
                self._journal_note("{0}Archipelago connection lost{/}: "
                                   "the game goes on, checks will be sent "
                                   "on reconnection.")
            self._reconnect_task = asyncio.create_task(
                self._reconnect_after(self._reconnect_delay),
                name="AP reconnect")
            return
        if not self._reconnect_task.done():
            return
        task, self._reconnect_task = self._reconnect_task, None
        try:
            await task
            if self.ap.connected:
                self.log("Archipelago reconnected; offline checks resumed")
                self._journal_note(f"{{1}}Reconnected{{/}} to Archipelago "
                                   f"{offline_duration(self._offline_since)}")
                self._offline_since = None
                self._reconnect_delay = 1.0
        except FatalClientError:
            raise
        except Exception as exc:
            self.log(f"Archipelago offline: {exc}; retrying in "
                     f"{self._reconnect_delay:.0f}s")
            await self.ap.close()
            self._reconnect_delay = min(self._reconnect_delay * 2, 30.0)

    def _pace_tick(self):
        """The game's pace in the log, when first measured and when it changes."""
        if not all(hasattr(self.game, name) for name in ("frame_tick", "game_delta")):
            return
        if self._pace is None:
            from .game_pace import Pace
            self._pace = Pace(lambda: self.game.frame_tick(), lambda: self.game.game_delta())
        try:
            line = self._pace.sample()
        except Exception:  # noqa: BLE001 - unreadable (a loading): the next window
            return
        if line:
            self.log(line)

    def _hud_tick(self):
        """The HUD logo follows the AP connection (at most twice a second)."""
        if self.hud is None or time.monotonic() < self._hud_next:
            return
        self._hud_next = time.monotonic() + 0.5
        online = bool(self.ap.connected)
        before = self.hud.shown
        try:
            done = self.hud.show(online)
        except Exception as exc:  # noqa: BLE001 - a HUD logo never stops the client
            if str(exc) != self._hud_error:
                self._hud_error = str(exc)
                self.log(f"HUD indicator unavailable: {exc}")
            return
        if done and before is None:
            self.log("HUD indicator: " + ("connected" if online else "offline"))

    async def _quest_tick(self):
        """After the deliveries: the pack's Archipelago quest (seed, slot, goal)
        started once per game connection, and completed once the goal is sent
        (each entry raises its flag only when it is down). A pack before the
        quest gives its key item instead, if the pouch lacks it."""
        if (self.deliveries is None or self.state is None or self.state["apply_queue"]
                or time.monotonic() < self._quest_retry_after):
            return
        backend = self.deliveries.backend
        ask = getattr(backend, "request_quest", None)
        if not self._quest_started:
            result = await asyncio.to_thread(ask) if ask is not None else None
            said = "Archipelago quest (seed, slot, goal) checked in the Adventure Log"
            if result is None:
                old = getattr(backend, "request_status_item", None)
                result = await asyncio.to_thread(old) if old is not None else None
                said = "Archipelago key item (seed, slot, goal) checked in the inventory"
            if result is False:
                self._quest_retry_after = time.monotonic() + 2.0
                return
            self._quest_started = True
            if result:
                self.log(said)
            return
        if self._quest_finished or not self.state.get("goal_sent") or ask is None:
            return
        result = await asyncio.to_thread(ask, True)
        if result is False:
            self._quest_retry_after = time.monotonic() + 2.0
            return
        self._quest_finished = True
        if result:
            self.log("Archipelago quest completed in the Adventure Log")

    # --- AP journal (tip frame) ------------------------------------------------

    def _journal_note(self, markup: str, tag: int | None = None):
        """A line of the client's own: connection status, console test, or the
        announcement of received item `tag` (kept whatever the backlog)."""
        if getattr(self, 'tip_factory', None) is not None:
            self._journal_notes.append((markup, tag))
            untagged = [n for n in self._journal_notes if n[1] is None]
            if len(untagged) > 20:
                self._journal_notes.remove(untagged[0])

    def _journal_next_pages(self) -> list[tuple[str, int | None]]:
        from .ap_journal import journal_line
        from .tip_channel import pages
        if self._journal_notes:
            markup, tag = self._journal_notes.pop(0)
            out = pages(markup)
            # The tag goes with the last page: announced once fully shown.
            return [(page, tag if i == len(out) - 1 else None) for i, page in enumerate(out)]
        from .ap_journal import is_received_item
        queue = self.state["message_queue"]
        position = 0
        while position < len(queue):
            entry = queue[position]
            received = entry.get("received_at") if isinstance(entry, dict) else None
            fresh = (type(received) in (int, float) and received >= self._journal_started
                     and time.time() - received <= 300)
            if fresh and is_received_item(entry, self.ap.slot):
                if not self._bulk_line(entry):
                    position += 1           # waits for its item's presentation
                    continue
                queue.pop(position)         # a release's item: the summary names it
                self.state_store.save()
                continue
            queue.pop(position)
            self.state_store.save()
            if not fresh:                   # only this session's, recent messages
                continue
            line = journal_line(entry, self.ap.slot, self.ap.render_node,
                                chat=self.journal_chat, everyone=self.journal_everyone)
            if line:
                return [(page, None) for page in pages(line)]
        return []

    async def _journal_tick(self):
        """One tip at a time; the next only once the game closed the last one."""
        tips = self.tips
        if tips is None:
            return
        status = await asyncio.to_thread(tips.poll)
        if status is None:
            return
        if status == "dropped" and self._journal_current is not None:
            self._journal_pages.insert(0, self._journal_current)
        self._journal_current = None
        if not self._journal_pages:
            self._journal_pages = self._journal_next_pages()
        if not self._journal_pages or time.monotonic() < self._journal_retry_after:
            return
        # Not _safe_now(), which waits for SAFE_STABLE_SECONDS of a still UI:
        # in_world() is the stateless presentation guard.
        if not await asyncio.to_thread(tips.in_world):
            self._journal_retry_after = time.monotonic() + 0.5
            return
        page, tag = self._journal_pages[0]
        result = await asyncio.to_thread(tips.submit, page)
        if result == "accepted":
            self._journal_current = self._journal_pages.pop(0)
            if tag is not None:
                announced = self.state.setdefault("journal_announced", [])
                if tag not in announced:
                    announced.append(tag)
                    self.state_store.save()
                self._journal_times[tag] = time.monotonic()
        elif result == "invalid":
            self.log("AP journal: page refused by the native channel, skipped")
            self._journal_pages.pop(0)
        else:
            self._journal_retry_after = time.monotonic() + 1.0

    def _received_announcement(self, index: int) -> str:
        """Presentation session hook: an item received from another player is
        first announced in the journal ("Alice sent Hookshot to Bob"), then
        shown by its vanilla window if its delivery has one (GetDemo: hearts,
        stamina, rupees), else by the usual AP window."""
        item = self.ap.received_items.get(index)
        if item is None:
            return 'present'
        if self._bulk(index):
            # Named by the summary window once given: its line is dropped.
            self._drop_received_line(item)
            return 'skip'
        if self.tips is None:
            return 'pending'
        if self._is_trap(item):
            # Its line waits for the trap to strike (the commit, or the end of
            # a trap the client plays): taken now, so that nothing else shows it.
            if index not in self._trap_lines:
                line = self._received_line(index, item)
                if line is None:
                    return 'pending'      # the server's line may still come
                self._trap_lines[index] = line
            return 'skip'
        if index not in self.state.setdefault("journal_announced", []):
            if index not in self._journal_queued:
                line = self._received_line(index, item)
                if line is None:
                    return 'pending'      # the server's line may still come
                self._journal_queued.add(index)
                self._journal_queued_at[index] = time.monotonic()
                self._journal_note(line, tag=index)
            queued = self._journal_queued_at.get(index)
            if queued is None or time.monotonic() - queued < JOURNAL_BLOCK_SECONDS:
                return 'pending'
            # The frame stays taken: the item does not wait for its line.
            return 'skip' if self._vanilla_window(index) or self._repeat_filler(index) else 'present'
        if self._repeat_filler(index):
            return 'skip'          # no window to read the line before: at once
        shown = self._journal_times.get(index)
        if shown is not None and time.monotonic() - shown < JOURNAL_LEAD_SECONDS:
            return 'pending'
        return 'skip' if self._vanilla_window(index) or self._repeat_filler(index) else 'present'

    def _received_line(self, index: int, item, *, wait: bool = True) -> str | None:
        """The journal's line for this item (_server_line); a Triforce Piece's
        with its count, "(37 of 100)": its get window, the game's, has none."""
        line = self._server_line(index, item, wait=wait)
        if line is not None and self.ap.item_name(item) == TRIFORCE_PIECE:
            count = triforce_line(self._received_before(index, TRIFORCE_PIECE) + 1,
                                  getattr(self.ap, "slot_data", None) or {})
            line += f" ({count})" if count else ""
        return line

    def _server_line(self, index: int, item, *, wait: bool = True) -> str | None:
        """The server's own line for this item (PrintJSON ItemSend), taken out
        of the queue; after JOURNAL_SERVER_WAIT_SECONDS without one (items
        received offline, console /send), or at once without `wait`, the same
        sentence in the server's format."""
        from .ap_journal import coloured, matches_item
        queue = self.state["message_queue"]
        for position, entry in enumerate(queue):
            if matches_item(entry, self.ap.slot, item):
                queue.pop(position)
                self.state_store.save()
                return coloured(entry, self.ap.render_node)
        first = self._journal_waiting.setdefault(index, time.monotonic())
        if wait and time.monotonic() - first < JOURNAL_SERVER_WAIT_SECONDS:
            return None
        name = self.ap.item_name(item) or f"#{item.item}"
        me = self.ap.players.get(self.ap.slot, self.ap.slot_name)
        if item.player == 0 and item.location == START_INVENTORY:
            return f"{{2}}{me}{{/}} starts with {{1}}{name}{{/}}"
        if item.player == 0:
            return f"{{1}}{name}{{/}} sent to {{2}}{me}{{/}} by the server"
        sender, game = self.ap.sender(item)
        location = self.ap.location_names_by_game.get(game, {}).get(item.location)
        where = f" ({location})" if location else ""
        if item.player == self.ap.slot:
            return f"{{2}}{me}{{/}} found their {{1}}{name}{{/}}{where}"
        return f"{{2}}{sender}{{/}} sent {{1}}{name}{{/}} to {{2}}{me}{{/}}{where}"

    def _repeat_filler(self, index: int) -> bool:
        """A filler item (AP flags 0: rupees, materials) received before: its
        journal line alone, delivered without a window nor a pause (its quiet
        entry). A unique, useful or progression item, or a first one, keeps its
        window."""
        item = self.ap.received_items.get(index)
        if item is None or getattr(item, "flags", None) != 0:
            return False
        name = self.ap.item_name(item)
        entry = getattr(getattr(self, "game", None), "item_map", {}).get(name)
        # Only the world's filler: an item cheated in (!getitem, /send) comes
        # with flags 0 too, and a Gerudo Set or a pouch upgrade received again
        # that way came quietly (seen in play). An elixir keeps the cooking's
        # window every time, and a weapon its get window ("window": "always").
        if entry is not None and (not (entry.get("pickup") or entry.get("generated_filler"))
                                  or entry.get("window") == "always"):
            return False
        return bool(name) and self._received_before(index, name) > 0

    def _vanilla_window(self, index: int) -> bool:
        """Its native delivery has a presentation of its own: the game's get
        window (GetDemo, an arrow bundle's or a cooked dish's too), the rune
        terminal's download screen, or, for a trap, the journal line that says
        what it did."""
        item = self.ap.received_items[index]
        name = self.ap.item_name(item)
        try:
            steps = self.deliveries.backend.catalog.steps(
                name, self._received_before(index, name))
        except (AttributeError, KeyError, ValueError):
            return False
        return any(m.get("kind") in VANILLA_WINDOWS
                   for step in steps for m in step.get("mutations", ()))

    def _close_presentations(self):
        self._presentation_notice = None
        self._presentation_recovery_request = None
        self._presentation_status = None
        if self.presentations is not None:
            self.presentations.close()
            self.presentations = None

    def handle_local_command(self, line):
        """Console only schedules work; the presentation worker owns its journal."""
        parts = line.split()
        if parts and parts[0] == '/ap-tip':
            if self.tip_factory is None:
                self.log('AP journal (tip frame) not available with this pack.')
            else:
                self._journal_note(line[len('/ap-tip'):].strip() or 'Archipelago journal test')
            return True
        if parts and parts[0] == '/ap-border':
            self.log(self._border_report())
            return True
        if parts and parts[0] == '/ap-evt':
            self._event_trace_command(parts[1:])
            return True
        if parts and parts[0] == '/ap-deathlink':
            # Test: a DeathLink received from nobody, sent to nobody.
            if not self.ap.death_link_enabled:
                self.log('DeathLink is off in this seed.')
            else:
                self.ap.deathlinks.put_nowait(DeathLinkEvent(
                    time.time(), 'Console',
                    line[len('/ap-deathlink'):].strip() or 'DeathLink test'))
                self.log('DeathLink test: Link dies at the next safe moment.')
            return True
        if parts and parts[0] == '/ap-disconnect':
            # Test of the connection status: a real close, the usual
            # reconnection, its first attempt `seconds` later.
            try:
                seconds = float(parts[1]) if len(parts) > 1 else 10.0
            except ValueError:
                seconds = -1.0
            if not 1.0 <= seconds <= 300.0:
                self.log('Usage: /ap-disconnect [seconds, 1 to 300]')
            elif not self.ap.connected:
                self.log('Archipelago already disconnected.')
            else:
                self._reconnect_delay = seconds
                asyncio.get_running_loop().create_task(self.ap.close())
                self.log(f'Archipelago disconnection simulated; reconnecting in {seconds:.0f} s.')
            return True
        if not parts or parts[0] != '/ap-replay':
            return False
        if len(parts) != 2:
            self.log('Usage: /ap-replay <identifier shown with the blocked presentation>')
        elif not self.native_presentations or self.presentations is None:
            self.log('Replay unavailable: wait for the game connection and the blocked presentation.')
        elif self._presentation_recovery_request is not None:
            self.log('A replay request is already waiting to be handled.')
        else:
            self._presentation_recovery_request = (self.presentations, parts[1])
            self.log('Replay request received; wait for its confirmation before closing Cemu.')
        return True

    def _event_trace_command(self, args):
        """Console /ap-evt [n | reset]: the last requests the game's event
        manager saw (ours and its own), with their real flags (the runtime
        trace patch_event_request.asm, tools/cemu/event_request_trace.py)."""
        import os
        from tools.cemu import event_request_trace as trace
        cave = getattr(self.game, 'cave', None)
        if cave is None:
            self.log('Trace unavailable: wait for the game connection.')
            return
        try:
            log = Path(os.environ.get('BOTW_CEMU_LOG', '')).read_text(
                encoding='utf-8', errors='replace')
            address = trace.locate(log)
            if args and args[0] == 'reset':
                trace.reset(self.game.process, cave.base, address)
                self.log('request trace cleared')
                return
            count = int(args[0]) if args else 8
            data = trace.read_trace(self.game.process, cave.base, address)
        except Exception as exc:  # noqa: BLE001 - console diagnostic
            self.log(f'request trace unreadable: {exc}')
            return
        entered = [e for e in data['events'] if e['site'] == 'request_enter']
        outcome = {}
        for e in data['events']:
            if e['site'] != 'request_enter':
                outcome[e['sequence']] = e['site']
        self.log(f"{len(entered)} request(s) traced, {data['dropped']} dropped")
        for e in entered[-count:]:
            if not e.get('descriptor_hex'):
                self.log(f"#{e['sequence']} without a descriptor")
                continue
            fields = trace.descriptor_fields(bytes.fromhex(e['descriptor_hex']))
            after = outcome.get(e['sequence'] + 1, '?')
            self.log(f"#{e['sequence']} {fields['flow']}<{fields['entry']}> "
                     f"type={fields['type'] or '(empty)'} flags={fields['flags']:#x} "
                     f"-> {after.replace('request_', '')}")

    def _room_record_read(self) -> bool:
        """The room's record of the items given (protocol.DELIVERED_KEY) was
        read on this connection; nothing is given nor announced before."""
        return getattr(self.ap, "room_delivered_high", 0) is not None

    async def _sync_room_delivery_record(self):
        """The room keeps delivered_high too: a new client state (another PC, a
        deleted data folder, a seed added from a room link) learns there what
        another one gave. Those items come back as after a reload: quietly,
        their windows already seen, named in one summary, a trap without
        effect. This state's own is pushed up whenever it is ahead."""
        if not hasattr(self.ap, "room_delivered_high") or not self.state:
            return
        remote = self.ap.room_delivered_high
        if remote is None:
            self._room_record_told = False      # a new connection: told again once
            return
        local = int(self.state.get("delivered_high", 0))
        if remote > local:
            given = sorted(index for index in self.ap.received_items if local <= index < remote)
            for field in ("shown", "presentation_completed"):
                known = {int(value) for value in self.state[field]}
                self.state[field].extend(index for index in given if index not in known)
                self.state[field].sort()
            self.state["display_queue"] = [value for value in self.state["display_queue"]
                                           if not local <= int(value) < remote]
            # Found in this world: its location was shown with it (a check made
            # again in the new save opens no window, nor waits for one).
            places = {self.ap.received_items[index].location for index in given
                      if self.ap.received_items[index].player == getattr(self.ap, "slot", None)}
            for field in ("location_shown", "location_presentation_completed"):
                values = self.state.setdefault(field, [])
                known = {int(value) for value in values}
                values.extend(sorted(places - known))
                values.sort()
            self.state["location_display_queue"] = [
                value for value in self.state.get("location_display_queue", [])
                if int(value) not in places]
            self.state["delivered_high"] = remote
            self.state_store.save()
            self.log(f"items #{local} to #{remote - 1} given by another client of this slot "
                     "(the room's record): given back quietly")
        elif local > remote:
            try:
                await self.ap.store_delivered_high(local)
            except OSError:
                return                          # disconnected: pushed again once connected
            if not getattr(self, "_room_record_told", False):
                self._room_record_told = True
                self.log(f"room's record of the items given raised to #{local}")

    def _flush_replay_summary(self):
        """Once the items a reloaded save lost are given back, one AP window
        names them (in the presentation session's FIFO)."""
        if not self.state:
            return
        queue = self.state["apply_queue"]
        high = int(self.state.get("delivered_high", 0))
        if queue and int(queue[0]) < high:
            # A reload is being given back: an "Items restored" window still
            # waiting is a former reload's, which this one's supersedes (seen in
            # play: shown first, then the items it named came back again).
            self._withdraw_summaries("Items restored")
        for batch_name, title, done, log in (
                ("replay_batch", "Items restored", not (queue and int(queue[0]) < high),
                 "items restored after a load"),
                # Once none is left: a trap of the release strikes in between.
                ("bulk_batch", "Items received", not any(self._bulk(int(i)) for i in queue),
                 "items received at once (release, collect)")):
            batch = self.state.get(batch_name) or []
            skipped = int(self.state.get("skipped_count", 0)) if batch_name == "bulk_batch" else 0
            if not (batch or skipped) or not done:
                continue
            lines = replay_summary_lines(batch, lines=3 if skipped else 4) if batch else []
            if skipped:
                lines.append(f"{skipped} {'more ' if batch else ''}not given: goal reached")
            number = int(self.state.get("summary_count", 0)) + 1
            self.state["summary_count"] = number
            self.state.setdefault("summary_queue", []).append({
                "key": f"summary/{number}", "title": title, "lines": lines})
            self.state[batch_name] = []
            if skipped:
                self.state["skipped_count"] = 0
            self.state_store.save()
            self.log(f"{log}: {len(batch)}" + (f", {skipped} not given after our goal" if skipped else ""))
            if batch_name == "bulk_batch":
                self._bulk_told = False

    def _withdraw_summaries(self, title: str):
        """Drop the AP summaries of this title not yet shown; one the game was
        already asked for stays."""
        session = getattr(self, "presentations", None)
        pending = self.state.get("summary_queue") or []
        kept = [summary for summary in pending if summary["title"] != title
                or (session is not None and not session.withdraw(summary["key"]))]
        if len(kept) != len(pending):
            self.state["summary_queue"] = kept
            self.state_store.save()
            self.log(f"{len(pending) - len(kept)} former '{title}' window(s) superseded by this reload")

    def _mark_bulk(self):
        """The items a release or a collect sends at once: told by the server's
        notice, they come within BULK_WINDOW_SECONDS of it (a release: those
        of the released world). Given quietly, as items given back after a
        reload, and named by one AP window; a trap still strikes and a rune
        keeps its download screen. Items sent again by
        a connection have no arrival time: never taken for a release."""
        notices = getattr(self.ap, "bulk_notices", None)
        arrived = getattr(self.ap, "received_at", None)
        if not notices or not arrived or self.state is None:
            return
        bulk = set(self.state.get("bulk", []))
        # Those of our own collect or release after our goal: not given unless progression (_skippable).
        own_bulk = set(self.state.get("bulk_own", []))
        added = False
        goal_at = getattr(self, "_goal_sent_at", None)
        for at, world in notices:
            # Our own collect or release follows our goal: the item that reached it came before.
            own = world is None or world == self.ap.slot
            after_goal = own and bool(self.state.get("goal_sent"))
            for index, when in arrived.items():
                item = self.ap.received_items.get(index)
                if ((index in bulk and (index in own_bulk or not after_goal))
                        or item is None or abs(when - at) > BULK_WINDOW_SECONDS
                        or (world is not None and item.player != world)
                        or (own and goal_at is not None and when <= goal_at)):
                    continue
                bulk.add(index)
                if after_goal:
                    own_bulk.add(index)
                added = True
        now = time.monotonic()
        notices[:] = [n for n in notices if now - n[0] <= 2 * BULK_WINDOW_SECONDS]
        if added:
            self.state["bulk"] = sorted(bulk)
            self.state["bulk_own"] = sorted(own_bulk)
            self.state_store.save()
            self.log(f"items of a release or a collect, given quietly: {len(bulk)}")

    def _is_trap(self, item) -> bool:
        item_map = getattr(getattr(self, "game", None), "item_map", None) or {}
        delivery = item_map.get(self.ap.item_name(item), {}).get("delivery", {})
        return delivery.get("kind") in ("trap", "native_trap")

    def _trap_announcement(self, index: int) -> str | None:
        """The trap's received line, kept by _received_announcement; failing
        that (a client restarted in between), the server's line or its sentence."""
        line = self._trap_lines.pop(index, None)
        if line is not None:
            return line
        item = self.ap.received_items.get(index)
        try:
            return self._received_line(index, item, wait=False) if item is not None else None
        except Exception:  # noqa: BLE001 - the effect's line is enough
            return None

    def _keeps_presentation(self, item) -> bool:
        """A trap or a rune: never given quietly with a release."""
        name = self.ap.item_name(item)
        delivery = (getattr(self.game, "item_map", None) or {}).get(name, {}).get("delivery", {})
        return delivery.get("kind") in ("trap", "native_trap", "rune")

    def _bulk(self, index: int) -> bool:
        """Sent by a release or a collect, and given quietly (not a trap nor a rune)."""
        if not self.state or index not in self.state.get("bulk", ()):
            return False
        item = self.ap.received_items.get(index)
        return item is not None and not self._keeps_presentation(item)

    def _drop_received_line(self, item) -> None:
        from .ap_journal import matches_item
        queue = self.state["message_queue"]
        for position, entry in enumerate(queue):
            if matches_item(entry, self.ap.slot, item):
                queue.pop(position)
                self.state_store.save()
                return

    def _bulk_line(self, entry) -> bool:
        from .ap_journal import matches_item
        return any(matches_item(entry, self.ap.slot, self.ap.received_items[index])
                   for index in self.state.get("bulk", ()) if self._bulk(index))

    async def _native_presentation_tick(self):
        if self.presentations is None:
            raise FatalClientError('Native presentation session missing')
        self._flush_replay_summary()
        from .presentation_session import snapshot_ap
        ready = (self._ap_session_ready and self.ap.connected
                 and getattr(self.ap, 'items_synchronized', False)
                 and self._room_record_read())
        source = snapshot_ap(self.ap) if ready else None
        session = self.presentations
        recovery = self._presentation_recovery_request
        self._presentation_recovery_request = None
        async def advance():
            def work():
                if recovery is not None and recovery[0] is session:
                    try:
                        session.request_replay(recovery[1])
                    except ValueError as exc:
                        self.log(f'Replay refused: {exc}')
                    else:
                        self.log('Replay recorded: close Cemu, then start the game again. '
                                 'Only the announcement is replayed; this command gives no item.')
                return session.advance(self.state, source, self.game,
                    allow_submit=ready and time.monotonic() >= self.safe_after,
                    sources_ready=ready,
                    announce=(self._received_announcement
                              if getattr(self, 'tip_factory', None) is not None else None))
            return await asyncio.to_thread(work)
        task = asyncio.create_task(advance())
        try:
            status, changed = await asyncio.shield(task)
        except asyncio.CancelledError:
            # Do not close handles or release the journal while submit is
            # still running in a thread. Its outcome remains durably recorded.
            await task
            raise
        except Exception as exc:
            raise FatalClientError(f'presentation queue stopped: {exc}') from exc
        if changed:
            try:
                self.state_store.save()
            except Exception as exc:
                raise FatalClientError(f'presentation projection not saved: {exc}') from exc
        passed = getattr(session, 'passed', None)
        while isinstance(passed, list) and passed:
            request_id, was, detail = passed.pop(0)
            self.log(f'AP summary passed unshown ({request_id}, {was}: {detail}); '
                     'the next AP windows follow')
        head = session.blocked_head() if status in ('uncertain', 'refused') else None
        notice = ((status, head['id'], head.get('attempts'),
                   head.get('replay_after_incarnation')) if head else None)
        if notice is not None and notice != getattr(self, '_presentation_notice', None):
            if head and 'replay_after_incarnation' in head:
                self.log(f'Presentation {status} ({head["id"]}): replay authorized, '
                         'waiting for a new Cemu and the game to be ready.')
            elif head:
                self.log(f'Presentation {status} ({head["id"]}, attempt {head.get("attempts", "?")}): queue blocked. '
                         f'To allow the announcement to be replayed after a restart: /ap-replay {head["id"]}')
        self._presentation_status = status
        self._presentation_notice = notice
        evidence_error = getattr(session.backend, 'evidence_error', None)
        if isinstance(evidence_error, str) and evidence_error != getattr(self, '_evidence_error', None):
            self.log(f'Presentation diagnostic not kept: {evidence_error}')
            self._evidence_error = evidence_error

    async def _active_loop(self):
        # Mailbox 0x0BADF00E guarantees this lease only matches
        # Obj_DungeonClearSeal. Older globally-blocking patches are rejected by
        # open_cave() before this point.
        self.lease_error = None
        if not self.native_mode:
            self.game.cave.sub_disarm()
        lease = asyncio.create_task(self._lease_loop(), name="BOTW shrine lease")
        border = asyncio.create_task(self._border_loop(), name="BOTW region border")
        feed = asyncio.create_task(self._feed_loop(), name="BOTW PopTracker feed")
        runes = asyncio.create_task(self._rune_loop(), name="BOTW regional runes")
        try:
            while not self.stop_event.is_set() and self.game.cave:
                if self.lease_error:
                    raise self.lease_error
                await self._reconnect_tick()
                if not self.game.healthy():
                    raise GameNotReady("pointer resolver became unavailable")
                started = time.monotonic()
                session_bound = (not self.native_delivery
                                 or await self._ensure_native_session())
                if session_bound and (not self.native_mode or (
                        self._ap_session_ready and self.ap.connected
                        and getattr(self.ap, 'items_synchronized', False))):
                    await self._poll_locations()
                    await self._poll_shops()
                    await self._poll_pouch()
                    self._discover_received()
                    await self._sync_room_delivery_record()
                    self._collect_messages()
                    self._mark_bulk()
                    # A reload back to an unbound save unbinds the session.
                    session_bound = not self.native_delivery or self._native_session_bound
                # A swarm playing has the invoker for its 10 s: the events
                # (presentations, deliveries, the quest, a received
                # DeathLink) wait for its end; the journal and the death of
                # Link do not.
                swarming = self._swarming()
                if self.native_presentations and session_bound and not swarming:
                    await self._native_presentation_tick()
                if session_bound:
                    await self._journal_tick()
                self._hud_tick()
                self._pace_tick()
                if self.native_delivery:
                    if session_bound:
                        if not swarming:
                            await self._apply_one_received_native()
                            await self._travel_tick()
                            await self._stamp_tick()
                            await self._pickup_tick()
                            self._log_delivery_wait()
                            await self._quest_tick()
                            await self._pedestal_tick()
                            await self._chest_tick()
                        await self._ganon_gate_tick()
                        await self._tower_repair_tick()
                        await self._native_trap_tick()
                        await self._deathlink_tick()
                    # Even out of the session: a reload back to an unbound save.
                    await self._downpour_tick()
                elif not self.native_presentations:
                    displayed = await self._show_one_location_reward()
                    if not displayed:
                        displayed = await self._show_one_received()
                    if not displayed:
                        await self._apply_one_received()
                        await self._show_one_message()
                    self._log_delivery_wait()
                await self._wait_or_stop(max(
                    0.0, POLL_SECONDS - (time.monotonic() - started)))
        finally:
            await self._end_swarm()
            lease.cancel()
            try:
                await lease
            except asyncio.CancelledError:
                pass
            border.cancel()
            try:
                await border
            except asyncio.CancelledError:
                pass
            feed.cancel()
            try:
                await feed
            except asyncio.CancelledError:
                pass
            runes.cancel()
            try:
                await runes
            except asyncio.CancelledError:
                pass
            if self._reconnect_task:
                self._reconnect_task.cancel()
                try:
                    await self._reconnect_task
                except asyncio.CancelledError:
                    pass
                self._reconnect_task = None
            try:
                self.game.set_blocking(False)
                if self.game.cave and not self.native_mode:
                    self.game.cave.sub_disarm()
            except Exception:
                pass

    async def run(self):
        ap_delay = game_delay = 1.0
        waiting_since = None    # while Cemu starts the game: one line, not one per retry
        try:
            while not self.stop_event.is_set():
                if not self.ap.connected:
                    try:
                        await self._connect_ap()
                        ap_delay = 1.0
                    except FatalClientError:
                        raise
                    except Exception as exc:
                        self.log(f"Archipelago unavailable: {exc}; retrying in {ap_delay:.0f}s")
                        await self.ap.close()
                        await self._wait_or_stop(ap_delay)
                        ap_delay = min(ap_delay * 2, 30.0)
                        continue
                if not self.game.cave:
                    try:
                        await self._connect_game()
                        game_delay = 1.0
                        waiting_since = None
                    except FatalClientError as exc:
                        if self._process_exit_error(exc):
                            break
                        raise
                    except Exception as exc:
                        if self._process_exit_error(exc):
                            break
                        if not game_starting(exc):
                            self.log(f"BOTW unavailable: {exc}; retrying in {game_delay:.0f}s")
                        elif waiting_since is None:
                            waiting_since = time.monotonic()
                            self.log("Waiting for Cemu to start Breath of the Wild...")
                        elif time.monotonic() - waiting_since > GAME_START_PATIENCE_SECONDS:
                            waiting_since = float("inf")    # said once
                            self.log("Still no game after 5 minutes: if Breath of the Wild is already "
                                     "playing, close Cemu and launch it again from BOTW Archipelago.")
                        self._close_presentations()
                        self.game.close()
                        await self._wait_or_stop(game_delay)
                        game_delay = min(game_delay * 2, 15.0)
                        continue
                try:
                    await self._active_loop()
                except FatalClientError as exc:
                    if self._process_exit_error(exc):
                        break
                    raise
                except Exception as exc:
                    if self._process_exit_error(exc):
                        break
                    self.log(f"BOTW loop interrupted: {exc}")
                    self._close_presentations()
                    self.game.close()
                if not self.ap.connected:
                    self.game.set_blocking(False)
                    await self.ap.close()
        finally:
            if self.hud is not None:
                # The client stops: nothing is connected any more (a no-op
                # when Cemu is already gone).
                try:
                    self.hud.show(False)
                except Exception:  # noqa: BLE001
                    pass
            self._close_presentations()
            self.game.close()
            await self.ap.close()
