"""Generate guarded EventFlow entries from the AP delivery map.

The generated entries are deliberately small: one entry performs one resumable
delivery step.  The companion owns session/index validation and invokes an
entry only after observing the exact packed cursor it expects.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import copy
import zlib

import oead
from evfl.actor import Actor, ActorIdentifier
from evfl.common import StringHolder
from evfl.container import Container
from evfl.entry_point import EntryPoint
from evfl.event import ActionEvent, Event, SubFlowEvent, SwitchEvent
from evfl.util import Index, make_rindex

from botw_client.delivery_plan import (
    COOK_SLOTS, POUCHES, UPGRADED, DeliveryMutation, DeliveryStep, ItemDeliveryPlan, MutationKind,
    compile_delivery_plan, droppable)
from botw_client.items import POWER_UP_LINES, load_item_map, stage_count
from .events import graph_snapshot, read_flow, write_flow
from .resources import unpack


FLOW_NAME = "Demo007_1"
# The silent twins (items given back after a reload, without the game's
# window) have their own host and EventInfo, so that giving back does not
# pause the game nor hide the HUD:
#   * what paused the game and blinked the HUD was the EventInfo key
#     is_pause_non_demo_member: absent, an event pauses whatever does not take
#     part in it. The game's own background events set it to False (e.g.
#     Npc_King_Vagrant001<Near>); so do ours (QUIET_EVENT_INFO). Measured with
#     empty entries and the request trace (console /ap-evt): with the key, no
#     blink; without it, a blink whatever the request's flags (0xf demo,
#     0x64 default, 0x19a Near, 0x1fe Background);
#   * their host is the resident OperationGuide, appended to as Demo007_1 is
#     (its own entries untouched). A flowchart whose name starts with "Demo"
#     gets the demo request flags (zeldaret/botw evtMetadata.cpp initFlags_),
#     and a new EventFlow/APDelivery.bfevfl added to TitleBG.pack was
#     accepted and never ran: an added file is not found as the resident
#     flowcharts are. Demo007_1 with the key was not tried.
QUIET_FLOW = "OperationGuide"
QUIET_EVENT_INFO = {"disable_event_start_interval": True,
                    "is_pause_non_demo_member": False,
                    "is_timeline": False, "mode": "Seamless"}
CURSOR_FLAG = "APReceivedCursor"
REJECT_COUNTER = "APDeliveryRejectCounter"
# The rune terminal's presentation, as Demo003_0 plays it (Item01..04), one
# after the other: IsDownloadDemo on, the download screen, 70 frames on a
# second system actor, the Slate's voice line (SLATE_MESSAGE), the menu closed,
# the rune's flag, then Link puts the Slate away (Demo041_0<SheikPadSetOff>,
# its player part: SheikPadSetOff then DemoWait) and 20 frames. Measured on
# the vanilla terminal: the menu consumes IsDownloadDemo as it opens, runs its
# download states and hands back the screen action on its own. Without
# SheikPadSetOff, Link stays in the pose the menu left him in, without control.
#
# The download screen needs the pause menu built at once, which the game does
# only with the map at rest (botw_client/pause_menu.py). The map rests while
# the HUD is hidden, some frames into an event; the terminal opens the screen
# after 20 s of cinematic, ours waits DOWNLOAD_SETTLE frames (measured: the
# map rests about 0.1 s after the HUD hides; 30 frames worked but showed as
# a pause).
DOWNLOAD_FLAG = "IsDownloadDemo"
DOWNLOAD_SETTLE = 10
# The download types whose "+" Purah's cutscene also powers up
# (Demo_PowerupRune, Demo032_0 Event285): Stasis only.
POWERUP_RUNES = {2}
DOWNLOAD_WAIT = 70
PLAYER = ("GameROMPlayer", "")
PLAYER_PARAMS = {"CreateMode": 0, "IsGrounding": False, "IsWorld": False, "PosX": 0.0,
                 "PosY": 0.0, "PosZ": 0.0, "RotX": 0.0, "RotY": 0.0, "RotZ": 0.0,
                 "Weapon": "", "DisableWeapon": False, "Shield": "", "DisableShield": False,
                 "Bow": "", "DisableBow": False, "ArmorHead": "", "ArmorUpper": "",
                 "ArmorLower": "", "DisableSheikPad": False}
SLATE_AWAY = {"IsWaitFinish": True, "ASName": "SheikPadSetOff", "IsIgnoreSame": False,
              "IsEnabledAnimeDriven": -1, "IsOneTimeEndKeep": True, "TargetIndex": -1,
              "SeqBank": 0, "ClothWarpMode": 1, "MorphingFrame": -1.0, "NoErrorCheck": False}
DEMO_WAIT = {"IsIgnoreSame": True, "IsEnabledAnimeDriven": -1, "ASName": "DemoWait",
             "IsWaitFinish": False, "TargetIndex": -1, "SeqBank": 0, "MorphingFrame": -1.0,
             "IsOneTimeEndKeep": True, "NoErrorCheck": False, "ClothWarpMode": -1}
AFTER_SLATE = 20
ACTOR_PARAMS = {"CreateMode": 0, "IsGrounding": False, "IsWorld": False, "PosX": 0.0,
                "PosY": 0.0, "PosZ": 0.0, "RotX": 0.0, "RotY": 0.0, "RotZ": 0.0}
SLATE_WAITER = ("EventSystemActor", "01")
SLATE_VOICE = ("NPC_DRCVoice", "")
SLATE_VOICE_PARAMS = {"IsGrounding": False, "IsWorld": False, "PosX": 0.0, "PosY": 0.0,
                      "PosZ": 0.0, "RotX": 0.0, "RotY": 0.0, "RotZ": 0.0, "CreateMode": 1}
SLATE_MESSAGE = {"IsCloseMessageDialog": True, "IsWaitFinish": True, "ASName": "",
                 "IsOverWriteLabelActorName": False, "CloseDialogOption": 0,
                 "MessageOpenDelayTime": 0, "IsWaitAS": False, "IsBecomingSpeaker": True,
                 "MessageId": "DemoMsg/Demo003_0:Demo003_0_Text005"}
BIND_ENTRY = "APBindSession"
# How long a pouch upgrade's screen stays open (measured: 90 frames, closed cleanly).
POUCH_SCREEN_FRAMES = 90


@dataclass(frozen=True)
class NativeDeliveryEntry:
    item_name: str
    entry_name: str
    step: int
    step_count: int
    cursor_delta: int
    plan: DeliveryStep
    progressive_tier: int | None = None
    # The silent twin of a step that shows the game's get window: used to
    # give back items a reloaded save lost, under one AP summary instead of
    # one window per item.
    quiet: bool = False
    # The commit of a step whose item the client dropped at Link's feet, the
    # pouch full (drop_step).
    drop: bool = False


# Rupees of a GetDemo rupee actor, given silently by Demo_IncreaseRupee.
RUPEE_VALUES = {"PutRupee": 1, "PutRupee_Blue": 5, "PutRupee_Red": 20,
                "PutRupee_Purple": 50, "PutRupee_Silver": 100, "PutRupee_Gold": 300}


# The game's action that adds a vessel without its window, as the Horned Statue
# (Demo035_0) trades them: Value 1, one container or vessel.
VESSEL_ACTIONS = {"Obj_HeartUtuwa_A_01": "Demo_IncreasePlayerMaxHeart",
                  "Obj_StaminaUtuwa_A_01": "Demo_IncreasePlayerMaxStamina"}


# A tower's map, as the tower's event ends (Demo004_0, Demo004_0_Common then C11):
# IsDownloadDemo on (Event545), the map's opening (Event284, Starter<
# Demo_StartMapOpenDemo>), 240 frames (Event593), the Slate's line "Regional map
# extracted." (Event672, Text026), the menu closed (Event591), Link puts the
# Slate away (Demo041_0<SheikPadSetOff>). Measured from the client: the
# opening plays once IsDownloadDemo is set and the map rests, then the map stays
# open until the menu is closed. Without a tower near its actor (EventSystemActor)
# the opening takes the tower the client wrote (tools/build_tower_maps_native.py).
MAP_OPEN_FRAMES = 240
MAP_MESSAGE = "DemoMsg/Demo004_0:Demo004_0_Text026"


# The Sheikah Sensor, as the first tower gives it once its map is open
# (Demo004_0 Event595 → Event591): its flag, 30 frames, the sensor's download
# (Demo_DownloadShiekSensor), the Slate's line, its icon moved to the HUD
# (Demo_DownloadSensorMoveIcon), 15 frames, the menu closed; the waits and the
# line are Purah's (Demo032_0 Event320, Event311, Event325). Its "+", as Purah
# gives it (Demo032_0 Event214 → Event305, then Event324, Event319, Event158,
# Event258): the upgrade's download (Demo_ShiekSensorPlusDownload), 60 frames,
# "linked to...", 15 frames, the icon, 70 frames, "upgraded", the Lv2
# flag, the menu closed. Read in U-King.rpx (AI classes DownloadShiekSensor
# 0x02AB1F90, ShiekSensorPlusDownloadDemo 0x02AC3BC8, DownloadShiekSensorMoveIcon
# 0x02AB1FD4): the three act on the map screen (0x2A) and open no menu; without
# that screen ready they end at once, showing nothing. Purah's "+" runs with
# IsDownloadDemo set and no menu open; so do both here, after DOWNLOAD_SETTLE.
SENSOR_LINE = "DemoMsg/Demo032_0:Demo032_0_Text022"
SENSOR_PLUS_LINES = ("DemoMsg/Demo032_0:Demo032_0_Text024", "DemoMsg/Demo032_0:Demo032_0_Text018")
SENSOR_BEFORE = 30
SENSOR_WAIT = 60
SENSOR_ICON_WAIT = 15
SENSOR_AFTER_ICON = 15
SENSOR_PLUS_LAST = 70
SENSORS = (MutationKind.SENSOR_DOWNLOAD, MutationKind.SENSOR_POWER_UP)


# The screens whose silent twin sets their flags only.
SCREEN_FLAGS = (MutationKind.RUNE_DOWNLOAD, MutationKind.RUNE_POWER_UP, MutationKind.MAP_OPEN,
                *SENSORS)


def screen_flags(mutation: DeliveryMutation) -> tuple[str, ...]:
    """The flags a screen's presentation sets: its target, and a Sensor's start flags."""
    return (mutation.target, *(mutation.value or ())) if mutation.kind in SENSORS \
        else (mutation.target,)


def quiet_step(plan: DeliveryStep) -> DeliveryStep | None:
    """The same step without the game's get window, when there is one: pouch
    items granted directly, champion powers without their window (pouch,
    equipment, flag), rupees by the game's own Demo_IncreaseRupee (a bare
    GameData counter write does not give them; quests use this action), heart
    containers and stamina vessels by the Horned Statue's action (a bare counter
    write does not give them either). A rune's or a map's twin sets its flag only. A trap's
    twin has no effect: given back after a reload, a trap is spent, not suffered
    again."""
    traps = [m for m in plan.mutations
             if m.kind in (MutationKind.TRAP, MutationKind.NATIVE_TRAP)]
    if traps and len(plan.mutations) == 1:
        return replace(plan, host=None, mutations=(replace(
            traps[0], kind=MutationKind.TRAP_SPENT, value=None),))
    bundles = [m for m in plan.mutations if m.kind is MutationKind.GET_DEMO_BUNDLE]
    if bundles and len(plan.mutations) == 1:
        return replace(plan, mutations=(replace(
            bundles[0], kind=MutationKind.INCREASE_PORCH, value=1),))
    if any(m.kind in (MutationKind.COOK, MutationKind.POUCH_SLOT) for m in plan.mutations):
        # The same dish or slot, without its window (the builder reads `quiet`).
        return plan
    if any(m.kind in SCREEN_FLAGS for m in plan.mutations):
        return replace(plan, mutations=tuple(
            quiet for m in plan.mutations
            for quiet in ((DeliveryMutation(MutationKind.SET_BOOL, flag, True, value_type="bool")
                           for flag in screen_flags(m)) if m.kind in SCREEN_FLAGS else (m,))))
    rupees = [m for m in plan.mutations if m.kind is MutationKind.GET_DEMO_ACTOR
              and m.target in RUPEE_VALUES]
    if rupees and len(plan.mutations) == 1:
        return replace(plan, mutations=(replace(
            rupees[0], kind=MutationKind.INCREASE_RUPEE,
            value=RUPEE_VALUES[rupees[0].target]),))
    vessels = [m for m in plan.mutations if m.kind is MutationKind.GET_DEMO_ACTOR
               and m.target in VESSEL_ACTIONS]
    if vessels and len(plan.mutations) == 1:
        return replace(plan, mutations=(replace(
            vessels[0], kind=MutationKind.INCREASE_MAX, target=VESSEL_ACTIONS[vessels[0].target],
            value=1),))
    if not plan.capacity_actor and not any(
            m.kind is MutationKind.CHAMPION_ACTOR for m in plan.mutations):
        return None
    if not any(m.kind in (MutationKind.GET_DEMO_ACTOR, MutationKind.CHAMPION_ACTOR)
               for m in plan.mutations):
        return None
    return replace(plan, mutations=tuple(
        replace(m, kind=MutationKind.GRANT_ACTOR) if m.kind is MutationKind.GET_DEMO_ACTOR
        else m for m in plan.mutations))


def drop_step(plan: DeliveryStep) -> DeliveryStep | None:
    """The step's commit alone, for an item the client dropped at Link's feet
    when the pouch had no room (botw_client/item_drop.py): only for the items
    measured on the ground; or for a horse the stables had no room for, which
    the client created by Link (botw_client/horse_stable.py)."""
    horse = next((m for m in plan.mutations if m.kind is MutationKind.REGISTER_HORSE), None)
    if horse is not None:
        return DeliveryStep((DeliveryMutation(MutationKind.DROPPED, horse.target, 1),))
    if not droppable(plan.capacity_actor):
        return None
    return DeliveryStep((DeliveryMutation(MutationKind.DROPPED, plan.capacity_actor, 1),))


def shows_window(plan: DeliveryStep) -> bool:
    """The step opens the game's window (GetDemo, champion powers, the rune
    download screen, the map's opening, the Sensor's download)."""
    return any(m.kind in (MutationKind.GET_DEMO_ACTOR, MutationKind.CHAMPION_ACTOR,
                          MutationKind.RUNE_DOWNLOAD, MutationKind.RUNE_POWER_UP,
                          MutationKind.GET_DEMO_BUNDLE, *SENSORS,
                          MutationKind.COOK, MutationKind.POUCH_SLOT, MutationKind.MAP_OPEN)
               for m in plan.mutations)


def host_of(entry: NativeDeliveryEntry) -> str:
    """Demo007_1 for a step that opens the game's window, QUIET_FLOW for all
    others: the silent twins, and the steps with no window of their own
    (horse gear), which would pause the game and blink the
    HUD in Demo007_1 for nothing to show (seen with runes). A step that names its
    host lives there: the Blood Moon trap calls a cutscene, which only a demo
    event can (botw_patch/traps.py)."""
    if entry.plan.host and not entry.quiet:
        return entry.plan.host
    return QUIET_FLOW if entry.quiet or not shows_window(entry.plan) else FLOW_NAME


# After the player's own goal, the items their collect sends that are not progression
# are not given: one entry moves the cursor past 2^k of them at once (runtime._skip_run).
SKIP_SIZES = tuple(1 << k for k in range(11))


def skip_entries() -> list[NativeDeliveryEntry]:
    return [NativeDeliveryEntry(
        item_name="", entry_name=f"APD_SKIP_{size:04X}", step=0, step_count=1, cursor_delta=0x100 * size,
        plan=DeliveryStep((DeliveryMutation(MutationKind.SKIPPED, "", size),)), quiet=True)
        for size in SKIP_SIZES]


def _entry_stem(item_name: str, progressive_tier: int | None) -> str:
    identity = item_name if progressive_tier is None else (
        f"{item_name}\0tier={progressive_tier}")
    return f"APD_{zlib.crc32(identity.encode('utf-8')) & 0xffffffff:08X}"


def _cursor_delta(step: int, step_count: int) -> int:
    if step + 1 < step_count:
        return 1
    return 0x100 - step


def compile_native_entries(mapping=None, *, regional_runes: bool = False
                           ) -> tuple[list[NativeDeliveryEntry], dict[str, str]]:
    """Compile the action families supported by verified vanilla commands.
    regional_runes: with the items of the world's regional_runes, which only the packs
    of a seed with the option carry, so that the others keep their identity.

    Pouch actors, boolean flags and the vanilla GetDemo specialized path are
    supported. Bare counters remain rejected: changing a related GameData value
    can commit without delivering the gameplay item (measured).
    """
    mapping = load_item_map() if mapping is None else mapping
    entries: list[NativeDeliveryEntry] = []
    unsupported: dict[str, str] = {}
    for item_name in sorted(mapping):
        kind = mapping[item_name]["delivery"]["kind"]
        if kind in {"counter", "counter_at_least"}:
            unsupported[item_name] = "bare GameData counter delivery is withdrawn"
            continue
        if kind == "manual_prompt":
            unsupported[item_name] = "no automatic native action"
            continue
        if kind in ("regional_rune", "rune_upgrade") and not regional_runes:
            continue

        stages = stage_count(mapping[item_name])
        # A regional rune: the rune (its first copy, of any region), then nothing more.
        tiers = range(len(mapping[item_name]["delivery"]["actors"])) \
            if kind == "progressive_actors" else range(2) if kind == "regional_rune" \
            else range(stages) if stages else (None,)
        rune = mapping[item_name]["delivery"].get("rune")
        if kind == "regional_rune" and any(
                entry["delivery"] == {"kind": "rune_upgrade", "rune": rune} for entry in mapping.values()):
            tiers = (*tiers, UPGRADED)
        for tier in tiers:
            if tier == UPGRADED:
                plan = compile_delivery_plan(item_name, 0, mapping)
                twin = quiet_step(compile_delivery_plan(rune, 1, mapping).steps[0])
                plan = replace(plan, steps=plan.steps + (twin,))
            else:
                plan: ItemDeliveryPlan = compile_delivery_plan(
                    item_name, received_before=0 if tier is None else tier,
                    mapping=mapping)
            stem = _entry_stem(item_name, tier)
            for step, operation in enumerate(plan.steps):
                entries.append(NativeDeliveryEntry(
                    item_name=item_name,
                    entry_name=f"{stem}_{step:02X}",
                    step=step,
                    step_count=len(plan.steps),
                    cursor_delta=_cursor_delta(step, len(plan.steps)),
                    plan=operation,
                    progressive_tier=tier))
                quiet = quiet_step(operation)
                main = entries[-1]
                if quiet is not None:
                    entries.append(replace(main, entry_name=f"{stem}_{step:02X}Q",
                                           plan=quiet, quiet=True))
                dropped = drop_step(operation)
                if dropped is not None:
                    entries.append(replace(main, entry_name=f"{stem}_{step:02X}D",
                                           plan=dropped, drop=True))

    names = [entry.entry_name for entry in entries]
    if len(names) != len(set(names)):
        raise ValueError("native delivery entry-name collision")
    return entries, unsupported


def delivery_catalog(mapping=None, *, binding_token: int | None = None,
                     regional_runes: bool = False) -> dict:
    entries, unsupported = compile_native_entries(mapping, regional_runes=regional_runes)
    items: dict[str, dict] = {}
    for entry in entries:
        item = items.setdefault(entry.item_name, {"variants": {}})
        variant = "default" if entry.progressive_tier is None else str(
            entry.progressive_tier)
        if entry.quiet:
            # Follows its step: the catalogue names it on that step.
            item["variants"][variant][-1]["quiet_entry"] = entry.entry_name
            item["variants"][variant][-1]["quiet_flow"] = QUIET_FLOW
            continue
        if entry.drop:
            item["variants"][variant][-1]["drop_entry"] = entry.entry_name
            item["variants"][variant][-1]["drop_flow"] = QUIET_FLOW
            continue
        item["variants"].setdefault(variant, []).append({
            "entry": entry.entry_name,
            **({"flow": QUIET_FLOW} if host_of(entry) == QUIET_FLOW else {}),
            "step": entry.step,
            "step_count": entry.step_count,
            "cursor_delta": entry.cursor_delta,
            "capacity_actor": entry.plan.capacity_actor,
            "mutations": [asdict(mutation) for mutation in entry.plan.mutations],
        })
    result = {
        "schema": 1,
        "flow": FLOW_NAME,
        "cursor": "(received_index << 8) | step",
        "reject_counter": REJECT_COUNTER,
        "items": items,
        "skip": {str(entry.plan.mutations[0].value): {
            "entry": entry.entry_name, "flow": QUIET_FLOW, "cursor_delta": entry.cursor_delta}
            for entry in skip_entries()},
        "unsupported": unsupported,
    }
    if binding_token is not None:
        if not isinstance(binding_token, int) or not 0 < binding_token <= 0x7FFFFFFF:
            raise ValueError("binding token must be a positive signed s32")
        result["binding"] = {
            "entry": BIND_ENTRY,
            "seed_token": binding_token,
            "requires_cursor": 0,
            "requires_token": 0,
        }
    return result


def patch_session_binding(data: bytes, binding_token: int) -> tuple[bytes, list[str]]:
    """Append a literal, guarded zero-ledger session binding entry."""
    if not isinstance(binding_token, int) or not 0 < binding_token <= 0x7FFFFFFF:
        raise ValueError("binding token must be a positive signed s32")
    flow = read_flow(data)
    before = graph_snapshot(flow)
    chart = flow.flowchart
    if chart.name != FLOW_NAME or any(
            entry.name == BIND_ENTRY for entry in chart.entry_points):
        raise ValueError("session binding entry collision or wrong flow")
    system = next(actor for actor in chart.actors
                  if str(actor.identifier) == "EventSystemActor")

    def holder(collection, command):
        found = next((value for value in collection if str(value) == command), None)
        if found is None:
            found = StringHolder(command)
            collection.append(found)
        return found

    set_int = holder(system.actions, "Demo_SetGameDataInt")
    flag_on = holder(system.actions, "Demo_FlagON")
    flag_off = holder(system.actions, "Demo_FlagOFF")
    wait = holder(system.actions, "Demo_WaitFrame")
    check_int = holder(system.queries, "CheckGameDataInt")

    def action(name, command, params, nxt=None):
        event = Event()
        event.name = name
        event.data = ActionEvent()
        event.data.actor = make_rindex(system)
        event.data.actor_action = make_rindex(command)
        event.data.params = Container()
        event.data.params.data = params
        event.data.nxt = make_rindex(nxt) if nxt is not None else Index()
        chart.events.append(event)
        return event

    refused = action(BIND_ENTRY + "_Refused", wait, {
        "Frame": 0, "IsWaitFinish": True})
    guard_off = action(BIND_ENTRY + "_GuardOFF", flag_off, {
        "FlagName": "SaveProhibition", "IsWaitFinish": True})
    write_token = action(BIND_ENTRY + "_WriteToken", set_int, {
        "GameDataIntName": "APSeedToken", "Value": binding_token,
        "IsWaitFinish": True}, guard_off)
    guard_on = action(BIND_ENTRY + "_GuardON", flag_on, {
        "FlagName": "SaveProhibition", "IsWaitFinish": True}, write_token)

    def check(name, flag, yes):
        event = Event()
        event.name = name
        event.data = SwitchEvent()
        event.data.actor = make_rindex(system)
        event.data.actor_query = make_rindex(check_int)
        event.data.params = Container()
        event.data.params.data = {
            "GameDataIntName": flag, "Value": 0, "Operator": "Equal"}
        event.data.cases = {1: make_rindex(yes), 0: make_rindex(refused)}
        chart.events.append(event)
        return event

    cursor_zero = check(BIND_ENTRY + "_CursorZero", "APReceivedCursor", guard_on)
    token_zero = check(BIND_ENTRY + "_TokenZero", "APSeedToken", cursor_zero)
    entry = EntryPoint(BIND_ENTRY)
    entry.main_event = make_rindex(token_zero)
    chart.entry_points.append(entry)

    result = write_flow(flow)
    after = graph_snapshot(read_flow(result))
    for name, node in before["events"].items():
        if after["events"].get(name) != node:
            raise ValueError(f"existing event changed by session binding: {name}")
    if after["entry_points"][:len(before["entry_points"])] != before["entry_points"]:
        raise ValueError("existing entry points changed by session binding")
    return result, [
        f"append {BIND_ENTRY} for token {binding_token}",
        "require APSeedToken=0 and APReceivedCursor=0",
        "guard native APSeedToken setter with SaveProhibition",
    ]


def retarget_session_binding(data: bytes, old_token: int,
                             new_token: int) -> tuple[bytes, list[str]]:
    """Change only the literal token of an existing guarded binding entry."""
    if (not isinstance(new_token, int) or not 0 < new_token <= 0x7FFFFFFF
            or new_token == old_token):
        raise ValueError("new binding token must be a distinct positive signed s32")
    flow = read_flow(data)
    before = graph_snapshot(flow)
    write_name = BIND_ENTRY + "_WriteToken"
    expected = {
        "GameDataIntName": "APSeedToken", "Value": old_token,
        "IsWaitFinish": True,
    }
    node = before["events"].get(write_name)
    if (before["name"] != FLOW_NAME
            or dict(before["entry_points"]).get(BIND_ENTRY) != BIND_ENTRY + "_TokenZero"
            or node is None or node.get("actor_action") != "Demo_SetGameDataInt"
            or node.get("params") != expected
            or node.get("nxt") != BIND_ENTRY + "_GuardOFF"):
        raise ValueError("existing native session binding differs from audited layout")
    event = next(event for event in flow.flowchart.events if event.name == write_name)
    event.data.params.data["Value"] = new_token
    result = write_flow(flow)
    after = graph_snapshot(read_flow(result))
    expected_after = copy.deepcopy(before)
    expected_after["events"][write_name]["params"]["Value"] = new_token
    if after != expected_after:
        raise ValueError("retarget changed an unrelated delivery event")
    return result, [f"retarget {BIND_ENTRY} token {old_token} -> {new_token}"]


def _require_donors(guard_raw: bytes, capacity_raw: bytes,
                    full_raw: bytes, grant_raw: bytes,
                    special_raw: bytes) -> None:
    guard = graph_snapshot(read_flow(guard_raw))["events"].values()
    for command in ("Demo_FlagON", "Demo_FlagOFF"):
        if not any(node.get("actor_action") == command and node.get("params") == {
                "FlagName": "SaveProhibition", "IsWaitFinish": True}
                   for node in guard):
            raise ValueError(f"vanilla {command}(SaveProhibition) donor unavailable")

    capacity = graph_snapshot(read_flow(capacity_raw))["events"].values()
    if not any(node.get("actor_query") == "CheckAddPorchItem" and
               node.get("params") == {
                   "Count": 1,
                   "PorchItemName": ("Argument", "Arg_CurrentActorName")}
               for node in capacity):
        raise ValueError("vanilla CheckAddPorchItem donor unavailable")

    full = graph_snapshot(read_flow(full_raw))["events"].values()
    if not any(node.get("actor_action") == "Demo_AppearFullPouchInfo" and
               node.get("params") == {
                   "IsWaitFinish": True,
                   "PorchItemName": ("Argument", "PorchItemName")}
               for node in full):
        raise ValueError("vanilla full-pouch donor unavailable")

    grant = graph_snapshot(read_flow(grant_raw))["events"].values()
    if not any(node.get("actor_action") == "Demo_SetItemDataToPouch" and
               node.get("params", {}).get("TargetActorName") ==
               ("Argument", "CheckTargetActorName")
               for node in grant):
        raise ValueError("vanilla pouch-grant donor unavailable")
    special = graph_snapshot(read_flow(special_raw))["events"].values()
    if not any(node.get("res_flowchart_name") == "GetDemo"
               and node.get("entry_point_name") == "GetItemByName"
               and set(node.get("params", {})) == {
                   "CheckTargetActorName", "IsInvalidOpenPouch"}
               for node in special):
        raise ValueError("vanilla GetDemo<GetItemByName> donor unavailable")


def require_champion_grant_donor(raw: bytes) -> None:
    """Require the vanilla GetItemByName grant chain.

    Our champion entries replay it: pouch, equipment, the get window
    (ShowGetDemoDialogByName), then the get flag.
    """
    events = graph_snapshot(read_flow(raw))["events"]
    for name, command, field, wait in (
            ('Event198', 'Demo_SetItemDataToPouch', 'TargetActorName', False),
            ('Event208', 'Demo_CheckAndCreateEquip', 'TargetActorName', True),
            ('Event255', 'Demo_SetGetFlagByActorName', 'ActorName', True)):
        node = events.get(name, {})
        if (node.get('actor') != 'EventSystemActor'
                or node.get('actor_action') != command
                or node.get('params') != {'IsWaitFinish':wait,
                    field:('Argument', 'CheckTargetActorName')}):
            raise ValueError('vanilla champion grant donor unavailable')
    if (events['Event198'].get('nxt') != 'Event208'
            or events['Event208'].get('nxt') != 'Event197'
            or events['Event197'].get('entry_point_name') != 'ShowGetDemoDialogByName'
            or events['Event197'].get('nxt') != 'Event255'):
        raise ValueError('vanilla champion grant order changed')


def patch_delivery_flow(data: bytes, guard_donor: bytes, capacity_donor: bytes,
                        full_donor: bytes, grant_donor: bytes,
                        special_donor: bytes,
                        mapping=None, *, quiet: bool = False,
                        regional_runes: bool = False) -> tuple[bytes, list[str]]:
    """Append one guarded entry per supported native delivery step: the
    steps with the game's window to Demo007_1, or, with `quiet`, all others
    (silent twins, steps without a window) to QUIET_FLOW (see host_of)."""
    specs, unsupported = compile_native_entries(mapping, regional_runes=regional_runes)
    host = QUIET_FLOW if quiet else FLOW_NAME
    specs = [spec for spec in specs + skip_entries() if host_of(spec) == host]
    _require_donors(guard_donor, capacity_donor, full_donor, grant_donor,
                    special_donor)
    champions = any(m.kind is MutationKind.CHAMPION_ACTOR
                    for spec in specs for m in spec.plan.mutations)
    if champions:
        require_champion_grant_donor(grant_donor)
    flow = read_flow(data)
    before = graph_snapshot(flow)
    chart = flow.flowchart
    if chart.name != host:
        raise ValueError(f"wrong delivery host flow: {chart.name}")
    existing_events = {event.name for event in chart.events}
    existing_entries = {entry.name for entry in chart.entry_points}
    if any(spec.entry_name in existing_entries for spec in specs):
        raise ValueError("native delivery entry already present")

    system = next(actor for actor in chart.actors
                  if str(actor.identifier) == "EventSystemActor")

    def holder(collection, command):
        found = next((value for value in collection if str(value) == command), None)
        if found is None:
            found = StringHolder(command)
            collection.append(found)
        return found

    action_names = (
        "Demo_FlagON", "Demo_FlagOFF", "Demo_SetItemDataToPouch",
        "Demo_AppearFullPouchInfo", "Demo_IncreaseGameDataInt",
        "Demo_SetGameDataInt")
    upgrades = any(m.kind is MutationKind.CHAMPION_UPGRADE for spec in specs for m in spec.plan.mutations)
    if champions or upgrades:
        action_names += ('Demo_CheckAndCreateEquip', 'Demo_SetGetFlagByActorName')
    if upgrades:
        action_names += ('Demo_DeletePorchItemInEquip',)
    if any(m.kind is MutationKind.INCREASE_RUPEE for spec in specs for m in spec.plan.mutations):
        action_names += ('Demo_IncreaseRupee',)
    action_names += tuple(sorted({m.target for spec in specs for m in spec.plan.mutations
                                  if m.kind is MutationKind.INCREASE_MAX}))
    runes = any(m.kind in (MutationKind.RUNE_DOWNLOAD, MutationKind.RUNE_POWER_UP)
                for spec in specs for m in spec.plan.mutations)
    if runes:
        action_names += ('Demo_OpenItemDownloadDemo', 'Demo_CloseItemMenu')
    if any(m.kind is MutationKind.RUNE_POWER_UP and int(m.value) in POWERUP_RUNES
           for spec in specs for m in spec.plan.mutations):
        action_names += ('Demo_PowerupRune',)
    kinds = {m.kind for spec in specs for m in spec.plan.mutations}
    maps = MutationKind.MAP_OPEN in kinds
    if MutationKind.INCREASE_PORCH in kinds:
        action_names += ('Demo_IncreasePorchItem',)
    if MutationKind.COOK in kinds:
        action_names += ('Demo_SetCookItem', 'Demo_WaitFrame')
    if MutationKind.POUCH_SLOT in kinds:
        action_names += ('Demo_OpenPouchAddStockNum', 'Demo_ClosePouchAddStockNum', 'Demo_WaitFrame')
    if maps:
        action_names += ('Demo_StartMapOpenDemo', 'Demo_CloseItemMenu')
    sensors = bool(kinds & set(SENSORS))
    if MutationKind.SENSOR_DOWNLOAD in kinds:
        action_names += ('Demo_DownloadShiekSensor',)
    if MutationKind.SENSOR_POWER_UP in kinds:
        action_names += ('Demo_ShiekSensorPlusDownload',)
    if sensors:
        action_names += ('Demo_DownloadSensorMoveIcon', 'Demo_CloseItemMenu')
    actions = {name: holder(system.actions, name) for name in action_names}
    queries = {"CheckAddPorchItem": holder(
        system.queries, "CheckAddPorchItem")}
    if MutationKind.POUCH_SLOT in kinds:
        queries["CheckFlag"] = holder(system.queries, "CheckFlag")
        queries["HasPouchItemByPouchCategory"] = holder(system.queries, "HasPouchItemByPouchCategory")

    def action(name, command, params, nxt=None):
        if name in existing_events:
            raise ValueError(f"delivery event collision: {name}")
        existing_events.add(name)
        event = Event()
        event.name = name
        event.data = ActionEvent()
        event.data.actor = make_rindex(system)
        event.data.actor_action = make_rindex(actions[command])
        event.data.params = Container()
        event.data.params.data = params
        event.data.nxt = make_rindex(nxt) if nxt is not None else Index()
        chart.events.append(event)
        return event

    def actor_of(identifier, params):
        # A Demo003_0 actor, declared as it declares it when missing.
        found = next((actor for actor in chart.actors
                      if (actor.identifier.name, actor.identifier.sub_name) == identifier), None)
        if found is None:
            found = Actor()
            found.identifier = ActorIdentifier(*identifier)
            found.params = Container()
            found.params.data = dict(params)
            found.concurrent_clips = 1
            chart.actors.append(found)
        return found

    def acted(name, actor, command, params, nxt=None):
        if name in existing_events:
            raise ValueError(f"delivery event collision: {name}")
        existing_events.add(name)
        event = Event()
        event.name = name
        event.data = ActionEvent()
        event.data.actor = make_rindex(actor)
        event.data.actor_action = make_rindex(holder(actor.actions, command))
        event.data.params = Container()
        event.data.params.data = params
        event.data.nxt = make_rindex(nxt) if nxt is not None else Index()
        chart.events.append(event)
        return event

    if runes or maps or sensors:
        waiter = actor_of(SLATE_WAITER, ACTOR_PARAMS)
        voice = actor_of(SLATE_VOICE, SLATE_VOICE_PARAMS)
        player = actor_of(PLAYER, PLAYER_PARAMS)

    def switch(name, command, params, yes, no):
        if name in existing_events:
            raise ValueError(f"delivery event collision: {name}")
        existing_events.add(name)
        event = Event()
        event.name = name
        event.data = SwitchEvent()
        event.data.actor = make_rindex(system)
        event.data.actor_query = make_rindex(queries[command])
        event.data.params = Container()
        event.data.params.data = params
        event.data.cases = {1: make_rindex(yes), 0: make_rindex(no)}
        chart.events.append(event)
        return event

    def subflow(name, flow_name, entry_name, params, nxt=None):
        if name in existing_events:
            raise ValueError(f"delivery event collision: {name}")
        existing_events.add(name)
        event = Event()
        event.name = name
        event.data = SubFlowEvent()
        event.data.res_flowchart_name = flow_name
        event.data.entry_point_name = entry_name
        event.data.params = Container()
        event.data.params.data = params
        event.data.nxt = make_rindex(nxt) if nxt is not None else Index()
        chart.events.append(event)
        return event

    for spec in specs:
        stem = spec.entry_name
        # A trap strikes once its delivery is committed and the guard released:
        # a cutscene (Blood Moon) outlasts the client's wait for the commit, and a
        # trap committed but cut short is spent, never suffered twice.
        strike = None
        for index, mutation in enumerate(spec.plan.mutations):
            if mutation.kind is MutationKind.TRAP:
                if mutation.target not in existing_entries:
                    raise ValueError(f"trap entry missing from {chart.name}: {mutation.target}")
                strike = subflow(stem + f"_Mut{index}", "", mutation.target, {})
        guard_off = action(stem + "_GuardOFF", "Demo_FlagOFF", {
            "FlagName": "SaveProhibition", "IsWaitFinish": True}, strike)
        commit = action(stem + "_Commit", "Demo_IncreaseGameDataInt", {
            "GameDataIntName": CURSOR_FLAG, "Value": spec.cursor_delta,
            "IsWaitFinish": True}, guard_off)
        nxt = commit
        for index, mutation in reversed(list(enumerate(spec.plan.mutations))):
            if mutation.kind is MutationKind.CHAMPION_UPGRADE:
                # Demo622_N_GetUI's delete (Event456 of Demo622_2), then the
                # DLC power without its window (CHAMPION_UPGRADE).
                base_flag = action(stem + f"_Mut{index}_BaseFlag", 'Demo_SetGetFlagByActorName', {
                    'ActorName':mutation.value, 'IsWaitFinish':True}, nxt)
                get_flag = action(stem + f"_Mut{index}_GetFlag", 'Demo_SetGetFlagByActorName', {
                    'ActorName':mutation.target, 'IsWaitFinish':True}, base_flag)
                equip = action(stem + f"_Mut{index}_Equip", 'Demo_CheckAndCreateEquip', {
                    'TargetActorName':mutation.target, 'IsWaitFinish':True}, get_flag)
                pouch = action(stem + f"_Mut{index}_Pouch", 'Demo_SetItemDataToPouch', {
                    'TargetActorName':mutation.target, 'IsWaitFinish':False}, equip)
                nxt = action(stem + f"_Mut{index}", 'Demo_DeletePorchItemInEquip', {
                    'PorchItemName':mutation.value, 'DeleteNum':-1, 'IsWaitFinish':True}, pouch)
            elif mutation.kind is MutationKind.CHAMPION_ACTOR and spec.quiet:
                # Pouch, equipment, flag, without the window.
                get_flag = action(stem + f"_Mut{index}_GetFlag", 'Demo_SetGetFlagByActorName', {
                    'ActorName':mutation.target, 'IsWaitFinish':True}, nxt)
                equip = action(stem + f"_Mut{index}_Equip", 'Demo_CheckAndCreateEquip', {
                    'TargetActorName':mutation.target, 'IsWaitFinish':True}, get_flag)
                nxt = action(stem + f"_Mut{index}", 'Demo_SetItemDataToPouch', {
                    'TargetActorName':mutation.target, 'IsWaitFinish':False}, equip)
            elif mutation.kind is MutationKind.CHAMPION_ACTOR:
                get_flag = action(stem + f"_Mut{index}_GetFlag", 'Demo_SetGetFlagByActorName', {
                    'ActorName':mutation.target, 'IsWaitFinish':True}, nxt)
                # The game's own get window, where vanilla GetItemByName shows
                # it (Event197): kept since the AP journal names the sender
                # instead of an AP window.
                show = subflow(stem + f"_Mut{index}_Show", "GetDemo",
                               "ShowGetDemoDialogByName", {
                    "CheckTargetActorName": mutation.target,
                    "IsInvalidOpenPouch": False}, get_flag)
                equip = action(stem + f"_Mut{index}_Equip", 'Demo_CheckAndCreateEquip', {
                    'TargetActorName':mutation.target, 'IsWaitFinish':True}, show)
                nxt = action(stem + f"_Mut{index}", 'Demo_SetItemDataToPouch', {
                    'TargetActorName':mutation.target, 'IsWaitFinish':False}, equip)
            elif mutation.kind in (MutationKind.RUNE_DOWNLOAD, MutationKind.RUNE_POWER_UP):
                # Demo003_0 Item01..04 (see DOWNLOAD_FLAG); a "+", as Purah's
                # upgrade shows it (Demo032_0 Event188/191, then Event262/263).
                power_up = mutation.kind is MutationKind.RUNE_POWER_UP
                line = dict(SLATE_MESSAGE, MessageId=POWER_UP_LINES[int(mutation.value)]) \
                    if power_up else dict(SLATE_MESSAGE)
                after = acted(stem + f"_Mut{index}_After", waiter, "Demo_WaitFrame", {
                    "IsWaitFinish": True, "Frame": AFTER_SLATE}, nxt)
                idle = acted(stem + f"_Mut{index}_Idle", player, "Demo_PlayASAdapt",
                             dict(DEMO_WAIT), after)
                away = acted(stem + f"_Mut{index}_Away", player, "Demo_PlayASAdapt",
                             dict(SLATE_AWAY), idle)
                if power_up:
                    # Purah's order (Demo032_0 Event262 → Event159/Event160 →
                    # Event285 → Event258): the "+" flag, Stasis' Demo_PowerupRune,
                    # then the menu closes; the HUD redraws its rune icon on that
                    # close, so a flag set after it leaves the old icon.
                    close = action(stem + f"_Mut{index}_Close", "Demo_CloseItemMenu", {
                        "IsWaitFinish": True}, away)
                    if int(mutation.value) in POWERUP_RUNES:
                        close = action(stem + f"_Mut{index}_PowerUp", "Demo_PowerupRune", {
                            "RuneType": int(mutation.value), "IsWaitFinish": True}, close)
                    flag = action(stem + f"_Mut{index}_Flag", "Demo_FlagON", {
                        "FlagName": mutation.target, "IsWaitFinish": True}, close)
                    voiced = acted(stem + f"_Mut{index}_Voice", voice, "Demo_OpenMessageDialog",
                                   line, flag)
                else:
                    flag = action(stem + f"_Mut{index}_Flag", "Demo_FlagON", {
                        "FlagName": mutation.target, "IsWaitFinish": True}, away)
                    close = action(stem + f"_Mut{index}_Close", "Demo_CloseItemMenu", {
                        "IsWaitFinish": True}, flag)
                    voiced = acted(stem + f"_Mut{index}_Voice", voice, "Demo_OpenMessageDialog",
                                   line, close)
                waited = acted(stem + f"_Mut{index}_Wait", waiter, "Demo_WaitFrame", {
                    "IsWaitFinish": True, "Frame": DOWNLOAD_WAIT}, voiced)
                # IsEquip selects the new rune, as a terminal does; not a rune
                # selected only when none is in hand (SELECT_IF_NONE).
                equip = not any(m.kind is MutationKind.SELECT_IF_NONE for m in spec.plan.mutations)
                screen = action(stem + f"_Mut{index}_Open", "Demo_OpenItemDownloadDemo", {
                    "ItemType": int(mutation.value), "IsWaitFinish": True, "IsEquip": equip,
                    "IsPowerUp": power_up, "IsPlayerClose": False}, waited)
                settle = acted(stem + f"_Mut{index}_Settle", waiter, "Demo_WaitFrame", {
                    "IsWaitFinish": True, "Frame": DOWNLOAD_SETTLE}, screen)
                nxt = action(stem + f"_Mut{index}", "Demo_FlagON", {
                    "FlagName": DOWNLOAD_FLAG, "IsWaitFinish": True}, settle)
            elif mutation.kind in (MutationKind.TRAP, MutationKind.TRAP_SPENT,
                                   MutationKind.NATIVE_TRAP, MutationKind.DROPPED,
                                   MutationKind.SELECT_IF_NONE, MutationKind.REGISTER_HORSE,
                                   MutationKind.ALREADY_OWNED, MutationKind.SKIPPED):
                # TRAP: after the guard (above); SPENT, ALREADY_OWNED, SKIPPED: no effect; NATIVE_TRAP:
                # played by the client once it has seen the commit; DROPPED and
                # REGISTER_HORSE: done by the client before the commit;
                # SELECT_IF_NONE: asked by the client after the commit.
                continue
            elif mutation.kind is MutationKind.GET_DEMO_BUNDLE:
                nxt = subflow(stem + f"_Mut{index}", "GetDemo", "GetItemByName", {
                    "CheckTargetActorName": mutation.target,
                    "IsInvalidOpenPouch": True}, nxt)
            elif mutation.kind is MutationKind.INCREASE_PORCH:
                nxt = action(stem + f"_Mut{index}", "Demo_IncreasePorchItem", {
                    "PorchItemName": mutation.target, "Value": int(mutation.value),
                    "IsWaitFinish": True}, nxt)
            elif mutation.kind is MutationKind.COOK:
                if not spec.quiet:
                    # As the cooking pot ends (Demo001_0 Event114, Event113, Event101).
                    nxt = subflow(stem + f"_Mut{index}_Show", "GetDemo", "ShowGetDemoCookResult", {
                        "IsInvalidOpenPouch": True, "EnableMultiGet": True}, nxt)
                    nxt = action(stem + f"_Mut{index}_Wait", "Demo_WaitFrame", {
                        "Frame": 1, "IsWaitFinish": True}, nxt)
                    nxt = action(stem + f"_Mut{index}_Number", "Demo_SetGameDataInt", {
                        "GameDataIntName": "GiveItemNumber", "Value": 1,
                        "IsWaitFinish": True}, nxt)
                ingredients = (list(mutation.value) + [""] * COOK_SLOTS)[:COOK_SLOTS]
                nxt = action(stem + f"_Mut{index}", "Demo_SetCookItem", {
                    "IsWaitFinish": True, "SetNum": 1,
                    **{f"PorchItemName{slot + 1:02d}": name
                       for slot, name in enumerate(ingredients)}}, nxt)
            elif mutation.kind is MutationKind.POUCH_SLOT:
                pouch, mut = POUCHES[mutation.target], stem + f"_Mut{index}"
                tail = nxt
                if not spec.quiet:
                    # Hestu's pouch screen (Npc_OldKorok Event790-894), without his line.
                    tail = action(mut + "_After", "Demo_WaitFrame", {
                        "Frame": 5, "IsWaitFinish": True}, tail)
                    tail = action(mut + "_Close", "Demo_ClosePouchAddStockNum", {
                        "IsWaitFinish": True}, tail)
                    tail = action(mut + "_Wait", "Demo_WaitFrame", {
                        "Frame": POUCH_SCREEN_FRAMES, "IsWaitFinish": True}, tail)
                    tail = action(mut + "_Open", "Demo_OpenPouchAddStockNum", {
                        "Type": pouch.screen, "IsWaitFinish": True}, tail)
                    # The screen animates the pouch's tab only when Link holds one of
                    # its items: in an empty pouch, even with its tab opened before
                    # (Demo_OpenItemCategory), it played on another page, and an
                    # empty tab shows no slot (measured). The slot comes quietly
                    # then; the tab shows with the pouch's first item. GetDemo's
                    # query (Event288-291), measured: 1 when the pouch holds fewer
                    # than Count items, 0 when it holds them.
                    tail = switch(mut + "_Held", "HasPouchItemByPouchCategory", {
                        "Category": pouch.category, "Count": 1}, nxt, tail)
                add = action(mut + "_Add", "Demo_IncreaseGameDataInt", {
                    "GameDataIntName": pouch.counter, "Value": 1, "IsWaitFinish": True}, tail)
                # Hestu's first upgrade not yet done becomes this one; all done,
                # the pouch is full-grown and nothing changes.
                check = nxt
                for number, flag in reversed(list(enumerate(pouch.flags))):
                    mark = action(mut + f"_Mark{number:02d}", "Demo_FlagON", {
                        "FlagName": flag, "IsWaitFinish": True}, add)
                    check = switch(mut + f"_Check{number:02d}", "CheckFlag", {"FlagName": flag},
                                   check, mark)
                nxt = check
            elif mutation.kind is MutationKind.MAP_OPEN:
                # As a tower's event ends (see MAP_OPEN_FRAMES); IsDownloadDemo
                # off last, should no opening have consumed it.
                mut = stem + f"_Mut{index}"
                clear = action(mut + "_Clear", "Demo_FlagOFF", {
                    "FlagName": DOWNLOAD_FLAG, "IsWaitFinish": True}, nxt)
                after = acted(mut + "_After", waiter, "Demo_WaitFrame", {
                    "IsWaitFinish": True, "Frame": AFTER_SLATE}, clear)
                idle = acted(mut + "_Idle", player, "Demo_PlayASAdapt", dict(DEMO_WAIT), after)
                away = acted(mut + "_Away", player, "Demo_PlayASAdapt", dict(SLATE_AWAY), idle)
                close = action(mut + "_Close", "Demo_CloseItemMenu", {"IsWaitFinish": True}, away)
                voiced = acted(mut + "_Voice", voice, "Demo_OpenMessageDialog",
                               {**SLATE_MESSAGE, "MessageId": MAP_MESSAGE}, close)
                wait = acted(mut + "_Wait", waiter, "Demo_WaitFrame", {
                    "IsWaitFinish": True, "Frame": MAP_OPEN_FRAMES}, voiced)
                opening = action(mut + "_Open", "Demo_StartMapOpenDemo", {
                    "IsWaitFinish": True, "IsPlayerClose": False}, wait)
                settle = acted(mut + "_Settle", waiter, "Demo_WaitFrame", {
                    "IsWaitFinish": True, "Frame": DOWNLOAD_SETTLE}, opening)
                download = action(mut + "_Download", "Demo_FlagON", {
                    "FlagName": DOWNLOAD_FLAG, "IsWaitFinish": True}, settle)
                nxt = action(mut, "Demo_FlagON", {
                    "FlagName": mutation.target, "IsWaitFinish": True}, download)
            elif mutation.kind in SENSORS:
                # See SENSOR_LINE; built from its end, as the map's opening,
                # IsDownloadDemo off last should nothing have consumed it.
                mut = stem + f"_Mut{index}"

                def wait(name, frames, then):
                    return acted(mut + name, waiter, "Demo_WaitFrame", {
                        "IsWaitFinish": True, "Frame": frames}, then)

                def flag_on(name, flag, then):
                    return action(mut + name, "Demo_FlagON", {
                        "FlagName": flag, "IsWaitFinish": True}, then)

                def line(name, message, then):
                    return acted(mut + name, voice, "Demo_OpenMessageDialog",
                                 {**SLATE_MESSAGE, "MessageId": message}, then)

                clear = action(mut + "_Clear", "Demo_FlagOFF", {
                    "FlagName": DOWNLOAD_FLAG, "IsWaitFinish": True}, nxt)
                after = wait("_After", AFTER_SLATE, clear)
                idle = acted(mut + "_Idle", player, "Demo_PlayASAdapt", dict(DEMO_WAIT), after)
                away = acted(mut + "_Away", player, "Demo_PlayASAdapt", dict(SLATE_AWAY), idle)
                close = action(mut + "_Close", "Demo_CloseItemMenu", {"IsWaitFinish": True}, away)
                if mutation.kind is MutationKind.SENSOR_POWER_UP:
                    flag = flag_on("_Flag", mutation.target, close)
                    last = line("_Upgraded", SENSOR_PLUS_LINES[1], flag)
                    tail = wait("_Last", SENSOR_PLUS_LAST, last)
                else:
                    tail = wait("_Shown", SENSOR_AFTER_ICON, close)
                    for number, start in reversed(list(enumerate(mutation.value or ()))):
                        tail = flag_on(f"_Start{number}", start, tail)
                icon = action(mut + "_Icon", "Demo_DownloadSensorMoveIcon", {"IsWaitFinish": True}, tail)
                before_icon = wait("_IconWait", SENSOR_ICON_WAIT, icon)
                if mutation.kind is MutationKind.SENSOR_POWER_UP:
                    voiced = line("_Voice", SENSOR_PLUS_LINES[0], before_icon)
                    waited = wait("_Wait", SENSOR_WAIT, voiced)
                    download = action(mut + "_Open", "Demo_ShiekSensorPlusDownload", {
                        "IsPlayerClose": False, "IsWaitFinish": True}, waited)
                else:
                    voiced = line("_Voice", SENSOR_LINE, before_icon)
                    waited = wait("_Wait", SENSOR_WAIT, voiced)
                    download = action(mut + "_Open", "Demo_DownloadShiekSensor", {
                        "IsWaitFinish": True}, waited)
                    download = wait("_Before", SENSOR_BEFORE, download)
                    download = flag_on("_Flag", mutation.target, download)
                settle = wait("_Settle", DOWNLOAD_SETTLE, download)
                nxt = action(mut, "Demo_FlagON", {
                    "FlagName": DOWNLOAD_FLAG, "IsWaitFinish": True}, settle)
            elif mutation.kind is MutationKind.INCREASE_RUPEE:
                # Not waited for: the counter's animation then runs after the
                # event instead of freezing the player.
                nxt = action(stem + f"_Mut{index}", "Demo_IncreaseRupee", {
                    "Value": int(mutation.value), "IsWaitFinish": False}, nxt)
            elif mutation.kind is MutationKind.INCREASE_MAX:
                # As Demo035_0 (Event43, Event46), the gauge left where it is.
                nxt = action(stem + f"_Mut{index}", mutation.target, {
                    "IsWaitFinish": True, "Value": int(mutation.value),
                    "IsMoveCenter": False}, nxt)
            elif mutation.kind is MutationKind.GRANT_ACTOR:
                nxt = action(stem + f"_Mut{index}",
                             "Demo_SetItemDataToPouch", {
                    "IsWaitFinish": False,
                    "TargetActorName": mutation.target}, nxt)
            elif mutation.kind is MutationKind.SET_BOOL and mutation.value is True:
                nxt = action(stem + f"_Mut{index}", "Demo_FlagON", {
                    "FlagName": mutation.target, "IsWaitFinish": True}, nxt)
            elif mutation.kind is MutationKind.SET_S32:
                nxt = action(stem + f"_Mut{index}", "Demo_SetGameDataInt", {
                    "GameDataIntName": mutation.target,
                    "Value": int(mutation.value),
                    "IsWaitFinish": True}, nxt)
            elif mutation.kind is MutationKind.GET_DEMO_ACTOR:
                nxt = subflow(stem + f"_Mut{index}", "GetDemo",
                              "GetItemByName", {
                    "CheckTargetActorName": mutation.target,
                    "IsInvalidOpenPouch": False}, nxt)
            else:
                raise ValueError(
                    f"unsupported compiled mutation: {spec.item_name}/{mutation.kind}")
        guard_on = action(stem + "_GuardON", "Demo_FlagON", {
            "FlagName": "SaveProhibition", "IsWaitFinish": True}, nxt)
        first = guard_on
        if spec.plan.capacity_actor:
            full = action(stem + "_Full", "Demo_AppearFullPouchInfo", {
                "IsWaitFinish": True,
                "PorchItemName": spec.plan.capacity_actor})
            reject = action(stem + "_Reject",
                            "Demo_IncreaseGameDataInt", {
                "GameDataIntName": REJECT_COUNTER, "Value": 1,
                "IsWaitFinish": True}, full)
            first = switch(stem + "_Capacity", "CheckAddPorchItem", {
                "Count": 1, "PorchItemName": spec.plan.capacity_actor},
                guard_on, reject)
        entry = EntryPoint(spec.entry_name)
        entry.main_event = make_rindex(first)
        chart.entry_points.append(entry)

    result = write_flow(flow)
    after = graph_snapshot(read_flow(result))
    for name, node in before["events"].items():
        if after["events"].get(name) != node:
            raise ValueError(f"existing event changed: {name}")
    if after["entry_points"][:len(before["entry_points"])] != before["entry_points"]:
        raise ValueError("existing entry points changed")
    return result, [
        f"append {len(specs)} guarded native delivery entries",
        f"leave {len(unsupported)} unsupported item families out of the flow",
        "use vanilla GetDemo<GetItemByName> for pouch items, vessels and rupees",
        "champions: vanilla pouch/create-equip/get-window/get-flag",
        "capacity rejection increments a volatile result counter without cursor commit",
        "capacity preflight only for actor grants; cursor commit before guard release",
    ]


def patch_delivery_event_info(data: bytes,
                              entries: list[NativeDeliveryEntry], *,
                              extra_entries=()) -> tuple[bytes, list[str]]:
    """Register entries and declare every external flow they can reach."""
    info = oead.byml.from_binary(unpack(data))
    donor_key = f"{FLOW_NAME}<APDisplayStandalone>"
    if donor_key not in info:
        donor_key = f"{FLOW_NAME}<{FLOW_NAME}>"
    donor = info[donor_key]
    fields = ("demo_event", "is_timeline", "mode", "slink_user",
              "special_actor_name")
    missing = [field for field in fields if field not in donor]
    if missing:
        raise ValueError(f"incomplete EventInfo donor: {missing}")
    added = []
    dependencies = 0
    named_entries = [(spec.entry_name, spec) for spec in entries]
    named_entries.extend((str(name), None) for name in extra_entries)
    for entry_name, spec in sorted(named_entries, key=lambda pair: pair[0]):
        quiet = spec is not None and host_of(spec) == QUIET_FLOW
        key = f"{QUIET_FLOW if quiet else FLOW_NAME}<{entry_name}>"
        if key in info:
            raise ValueError(f"delivery EventInfo already present: {key}")
        if quiet:
            # Silent: registered as the game's background events, which
            # do not pause it (QUIET_EVENT_INFO).
            info[key] = oead.byml.Hash(QUIET_EVENT_INFO)
            added.append(key)
            continue
        if spec is not None and spec.plan.host:
            # The demo that calls the trap's cutscene, as the campfire rest calls
            # Demo011_0: its EventInfo declares the cutscene and its movies as
            # children (botw_patch/traps.py, DEMO_HOST_INFO).
            from .traps import demo_host_info
            info[key] = demo_host_info(info)
            added.append(key)
            continue
        metadata = oead.byml.Hash({field: copy.deepcopy(donor[field])
                                   for field in fields})
        if (spec is not None and not spec.quiet and any(
                mutation.kind in (MutationKind.GET_DEMO_ACTOR, MutationKind.CHAMPION_ACTOR,
                                  MutationKind.GET_DEMO_BUNDLE, MutationKind.COOK)
                for mutation in spec.plan.mutations)):
            metadata["subfile"] = oead.byml.Array([
                oead.byml.Hash({"file": "GetDemo.bfevfl"})])
            dependencies += 1
        info[key] = metadata
        added.append(key)
    raw = oead.byml.to_binary(info, big_endian=True)
    return bytes(oead.yaz0.compress(raw)), [
        f"register {len(added)} native delivery entries in EventInfo",
        f"declare GetDemo.bfevfl on {dependencies} vessel entries"]
