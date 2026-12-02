"""Load and validate the AP item -> BOTW action map."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ITEMS_JSON = ROOT / "botw_world" / "data" / "items.json"
MAP_JSON = ROOT / "data" / "item_map.json"
# The traps the client plays itself (native_trap), by effect name.
NATIVE_EFFECTS = {"cucco_swarm", "downpour", "paranoia", "yiga_ambush", "freeze", "fire", "lightning"}
# A rune's "+", by its download type: the Slate's line once Purah has upgraded
# it (Demo032_0 Event262, Event263): Remote Bomb, Stasis.
POWER_UP_LINES = {0: "DemoMsg/Demo032_0:Demo032_0_Text020",
                  2: "DemoMsg/Demo032_0:Demo032_0_Text019"}


TRIFORCE_PIECE = "Triforce Piece"


def triforce_line(count: int, slot_data: dict) -> str | None:
    """The window's count of a Triforce Piece: "37 of 100", of the most the
    goal or the sanctum asks."""
    asked = max(int(slot_data.get("goal_triforce_pieces", 0)) if int(slot_data.get("goal", 0)) == 3 else 0,
                int(slot_data.get("sanctum_triforce_pieces", 0)))
    return f"{count} of {asked}" if asked else None


class ItemMapError(RuntimeError):
    pass


def load_item_map(path: Path = MAP_JSON) -> dict[str, dict]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    entries = raw.get("items", [])
    # A renamed item keeps its former names: a seed generated before still
    # names it so (the names come from the seed's DataPackage).
    entries = entries + [{**entry, "name": former} for entry in entries
                         for former in entry.get("former_names", ())]
    names = [entry.get("name") for entry in entries]
    duplicates = [name for name, count in Counter(names).items() if count > 1]
    if duplicates:
        raise ItemMapError(f"duplicate items in the item map: {duplicates}")
    return {entry["name"]: entry for entry in entries}


def validate_item_map(items_path: Path = ITEMS_JSON,
                      map_path: Path = MAP_JSON) -> tuple[int, int]:
    mapping = load_item_map(map_path)
    # The world's filler (generated to fill the pool) is mapped but not listed.
    fillers = {name for name, entry in mapping.items() if entry.get("generated_filler")}
    expected = {entry["name"] for entry in json.loads(
        items_path.read_text(encoding="utf-8"))} - fillers
    mapped = set(mapping) - fillers
    missing = sorted(expected - mapped)
    extra = sorted(mapped - expected)
    if missing or extra:
        raise ItemMapError(f"incomplete item map: missing={missing}, extra={extra}")

    # A pickup twin only for a filler: the client takes it for a filler
    # received again (runtime._repeat_filler).
    world = {entry["name"]: entry for entry in json.loads(items_path.read_text(encoding="utf-8"))}
    useful = sorted(name for name, entry in mapping.items() if entry.get("pickup") and (
        world.get(name, {}).get("progression") or world.get(name, {}).get("useful")))
    if useful:
        raise ItemMapError(f"pickup notification for an item that is not a filler: {useful}")

    allowed = {"actors", "progressive_actors", "staged", "flags", "rune", "counter",
               "counter_at_least", "getdemo_actor", "champion_actor", "champion_upgrade",
               "manual_prompt", "trap",
               "native_trap", "arrows", "cook", "pouch_slot", "horse", "map", "sensor",
               "regional_rune", "rune_upgrade"}
    from .gamedata_table import load
    gamedata = load()
    flag_types = {flag_name: kind for kind, flag_name in gamedata.values()}
    for name, entry, delivery in _deliveries(mapping):
        kind = delivery.get("kind")
        if kind not in allowed:
            raise ItemMapError(f"{name}: invalid delivery.kind")
        if not entry.get("display_actor"):
            raise ItemMapError(f"{name}: display_actor missing")
        actors = delivery.get("actors", [])
        if kind in ("getdemo_actor", "champion_actor", "arrows"):
            actors = [delivery.get("actor")]
        if kind == "champion_upgrade":
            actors = [delivery.get("actor"), delivery.get("base")]
            race = str(delivery.get("base", "")).removeprefix("Obj_HeroSoul_")
            if race not in ("Rito", "Goron", "Gerudo", "Zora") or actors[0] != f"Obj_DLC_HeroSoul_{race}":
                raise ItemMapError(f"{name}: a champion upgrade is Obj_DLC_HeroSoul_X over Obj_HeroSoul_X")
        if kind == "horse":
            actors = [delivery.get(key) for key in ("actor", "mane", "saddle", "reins")]
            if not all(actors):
                raise ItemMapError(f"{name}: a horse needs its actor, mane, saddle and reins")
        if kind == "cook":
            actors = list(delivery.get("ingredients", []))
            if not 1 <= len(actors) <= 5 or not all(actors):
                raise ItemMapError(f"{name}: a dish takes 1 to 5 ingredients")
        if kind in ("actors", "progressive_actors") and not actors:
            raise ItemMapError(f"{name}: no actor")
        if kind in ("getdemo_actor", "champion_actor", "arrows") and not actors[0]:
            raise ItemMapError(f"{name}: GetDemo actor missing")
        if kind == "champion_actor" and actors[0] not in {
                'Obj_HeroSoul_Rito', 'Obj_HeroSoul_Goron',
                'Obj_HeroSoul_Gerudo', 'Obj_HeroSoul_Zora'}:
            raise ItemMapError(f"{name}: unknown base champion actor")
        for actor in [entry["display_actor"], *actors]:
            try:
                actor.encode("ascii")
            except UnicodeEncodeError as exc:
                raise ItemMapError(f"{name}: non-ASCII actor: {actor}") from exc
        if kind == "flags":
            writes = delivery.get("writes", [])
            if not writes:
                raise ItemMapError(f"{name}: no flag write")
            for flag, _ in writes:
                if flag_types.get(flag) != "bool":
                    raise ItemMapError(f"{name}: unknown bool flag: {flag}")
        elif kind == "rune":
            flag = delivery.get("flag")
            equip_type = delivery.get("equip_type", 0)
            if flag_types.get(flag) != "bool":
                raise ItemMapError(f"{name}: unknown rune flag: {flag}")
            if not isinstance(equip_type, int) or equip_type < 0:
                raise ItemMapError(f"{name}: invalid rune equip type")
            # The terminal's Demo_OpenItemDownloadDemo ItemType (Demo003_0
            # Item01..04: Remote Bomb 0, Magnesis 1, Stasis 2, Cryonis 3; the
            # Master Cycle Zero's 5, Demo645_0 Event63).
            if delivery.get("download_type") not in (0, 1, 2, 3, 5):
                raise ItemMapError(f"{name}: invalid rune download type")
            # Its "+" (Purah's upgrade, Demo032_0): the screen of the upgrade,
            # Remote Bomb's or Stasis' only (the Sensor's "+" has its own).
            if delivery.get("power_up") and delivery.get("download_type") not in POWER_UP_LINES:
                raise ItemMapError(f"{name}: no upgrade screen for this rune")
            # Without an equip type, the rune selected when none is in hand.
            from .rune_selection import RUNE_TYPES
            if "equip_type" not in delivery and delivery.get("select_if_none") not in RUNE_TYPES:
                raise ItemMapError(f"{name}: a rune without equip_type needs select_if_none")
            if flag_types.get("PlayerEquipItemType") != "s32":
                raise ItemMapError("PlayerEquipItemType missing from the s32 GameData")
        elif kind == "sensor":
            # The Sheikah Sensor (Demo004_0) or its "+" (Demo032_0): its flag,
            # and the flags that start it, set before the menu closes.
            for flag in (delivery.get("flag"), *delivery.get("start", ())):
                if flag_types.get(flag) != "bool":
                    raise ItemMapError(f"{name}: unknown sensor flag: {flag}")
            if delivery.get("power_up") and delivery.get("start"):
                raise ItemMapError(f"{name}: the Sensor's upgrade starts nothing")
        elif kind == "map":
            # A tower's map: the flag the game's map reads to show its area.
            flag = delivery.get("flag", "")
            if not flag.startswith("MapTower_") or flag_types.get(flag) != "bool":
                raise ItemMapError(f"{name}: a map needs its tower's MapTower_NN flag")
        elif kind == "trap":
            if not str(delivery.get("entry", "")).startswith("APTrap") or not delivery.get("text"):
                raise ItemMapError(f"{name}: a trap needs an APTrap entry and a text")
            if delivery.get("host") not in (None, "Demo007_1"):
                raise ItemMapError(f"{name}: a trap is hosted in OperationGuide or Demo007_1")
        elif kind == "pouch_slot":
            from .delivery_plan import POUCHES
            pouch = POUCHES.get(delivery.get("pouch"))
            if pouch is None:
                raise ItemMapError(f"{name}: unknown pouch")
            if flag_types.get(pouch.counter) != "s32" or any(
                    flag_types.get(flag) != "bool" for flag in pouch.flags):
                raise ItemMapError(f"{name}: unknown pouch counter or Hestu flag")
        elif kind == "native_trap":
            if delivery.get("effect") not in NATIVE_EFFECTS or not delivery.get("text"):
                raise ItemMapError(f"{name}: a native trap needs a known effect and a text")
        elif kind in ("regional_rune", "rune_upgrade"):
            # regional_runes: a rune that works in one region, or Purah's upgrade of
            # one (botw_world REGIONAL_RUNES, RUNE_UPGRADES), named after the rune's
            # own item. No seed asks for them yet: the world gives them client schema 24.
            rune = mapping.get(delivery.get("rune"), {}).get("delivery", {})
            staged = rune.get("kind") == "staged"
            if not (staged or kind == "regional_rune" and rune.get("kind") == "rune"):
                raise ItemMapError(f"{name}: not a rune of the item map: {delivery.get('rune')}")
            if kind == "regional_rune" and not delivery.get("region"):
                raise ItemMapError(f"{name}: a regional rune needs its region")
        elif kind in ("counter", "counter_at_least"):
            flag = delivery.get("flag")
            if flag_types.get(flag) != delivery.get("type"):
                raise ItemMapError(f"{name}: unknown counter or type: {flag}")
    return len(expected), len(mapping) - len(expected)


def _deliveries(mapping: dict[str, dict]):
    """(name, entry, delivery) of each item, once per stage of a staged item."""
    for name, entry in mapping.items():
        delivery = entry.get("delivery", {})
        if delivery.get("kind") != "staged":
            yield name, entry, delivery
            continue
        stages = delivery.get("stages")
        if not isinstance(stages, list) or len(stages) < 2 or any(
                not isinstance(stage, dict) or stage.get("kind") == "staged" for stage in stages):
            raise ItemMapError(f"{name}: a staged item needs two stages or more, none staged")
        for stage in stages:
            yield name, entry, stage


def stage_delivery(entry: dict, received_before: int) -> dict:
    """The delivery of an item's next copy: a staged item's stage (its first
    copy the first stage, whichever copy it is; copies past the last give the
    last again), any other item's own."""
    delivery = entry["delivery"]
    if delivery["kind"] != "staged":
        return delivery
    stages = delivery["stages"]
    return stages[min(max(received_before, 0), len(stages) - 1)]


def stage_count(entry: dict) -> int | None:
    """The stages of a staged item; None for any other."""
    delivery = entry["delivery"]
    return len(delivery["stages"]) if delivery["kind"] == "staged" else None


def delivery_key(mapping: dict[str, dict], item_name: str) -> str:
    """The name a received item is counted under for its delivery: a regional rune
    (regional_runes) under its rune's own item, every region together, so that only
    its first copy gives the rune; any other item under its own name."""
    delivery = mapping.get(item_name, {}).get("delivery", {})
    return delivery["rune"] if delivery.get("kind") == "regional_rune" else item_name


def progressive_index(item_name: str, received_before: int, size: int) -> int:
    """Select the next piece; duplicate overflow is idempotently capped."""
    if item_name not in load_item_map():
        raise ItemMapError(f"unknown item: {item_name}")
    return min(max(received_before, 0), size - 1)
