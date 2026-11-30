"""The Triforce Piece, an item of its own: a key item that stacks as the Spirit
Orbs do, so that the inventory shows how many the player holds.

The actor Obj_APTriforcePiece is the Spirit Orb's (Obj_DungeonClearSeal)
under another name: its ActorInfo declaration and its actor pack are the orb's,
cloned, with its own icon (assets/wiiu/Obj_APTriforcePiece.sbitemico, made by
assets/models/triforce_piece/) and its own name and description in every
language. A Triforce Piece received is given by the game's get window, as a
Spirit Orb is (data/item_map.json), in its high-grade form: the paraglider's and
the Master Sword's fanfare (the ActorInfo tag ApplyHighGradeGetDemo, which
GetDemo<CheckSpecialActorAndGetDemoSoundCall> reads, in place of the orb's
ApplyDeluxeGetDemo); the client still counts the pieces from the
items received, for the goal and the sanctum.

Only a seed that has Triforce Pieces gets the actor (enabled()).
"""
from __future__ import annotations

from pathlib import Path
import tempfile
import zlib

from botw_client import regions
from botw_patch.resources import ResourceBuilder, digest, unpack
from botw_patch.shop_items import MSBT, ApShopItem, add_declarations, add_item_texts

import oead

ROOT = Path(__file__).resolve().parents[1]
ACTOR = "Obj_APTriforcePiece"
MODEL_ACTOR = "Obj_DungeonClearSeal"
MODEL_PACK = f"Actor/Pack/{MODEL_ACTOR}.sbactorpack"
MODEL_PACK_SHA = "e998d77d01b7c9e7681cceb4871a4dff4e64a0796088d49d9ca692e5493bab49"
PACKS = {MODEL_PACK: MODEL_PACK_SHA}
ACTOR_INFO = "Actor/ActorInfo.product.sbyml"
TABLE = "System/Resource/ResourceSizeTable.product.srsizetable"
ICON = ROOT / f"assets/wiiu/{ACTOR}.sbitemico"
ICON_TABLE_MARGIN = 8192
TRIFORCE_GOAL = 3                  # the world's goal option: triforce
# The get window's kind, by ActorInfo tag (zeldaret/botw actTag.h): GetDemo's
# CheckGetDemoTypeFromArg, 1 GetDemo_Deluxe (the orb), 2 GetDemo_HighGrade.
DELUXE, HIGH_GRADE = "ApplyDeluxeGetDemo", "ApplyHighGradeGetDemo"
SOURCE_FILES = ("botw_patch/triforce_piece.py", f"assets/wiiu/{ACTOR}.sbitemico")

NAMES = {
    "EUde": "Triforce-Fragment", "EUen": "Triforce Piece", "EUes": "Fragmento de Trifuerza",
    "EUfr": "Fragment de Triforce", "EUit": "Frammento di Triforza", "EUnl": "Triforce-fragment",
    "EUru": "Осколок Трифорса", "JPja": "トライフォースのかけら",
}
DESCRIPTIONS = {
    "EUde": "Ein Fragment des heiligen Triforce,\nverstreut über die Welten von Archipelago.\n"
            "Sammle genug davon, um deine Aufgabe\nzu erfüllen.",
    "EUen": "A piece of the sacred Triforce, scattered\nacross the many worlds of Archipelago.\n"
            "Gather enough of them to fulfil your quest.",
    "EUes": "Un fragmento de la sagrada Trifuerza,\nesparcido por los mundos de Archipelago.\n"
            "Reúne suficientes para cumplir tu misión.",
    "EUfr": "Un fragment de la Triforce sacrée, dispersé\ndans les mondes d'Archipelago.\n"
            "Rassemble-en assez pour accomplir ta quête.",
    "EUit": "Un frammento della sacra Triforza, sparso\nnei mondi di Archipelago. Raccoglierne\n"
            "abbastanza per compiere la tua missione.",
    "EUnl": "Een fragment van de heilige Triforce,\nverspreid over de werelden van Archipelago.\n"
            "Verzamel er genoeg om je taak te voltooien.",
    "EUru": "Осколок священного Трифорса, рассеянный\nпо мирам Archipelago. Собери достаточно,\n"
            "чтобы завершить своё задание.",
    "JPja": "聖なるトライフォースのかけら\nArchipelagoの世界に 散らばっている\n十分に集めれば 使命を果たせる",
}


def enabled(status: dict | None) -> bool:
    """The seed has Triforce Pieces: its goal or its sanctum asks for some."""
    data = (status or {}).get("slot_data", {})
    return (int(data.get("goal", 0)) == TRIFORCE_GOAL and int(data.get("goal_triforce_pieces", 0)) > 0
            or int(data.get("sanctum_triforce_pieces", 0)) > 0)


def item(language: str) -> ApShopItem:
    return ApShopItem(ACTOR, None, regions.localized(NAMES, language),
                      regions.localized(DESCRIPTIONS, language), model_actor=MODEL_ACTOR)


def generate(files: dict[str, bytes], content) -> tuple[dict[str, bytes], list[dict]]:
    """Add the actor to an overlay being built (after the shop, quest and chest
    stages: every resource they already changed is read from `files`).
    content: the update folder, or the game's files (botw_patch/game_files.py)."""
    from botw_patch.ap_quest import INPUT_HASHES
    from botw_patch.game_files import GameFiles
    game = GameFiles.of(content)
    if TABLE not in files:
        raise ValueError(f"{TABLE} expected in the overlay")
    languages = regions.of_content(game.content).languages
    inputs = {}
    for name, expected in regions.inputs(INPUT_HASHES, game.content).items():
        inputs[name] = files[name] if name in files else game.checked(name, expected)
    model_pack = game.checked(MODEL_PACK, MODEL_PACK_SHA)
    icon = ICON.read_bytes()
    changes: list[dict] = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        stage = Path(temp)
        for name, raw in {**inputs, **files}.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        builder = ResourceBuilder(stage)
        table = builder.table
        declared, detail = add_declarations(inputs[ACTOR_INFO], [item("EUen")])
        builder.outputs[ACTOR_INFO], tags = high_grade(declared)
        changes.append({"resource": ACTOR_INFO, "declarations": detail, "tags": tags})
        builder.outputs[f"Actor/Pack/{ACTOR}.sbactorpack"], detail = clone_pack(model_pack)
        for kind, ext in (("Actor/Pack", "bactorpack"), ("Actor/ActorLink", "bxml")):
            table.set_size(f"{kind}/{ACTOR}.{ext}", table.get_size(f"{kind}/{MODEL_ACTOR}.{ext}"))
        builder.outputs[f"UI/StockItem/{ACTOR}.sbitemico"] = icon
        table.set_size(f"UI/StockItem/{ACTOR}.bitemico", len(unpack(icon)) + ICON_TABLE_MARGIN)
        changes.append({"resource": "actor", "actor": ACTOR, "pack": detail, "icon_sha256": digest(icon)})
        for language in languages:
            def messages(raw, language=language):
                archive = oead.Sarc(unpack(raw))
                writer = oead.SarcWriter.from_sarc(archive)
                writer.files[MSBT], detail = add_item_texts(bytes(archive.get_file(MSBT).data), [item(language)])
                packed = bytes(writer.write()[1])
                return (bytes(oead.yaz0.compress(packed)) if raw[:4] == b"Yaz0" else packed), detail
            builder.patch_archive(f"Pack/Bootup_{language}.pack",
                                  {f"Message/Msg_{language}.product.ssarc": messages})
        out = builder.finish()
        changes.extend(builder.changes)
    files = dict(files)
    files.update(out)
    return files, changes


def tag(name: str) -> tuple[str, oead.S32 | oead.U32]:
    """An ActorInfo tag: tag<crc32 in hex>, the crc32 as its value."""
    value = zlib.crc32(name.encode())
    return f"tag{value:08x}", oead.U32(value) if value > 0x7FFFFFFF else oead.S32(value)


def high_grade(raw: bytes) -> tuple[bytes, dict]:
    """ActorInfo with the actor's get window high-grade: its DELUXE tag, the
    orb's, replaced by HIGH_GRADE; nothing else changes."""
    doc = oead.byml.from_binary(unpack(raw))
    actors = doc["Actors"]
    index = next(i for i in range(len(actors)) if str(actors[i]["name"]) == ACTOR)
    tags = actors[index]["tags"]
    deluxe, (key, value) = tag(DELUXE)[0], tag(HIGH_GRADE)
    if deluxe not in tags or key in tags:
        raise ValueError(f"{ACTOR}: the orb's tags expected")
    new = oead.byml.Hash({k: tags[k] for k in tags.keys() if k != deluxe})
    new[key] = value
    actors[index]["tags"] = new
    out = bytes(oead.byml.to_binary(doc, big_endian=True))
    check = oead.byml.from_binary(out)
    if (len(check["Actors"]) != len(actors)
            or sorted(check["Actors"][index]["tags"].keys()) != sorted(new.keys())
            or str(check["Actors"][index]["name"]) != ACTOR):
        raise ValueError("tags set wrongly")
    return bytes(oead.yaz0.compress(out)), {"removed": DELUXE, "added": HIGH_GRADE}


def clone_pack(model_pack: bytes) -> tuple[bytes, dict]:
    """The orb's actor pack, its ActorLink renamed: it holds nothing else."""
    from botw_patch.shop_items import clone_actor_pack
    members = [member.name for member in oead.Sarc(unpack(model_pack)).get_files()]
    if members != [f"Actor/ActorLink/{MODEL_ACTOR}.bxml"]:
        raise ValueError(f"unexpected {MODEL_PACK}: {members}")
    return clone_actor_pack(model_pack, MODEL_ACTOR, ACTOR)
