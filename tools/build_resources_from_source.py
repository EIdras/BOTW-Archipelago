"""Rebuild all play resources from the verified Wii U update and project sources.

The result is a resource component, not an installable pack: it still needs
the matching native component and seed identity. Historical candidates are
comparison oracles only, never build inputs.
"""
from __future__ import annotations

import argparse
from importlib.metadata import version
import io
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:] = [str(ROOT)] + [p for p in sys.path if Path(p).resolve() != ROOT / "tools"]

import oead
import rstb

from botw_patch.build import RECIPES, SOURCE_HASHES
from botw_patch.delivery_flow import (
    BIND_ENTRY, QUIET_FLOW, compile_native_entries, delivery_catalog, patch_delivery_event_info,
    patch_delivery_flow, patch_session_binding)
from botw_client import regions
from botw_patch.game_files import GameFiles
from botw_patch.resources import digest, unpack, vanilla_digest
from tools.build_resource_base_from_source import INPUT_HASHES, generate_presentation, patch_stage
from tools.build_autonomous_eventflow import restore_campfire_cancel
from tools.build_game_data_mod import modify_gamedata_flags
from tools import build_plateau_sensor_candidate as sensor
from tools import build_master_sword_candidate as sword
from botw_patch import (ballad_ends, beast_heart, bike_anywhere, camera_sensor, chests, cutscene_skip, death_link,
                        downpour, ganon_gate, gerudo_outfit, goron_armor, horses, hud_layout, loading_icon,
                        pedestal, purah_upgrades, regional_runes, rune_stamps, statue_checks, traps, triforce_aura,
                        triforce_piece)
from botw_patch.ap_quest import INPUT_HASHES as STATUS_INPUTS

TITLE = "Pack/TitleBG.pack"
BOOTUP = "Pack/Bootup.pack"
MEMBER_FLOW = "Demo007_1"
MEMBER = f"EventFlow/{MEMBER_FLOW}.bfevfl"
QUIET_MEMBER = f"EventFlow/{QUIET_FLOW}.bfevfl"
TABLE = "System/Resource/ResourceSizeTable.product.srsizetable"
# Keep the allocation used by the played pack, including the margin retained
# when its locomotion aid was removed. This is an explicit tested floor, not
# a claim that serialized size predicts all runtime parser allocations.
MINIMUM_ALLOCATIONS = {"Pack/TitleBG.pack": 86590304}
REWARD_PACKS = {
    "Event/ClearRemains.sbeventpack": "875b181bf68954442bf82f9087aeb6c23adcb59fd2dec4cff9a7853fa255f43c",
    "Event/Demo003_0.sbeventpack": "16ecca5f88d21a120a87dad5fc8ee9c0ddc7fe58ef66b82027f44144054746bd",
    "Event/Demo033_0.sbeventpack": "a7812b878782907322e9860f5d2f5a01af49e44957b236070492e1cdc8927c7e",
    "Event/FindDungeon.sbeventpack": "7a29348697eb73e8c17c2e2b9152afd9f271d608655658371cc79c2938ef06ab",
    "Event/Npc_DungeonPriest001.sbeventpack": "0d3015c2a8b23b2a1c6668cf4c534632d32bc20eb1af5f0dd15006594553bf75",
    "Event/Demo344_0.sbeventpack": "95269f3867b4d3b85826d188958069f1ffee453a5a9850446c75fc971b5bf841",
    "Event/Water_Relic.sbeventpack": "1175e0ec31235025dc8734cfb9a51b9a99da33dad9af1f516bf7873fcf392eb4",
    "Event/SanrokuMini_Lizard.sbeventpack": "9f0348baa67d638ae3a542d82fb22054cacf3d0cf2ad4e95383d269d203bddcf",
    "Event/FironeMini_TerribleThunder.sbeventpack": "485b1caaab87ed94197deccfc4f1375819ba995e9111e4eac54b15fcce898613",
    "Event/RinelSearch.sbeventpack": "fe4ecbafd72d86d660d784eec3dede11e185c48e1e66971349fbdc33c26c8b6e",
}
# The English texts, for the names of what can kill Link (DeathLink); the
# same version as the Archipelago quest's (botw_patch/ap_quest.py).
DEATH_LINK_MESSAGES = {death_link.MESSAGES: STATUS_INPUTS[death_link.MESSAGES]}
UPDATE_HASHES = {
    **INPUT_HASHES, **REWARD_PACKS, sensor.PACK: sensor.EXPECTED_SOURCE_SHA,
    **DEATH_LINK_MESSAGES,
    **sword.PACKS,
    **gerudo_outfit.PACKS, **gerudo_outfit.text_inputs(),
    **goron_armor.PACKS,
    **camera_sensor.PACKS,
    **purah_upgrades.PACKS,
    **ganon_gate.PACKS,
    **ballad_ends.PACKS,
    **triforce_piece.PACKS,
}
# What a pack of another version than the European one is also built from.
REGION_SOURCES = ("botw_client/regions.py", "data/region_hashes.json")
SOURCE_FILES = (
    "tools/build_resources_from_source.py", "tools/build_resource_base_from_source.py",
    "tools/build_game_data_mod.py", "tools/build_delivery_control.py",
    "tools/build_ui_close_trace.py", "tools/build_ui_lifecycle.py",
    "tools/build_eventflow_alias.py", "tools/build_autonomous_eventflow.py",
    "tools/build_owned_presentation.py", "tools/build_plateau_sensor_candidate.py",
    "tools/build_master_sword_candidate.py", "botw_patch/build.py",
    "botw_patch/resources.py", "botw_patch/events.py", "botw_patch/delivery_flow.py",
    "botw_patch/ledger_experiment.py", "botw_client/delivery_plan.py",
    "botw_client/items.py", "data/item_map.json", "assets/wiiu/Item_AP.sbitemico",
    "botw_patch/hud_layout.py", "tools/bitemico.py", "botw_patch/death_link.py",
    "botw_patch/loading_icon.py", "botw_patch/traps.py", "botw_patch/melee_weapons.py",
    "botw_patch/horses.py", "botw_patch/downpour.py", "botw_patch/game_files.py",
    *gerudo_outfit.SOURCE_FILES, *ganon_gate.SOURCE_FILES, *beast_heart.SOURCE_FILES,
    *goron_armor.SOURCE_FILES, *pedestal.SOURCE_FILES, *camera_sensor.SOURCE_FILES,
    *purah_upgrades.SOURCE_FILES, *ballad_ends.SOURCE_FILES, *triforce_piece.SOURCE_FILES,
    *triforce_aura.SOURCE_FILES,
)


def pack_path(name: str) -> str:
    """Where a built resource goes in a pack: DLC files (aoc/0010/...) at the
    root, as Cemu reads a graphic pack's aoc folder; the rest in content/."""
    return name if name.startswith("aoc/") else "content/" + name


def game_files(content, aoc: Path | None = None) -> GameFiles:
    """The game's files of `content`: itself (botw_patch/game_files.py), or
    the update folder it names, with the DLC `aoc` (by default the one next to it)."""
    if isinstance(content, GameFiles):
        return content
    content = Path(content).resolve()
    return GameFiles(content, aoc if aoc is not None else default_aoc(content))


def default_aoc(content: Path) -> Path | None:
    """The DLC content next to the update's (title/0005000c/<id>/content/0010)."""
    aoc = content.parents[2] / "0005000c" / content.parents[0].name / "content" / "0010"
    return aoc if aoc.is_dir() else None


def encode(data) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def tower_maps(status: dict | None) -> bool:
    """The slot's maps are items (the world's tower_maps, items or region_keys)."""
    return bool(status and status.get("slot_data", {}).get("tower_maps"))


def stage_names(shops: list | None = None, status: dict | None = None) -> list[str]:
    """What generate() goes through, in order, as its `progress` names it."""
    return ["checking the game's files", "the item deliveries", "the rewards and gifts",
            "DeathLink, traps and the HUD", *(["the shops"] if shops else []),
            *(["the Archipelago quest"] if status else []), *(["the region maps"] if tower_maps(status) else []),
            *(["the Master Cycle Zero"] if bike_anywhere.enabled(status) else []),
            *(["the cutscenes"] if cutscene_skip.enabled(status) else []),
            *(["the Goddess Statues"] if statue_checks.enabled(status) else []),
            *(["the chests"] if chests.enabled(status) else []),
            *(["the Triforce Piece"] if triforce_piece.enabled(status) else []),
            *(["the runes' map icons"] if regional_runes.enabled(status) else []), "the texts"]


def generate(content, binding_token: int, shops: list | None = None,
             status: dict | None = None, aoc: Path | None = None, progress=None
             ) -> tuple[dict[str, bytes], dict, list[dict]]:
    """content: the update folder, or the game's files (game_files()): what a
    graphic pack replaces is built on, but for the event flows rewritten here
    (botw_patch/game_files.py, ModConflict).
    shops: botw_patch.shops.ShopPlacement list of the seed (none: no shop stage).
    status: the slot manifest, for the Archipelago quest (none: no quest).
    progress: called with the name of each stage (stage_names()) as it starts."""
    game = game_files(content, aoc)
    with game.active():
        return _generate(game, binding_token, shops, status, progress)


def shrine_chests_built(status: dict | None) -> bool:
    """The slot asks for shrine_chest_items and the base game is a folder the shared
    shrines can be built from (a .wua or .wud is not read)."""
    if not chests.shrines_asked(status):
        return False
    from tools import cemu_profile
    return cemu_profile.base_content() is not None


def _generate(game: GameFiles, binding_token: int, shops: list | None, status: dict | None, progress
              ) -> tuple[dict[str, bytes], dict, list[dict]]:
    if type(binding_token) is not int or not 0 < binding_token <= 0x7FFFFFFF:
        raise ValueError("binding token must be a positive signed s32")
    names = iter(stage_names(shops, status))

    def stage():
        if progress is not None:
            progress(next(names))
    # Verify every consumed update archive before constructing any output.
    stage()
    inputs = {}
    region = regions.of_content(game.content)
    unexpected = []
    for name, expected in regions.inputs(UPDATE_HASHES, game.content).items():
        # The update's own copy is checked; a graphic pack may replace it.
        try:
            own = game.original(name)
        except FileNotFoundError:
            own = None
        if own is None or vanilla_digest(own) != expected:
            unexpected.append(name if own is not None else f"{name} (missing)")
            continue
        inputs[name] = game.read(name)
    if unexpected:
        raise ValueError(
            f"unexpected Wii U update resource: {', '.join(unexpected)}. These files of the update v208 "
            f"({region.name} version, {game.content}) are not the game's own: a mod copied into the game's files "
            "changes them. Reinstall the update in Cemu from your console, then delete the launcher's "
            "profile (the cemu-validation folder of BOTW Archipelago's data) so that it copies it again.")
    stage()
    files, changes = generate_presentation(game, "owned_marker")
    # The flows lent to the delivery entries: the update's own, whatever replaces them.
    title_raw = unpack(game.original(TITLE))
    title = oead.Sarc(title_raw)
    def donor(name):
        return bytes(title.get_file(f"EventFlow/{name}.bfevfl").data)
    # regional_runes: their items' entries, only in the packs of a seed with the option.
    regional = regional_runes.enabled(status)
    specs, _unsupported = compile_native_entries(regional_runes=regional)
    catalog = delivery_catalog(binding_token=binding_token, regional_runes=regional)

    donors = (donor("OperationGuide"), donor("Demo002_0"), donor("GetDemo"),
              donor("GetDemo"), donor("Demo017_0"))

    def delivery(raw):
        raw, cancel_edits = restore_campfire_cancel(raw)
        raw, trap_edits = traps.add_entries(raw, MEMBER_FLOW)
        result, edits = patch_delivery_flow(raw, *donors, regional_runes=regional)
        result, binding_edits = patch_session_binding(result, binding_token)
        return result, cancel_edits + trap_edits + edits + binding_edits

    def quiet_delivery(raw):
        # The silent twins, in their own flowchart (see QUIET_FLOW), and the
        # traps: their entries first, which their delivery entries call.
        raw, trap_edits = traps.add_entries(raw)
        result, edits = patch_delivery_flow(raw, *donors, quiet=True, regional_runes=regional)
        return result, trap_edits + edits

    def event_info(raw):
        result, edits = patch_delivery_event_info(raw, specs, extra_entries=(BIND_ENTRY,))
        result, trap_edits = traps.add_event_info(result)
        return result, edits + trap_edits

    files, edits = patch_stage(files, TITLE, {MEMBER: delivery, QUIET_MEMBER: quiet_delivery},
                               extra_archive=(BOOTUP, {
        "Event/EventInfo.product.sbyml": event_info,
        "GameData/gamedata.ssarc": lambda raw: (
            modify_gamedata_flags(raw, ("APDeliveryRejectCounter",), is_save=False),
            ["register volatile APDeliveryRejectCounter"]),
    }))
    changes.extend(edits)

    # Search by member identity, as in the original resource compiler. Reject
    # unexpected copies instead of silently leaving a source reward active.
    stage()
    found, packs = set(), set()
    for name in game.names("Event", "*.sbeventpack"):
        raw = inputs.get(name)
        if raw is None:
            raw = game.read(name)
        archive = oead.Sarc(unpack(raw))
        transforms = {}
        for member in archive.get_files():
            flow = Path(member.name).stem
            if flow not in RECIPES or member.name != f"EventFlow/{flow}.bfevfl":
                continue
            if name not in REWARD_PACKS or vanilla_digest(bytes(member.data)) != SOURCE_HASHES[flow]:
                pack = game.provider(name)
                if pack is not None:
                    raise game.conflict(pack, name, member.name)
                raise ValueError(f"unexpected source reward copy: {name}/{member.name}")
            transforms[member.name] = RECIPES[flow]
            found.add(flow)
        if transforms:
            files[name] = raw
            files, edits = patch_stage(files, name, transforms)
            changes.extend(edits)
            packs.add(name)
    if found != set(RECIPES) or packs != set(REWARD_PACKS):
        raise ValueError("incomplete source reward coverage")

    stages = [(sensor.PACK, {sensor.FLOW: sensor.transform})]
    stages += [(name, {sword.FLOW: sword.transform}) for name in sword.PACKS]
    # The Gerudo outfit is an item (botw_patch/gerudo_outfit.py): Vilia no longer sells it.
    stages += [(name, {member: gerudo_outfit.transform_for(member) for member in members})
               for name, members in gerudo_outfit.STAGES.items()]
    # So is the Flamebreaker set (botw_patch/goron_armor.py): Goron City's armor shop is sold out.
    stages += [(goron_armor.PACK, {goron_armor.FLOW: goron_armor.transform})]
    # And the Sheikah Sensor (botw_patch/camera_sensor.py): the camera's restoration no longer gives it.
    stages += [(camera_sensor.PACK, {camera_sensor.FLOW: camera_sensor.transform})]
    # Purah's rune upgrades are locations (botw_patch/purah_upgrades.py), in each copy of her flow.
    stages += [(name, {purah_upgrades.FLOW: purah_upgrades.transform}) for name in purah_upgrades.PACKS]
    # And the ends of the Champions' Ballad (botw_patch/ballad_ends.py): the "+" of a
    # champion power is an item too.
    stages += [(ballad_ends.pack(name), {ballad_ends.member(name): ballad_ends.transform_for(name)})
               for name in ballad_ends.FLOWS]
    # The sanctum stays sealed until the seed's requirements are met (botw_patch/ganon_gate.py).
    stages += [(ganon_gate.PACK, {ganon_gate.FLOW: ganon_gate.transform})]
    for name, transforms in stages:
        files[name] = inputs[name]
        files, edits = patch_stage(files, name, transforms)
        changes.extend(edits)
    # The Divine Beasts' hearts, picked up without the game's get window
    # (botw_patch/beast_heart.py).
    files, edits = patch_stage(files, TITLE, {beast_heart.FLOW: beast_heart.transform})
    changes.extend(edits)
    stage()
    # DeathLink (botw_patch/death_link.py): in every pack, requested only when
    # the seed has DeathLink on.
    files, edits = patch_stage(files, TITLE, {QUIET_MEMBER: death_link.add_entry},
                               extra_archive=(BOOTUP, {death_link.EVENT_INFO: death_link.add_event_info,
                                                       death_link.GAMEDATA: death_link.add_flag}))
    changes.extend(edits)
    # The Master Sword's pedestal closed when its sword was taken without the
    # pull (botw_patch/pedestal.py): requested by the client.
    files, edits = patch_stage(files, TITLE, {QUIET_MEMBER: pedestal.add_entry},
                               extra_archive=(BOOTUP, {pedestal.EVENT_INFO: pedestal.add_event_info}))
    changes.extend(edits)
    files, edits = patch_stage(files, BOOTUP, {ganon_gate.GAMEDATA: ganon_gate.add_flags})
    changes.extend(edits)
    files, edits = patch_stage(files, BOOTUP, {purah_upgrades.GAMEDATA: purah_upgrades.add_flags,
                                               purah_upgrades.SAVEFORMAT: purah_upgrades.add_save_format})
    changes.extend(edits)
    # The Downpour trap's mark (botw_patch/downpour.py): down again, a save was
    # loaded, and the client ends the downpour.
    files, edits = patch_stage(files, BOOTUP, {downpour.GAMEDATA: downpour.add_flag})
    changes.extend(edits)
    catalog["downpour"] = {"flag": downpour.FLAG}
    catalog["ganon_gate"] = {"open": ganon_gate.OPEN, "refused": ganon_gate.REFUSED}
    catalog["pedestal"] = {"entry": pedestal.ENTRY, "flow": pedestal.FLOW_NAME, "flags": list(pedestal.FLAGS)}
    # The killers' names go into English sentences (botw_client/death_cause.py):
    # a version without English texts (the Japanese one) names none.
    catalog["death_link"] = {"entry": death_link.ENTRY, "flow": death_link.FLOW_NAME,
                             "flag": death_link.FLAG, "armed": death_link.ARMED,
                             "skipped": death_link.SKIPPED,
                             "attackers": death_link.attacker_names(
                                 inputs[f"Pack/Bootup_{region.main}.pack"], region.main)
                             if region.main.endswith("en") else {}}
    # The names a stable gives the horses AP delivers, in every language
    # (botw_patch/horses.py): the client writes the one of the game's.
    catalog["horses"] = horses.names(game)
    # The AP connection indicator of the HUD (botw_patch/hud_layout.py) and
    # the AP icon of the loading screen (botw_patch/loading_icon.py).
    icon = (ROOT / "assets/wiiu/Item_AP.sbitemico").read_bytes()

    def indicator(raw):
        out, detail = hud_layout.patch_archive(unpack(raw), icon)
        out, loading = loading_icon.patch_archive(out, icon)
        return (bytes(oead.yaz0.compress(out)) if raw[:4] == b"Yaz0" else out), [detail, loading]

    files, edits = patch_stage(files, BOOTUP, {hud_layout.ARCHIVE: indicator})
    changes.extend(edits)
    if shops:
        stage()
        from botw_patch import shops as shop_stage
        files, edits = shop_stage.generate(files, game, shops,
                                           aoc=game if game.aoc is not None else None)
        changes.extend(edits)
    if status:
        stage()
        # The Archipelago quest of the Adventure Log (botw_patch/ap_quest.py).
        from botw_patch import ap_quest
        files, edits = ap_quest.generate(files, game, status)
        changes.extend(edits)
        catalog["quest"] = {"start": ap_quest.START, "finish": ap_quest.FINISH}
    if tower_maps(status):
        stage()
        # The maps are items: the towers keep their own flag (botw_patch/tower_maps.py).
        from botw_patch import tower_maps as tower_stage
        files, edits = tower_stage.generate(files, game)
        changes.extend(edits)
    if bike_anywhere.enabled(status):
        stage()
        # The cycle through the horse-only walls (botw_patch/bike_anywhere.py).
        files, edits = bike_anywhere.generate(files, game)
        changes.extend(edits)
    if cutscene_skip.enabled(status):
        stage()
        # The flow-played cutscenes made cancellable (botw_patch/cutscene_skip.py).
        files, edits = cutscene_skip.generate(files, game)
        changes.extend(edits)
    if statue_checks.enabled(status):
        stage()
        # The statues' trades are locations: they give nothing more (botw_patch/statue_checks.py).
        files, edits = statue_checks.generate(files, game)
        changes.extend(edits)
    if chests.enabled(status):
        stage()
        # Every chest of the field and of the Divine Beasts holds the Archipelago
        # item its location sends, under its name (botw_patch/chests.py), on the
        # map units the towers and stalls already changed.
        # With shrine_chest_items, the shrines' chests too, once the shared shrines can be
        # built from the base game (botw_patch/shrine_chests.py); else they keep their treasure.
        # With master_mode, the Master Mode chests too.
        shrines, master = shrine_chests_built(status), chests.master_asked(status)
        files, edits = chests.generate(files, game, names=chests.placed_names(status, shrines, master),
                                       shrines=shrines, master=master, seed_chests=chests.located(status))
        changes.extend(edits)
        # The chests numbered within `held` hold their item: the shrines' keep their treasure,
        # but with `shrines`, which the session then loads (tools/play_session.py).
        catalog["chests"] = {"flow": chests.QUIET_FLOW, "entry_prefix": chests.ENTRY + "_",
                             "id_base": chests.CHEST_ID_BASE,
                             "held": [list(held) for held in chests.held(shrines, master)]}
        if shrines:
            catalog["chests"]["shrines"] = True
    if triforce_piece.enabled(status):
        stage()
        # The Triforce Piece, a key item that stacks as the Spirit Orbs (botw_patch/triforce_piece.py).
        files, edits = triforce_piece.generate(files, game)
        changes.extend(edits)
        # Its animated icon, the part the native patch shows (botw_patch/triforce_aura.py),
        # unless a graphic pack changed what it is made of: the native patch then leaves it out too.
        skipped = triforce_aura.unusable(game)
        if skipped is None:
            def aura(raw):
                out, detail = triforce_aura.patch_archive(unpack(raw), triforce_aura.ICON.read_bytes())
                return (bytes(oead.yaz0.compress(out)) if raw[:4] == b"Yaz0" else out), [detail]

            files, edits = patch_stage(files, BOOTUP, {triforce_aura.ARCHIVE: aura})
            changes.extend(edits)
        else:
            changes.append({"triforce_aura": "left out, the plain icon", "reason": skipped})
    if regional_runes.enabled(status):
        stage()
        # The regional runes' map icons, drawn by the native patch (botw_patch/rune_stamps.py), unless
        # a graphic pack changed what they are made of: the native patch then leaves them out too.
        skipped = rune_stamps.unusable(game)
        if skipped is None:
            def stamps(raw):
                out, detail = rune_stamps.patch_archive(unpack(raw), rune_stamps.icons(game))
                return (bytes(oead.yaz0.compress(out)) if raw[:4] == b"Yaz0" else out), [detail]

            files, edits = patch_stage(files, BOOTUP, {rune_stamps.ARCHIVE: stamps})
            changes.extend(edits)
        else:
            changes.append({"rune_stamps": "left out, no map icons", "reason": skipped})
    stage()
    # Vilia's lines at the price she now asks (botw_patch/gerudo_outfit.py).
    files, edits = gerudo_outfit.generate_texts(files, game)
    changes.extend(edits)
    # The sealed sanctum's line (botw_patch/ganon_gate.py).
    files, edits = ganon_gate.generate_texts(files, game)
    changes.extend(edits)
    # Purah's choice, which hides the runes she has upgraded (botw_patch/purah_upgrades.py).
    files, edits = purah_upgrades.generate_texts(files, game)
    changes.extend(edits)
    table = rstb.ResourceSizeTable(unpack(files[TABLE]), True)
    for name, minimum in MINIMUM_ALLOCATIONS.items():
        table.set_size(name, max(table.get_size(name), minimum))
    stream = io.BytesIO()
    table.write(stream, True)
    files[TABLE] = bytes(oead.yaz0.compress(stream.getvalue()))
    return files, catalog, changes


def build(content, output: Path, *, binding_token: int, shops: list | None = None,
          status: dict | None = None, aoc: Path | None = None, progress=None) -> Path:
    """content: the update folder, or the game's files (game_files())."""
    game = game_files(content, aoc)
    files, catalog, changes = generate(game, binding_token, shops, status, progress=progress)
    region = regions.of_content(game.content)
    manifest = {
        "schema": 1, "component": "complete_play_resources", "status": "not_installable",
        "platform": "wiiu", "revision": f"{region.key} v208", "installed": False,
        "binding_token": binding_token, "gameplay_aids": False,
        "minimum_allocations": MINIMUM_ALLOCATIONS,
        "input_hashes": UPDATE_HASHES,
        "source_hashes": {name: digest((ROOT / name).read_bytes()) for name in SOURCE_FILES},
        "dependencies": {name: version(name) for name in ("oead", "evfl", "rstb")},
        "files": {name: digest(raw) for name, raw in sorted(files.items())},
        "catalog_sha256": digest(encode(catalog)), "changes": changes,
        "limits": ["matching_native_component_required", "seed_identity_not_verified",
                   "not_validated_in_game"],
    }
    if shops:
        # Only for seeds with shops, so that the others keep their identity.
        from botw_patch import shops as shop_stage
        manifest["shops"] = [{"location_id": p.location.id, "price": p.price} for p in shops]
        manifest["input_hashes"] = {**UPDATE_HASHES, **shop_stage.INPUT_HASHES}
        manifest["source_hashes"].update({name: digest((ROOT / name).read_bytes())
                                          for name in shop_stage.SOURCE_FILES})
        from botw_client.stall_catalog import StallLocation
        if any(isinstance(p.location, StallLocation) for p in shops):
            from botw_patch import stalls
            manifest["input_hashes"].update({**stalls.INPUT_HASHES, **{
                stalls.AOC_PREFIX + name: sha for name, sha in stalls.MAP_HASHES.items()}})
            manifest["source_hashes"].update({name: digest((ROOT / name).read_bytes())
                                              for name in stalls.SOURCE_FILES})
    if status:
        from botw_patch import ap_quest
        manifest["quest"] = {"seed": status["seed"], "slot": status["slot"]}
        manifest["input_hashes"] = {**manifest["input_hashes"], **ap_quest.INPUT_HASHES}
        manifest["source_hashes"].update({name: digest((ROOT / name).read_bytes())
                                          for name in ap_quest.SOURCE_FILES})
    if tower_maps(status):
        # Only for seeds whose maps are items, so that the others keep their identity.
        from botw_patch import stalls, tower_maps as tower_stage
        manifest["tower_maps"] = sorted(tower_stage.FLAGS)
        manifest["input_hashes"] = {**manifest["input_hashes"], **{
            stalls.AOC_PREFIX + tower_stage.unit(cell): sha for cell, sha in tower_stage.MAP_HASHES.items()}}
        manifest["source_hashes"].update({name: digest((ROOT / name).read_bytes())
                                          for name in tower_stage.SOURCE_FILES})
    if bike_anywhere.enabled(status):
        # Only for seeds that ask for it, so that the others keep their identity.
        manifest["bike_anywhere"] = list(bike_anywhere.WALLS)
        manifest["source_hashes"].update({name: digest((ROOT / name).read_bytes())
                                          for name in bike_anywhere.SOURCE_FILES})
    if cutscene_skip.enabled(status):
        # Only for seeds that ask for it, so that the others keep their identity.
        manifest["cutscene_skip"] = sorted(cutscene_skip.FLOWS)
        manifest["source_hashes"].update({name: digest((ROOT / name).read_bytes())
                                          for name in cutscene_skip.SOURCE_FILES})
    if regional_runes.enabled(status):
        # Only for seeds that ask for it, so that the others keep their identity: the
        # delivery entries of the regional runes (botw_patch/delivery_flow.py).
        manifest["regional_runes"] = True
        manifest["source_hashes"].update({name: digest((ROOT / name).read_bytes())
                                          for name in (*regional_runes.SOURCE_FILES,
                                                       *rune_stamps.SOURCE_FILES)})
    if statue_checks.enabled(status):
        # Only for seeds that ask for it, so that the others keep their identity.
        manifest["statue_checks"] = statue_checks.GIFT
        manifest["source_hashes"].update({name: digest((ROOT / name).read_bytes())
                                          for name in statue_checks.SOURCE_FILES})
    if chests.enabled(status):
        # Only for seeds that ask for it, so that the others keep their identity.
        manifest["chests"] = chests.CHEST_COUNT
        if shrine_chests_built(status):
            manifest["shrine_chests"] = True
        manifest["input_hashes"] = {**manifest["input_hashes"], **chests.INPUT_HASHES, **{
            chests.AOC_PREFIX + chests.unit(name): sha for name, sha in chests.MAP_HASHES.items()}, **{
            chests.AOC_PREFIX + chests.beast_pack(beast): sha for beast, sha in chests.BEAST_PACK_HASHES.items()}}
        manifest["source_hashes"].update({name: digest((ROOT / name).read_bytes())
                                          for name in chests.SOURCE_FILES})
        regions_chosen = status.get("slot_data", {}).get("sanity_regions")
        if regions_chosen is not None and set(regions_chosen) != set(chests.SANITY_REGIONS):
            # Only for a part of the regions, so that the seeds with every one keep their identity.
            manifest["sanity_regions"] = sorted(regions_chosen)
        areas_chosen = status.get("slot_data", {}).get("chest_areas")
        if areas_chosen is not None and set(areas_chosen) != set(chests.CHEST_AREAS):
            manifest["chest_areas"] = sorted(areas_chosen)
    if chests.master_asked(status):
        manifest["master_chests"] = chests.MASTER_CHEST_COUNT
        manifest["input_hashes"].update({chests.AOC_PREFIX + chests.unit(name): sha
                                         for name, sha in chests.MASTER_MAP_HASHES.items()})
        manifest["source_hashes"].update({name: digest((ROOT / name).read_bytes())
                                          for name in chests.MASTER_SOURCE_FILES})
    if region is not regions.EUR:
        # Only for the other versions, so that the European packs keep their identity.
        manifest["input_hashes"] = regions.inputs(manifest["input_hashes"], game.content)
        manifest["source_hashes"].update({name: digest((ROOT / name).read_bytes())
                                          for name in REGION_SOURCES})
    build_id = digest(encode(manifest))[:16]
    manifest["build_id"] = build_id
    outputs = {pack_path(name): raw for name, raw in files.items()}
    outputs.update({"delivery_catalog.json": encode(catalog), "manifest.json": encode(manifest)})
    target = output.resolve() / build_id
    if target.exists():
        existing = {p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()}
        if existing != set(outputs):
            raise ValueError("resource component is incomplete or contains unexpected files")
        for name, raw in outputs.items():
            if (target / name).read_bytes() != raw:
                raise ValueError(f"immutable resource component modified: {name}")
        return target
    for name, raw in outputs.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--content", type=Path, required=True)
    parser.add_argument("--binding-token", type=int, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / ".build/resources-from-source")
    args = parser.parse_args()
    print(build(args.content, args.output, binding_token=args.binding_token))
