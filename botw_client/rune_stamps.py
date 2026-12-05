"""regional_runes: a map icon for each regional rune of the seed, by its region's tower,
dark until the rune is received for that region, then green.

The icon is a player's map stamp of type 36 (MapStamp09, which the game never
draws): the pack draws it as a rune, the one its height names (0 Magnesis,
1 Remote Bomb, 2 Stasis, 3 Cryonis, + 4 while not received; the map shows only
x and z, the save keeps y), keeps it out of the player's 100 stamps (a pool of
100 + 60 icons, the counter and the stamp menu counting the player's alone) and
from the stamp menu's remove and replace. Read in the Wii U v208 executable,
called from the cave's per-frame invoker:
  * MAP: the map's stamp object, which the stamp counter and the stamp menu read;
  * its pool of stamp icons: count +0x468, array +0x470; an icon keeps its type
    at +0xc, its position at +0x18 (x, y, z) and, in use, bit 0x10 of +0x2c;
  * ADD(object, type, const Vector3f*): the map's own "a stamp from the save",
    shown at once, and written back to the save's stamps with the others;
  * SAVE(object): the map's stamps written to the save's (only an add or a
    removal calls it): after a height rewritten in an icon, which the map draws
    at its next refresh.
"""
from __future__ import annotations

import struct
from typing import Callable

from .cucco_swarm import HEAP_HOLDER, NEW_IN_HEAP
from .regional_runes import RUNE_BITS, regional_items

MAP = 0x104698F8
ADD = 0x02EA2720
SAVE = 0x02E9C2CC
# the counter's function, patched by the pack: its vanilla first instruction
# (lwz r0, 0x468(r3)) means a pack without the rune stamps
COUNTER, COUNTER_VANILLA = 0x02EA8B64, 0x80030468
TYPE = 36
POOL_COUNT, POOL_ARRAY = 0x468, 0x470
KIND, POSITION, FLAGS, IN_USE = 0x0C, 0x18, 0x2C, 0x10
POOL_MAX = 400                  # more is a misread
RUNES = tuple(RUNE_BITS)        # a stamp's height: the rune's index here
LOCKED = 4                      # + the height while the rune is not received
# Each region's tower (data/location_positions.json): its runes in a row below it.
TOWERS = {
    "Hebra": (-2173.0, -2034.0), "Tabantha": (-3613.7, -990.2), "Gerudo": (-3666.0, 1828.6),
    "Wasteland": (-2306.8, 2437.3), "Woodland": (883.9, -1605.7), "Central": (-788.6, 442.0),
    "Great Plateau": (-560.0, 1694.9), "Dueling Peaks": (1016.8, 1714.1), "Lake": (-31.8, 2961.6),
    "Eldin": (2174.2, -1556.8), "Akkala": (3308.0, -1500.1), "Lanayru": (2258.0, -109.0),
    "Hateno": (2735.5, 2133.5), "Faron": (1331.2, 3273.7), "Ridgeland": (-1755.3, -774.3),
}
SPACING, BELOW = 45.0, 70.0
NEAR = 1.0
VECTOR = 0x10                   # the call's block: a Vector3f


def spot(rune: int, region: str, locked: bool = False) -> tuple[float, float, float]:
    """Where the icon of rune (its index in RUNES) for `region` stands: x, its height, z."""
    x, z = TOWERS[region]
    return x + (rune - (len(RUNES) - 1) / 2) * SPACING, float(rune + (LOCKED if locked else 0)), z + BELOW


def wanted(received, item_map: dict[str, dict]) -> dict[tuple[int, str], bool]:
    """{(rune, region): locked} of the seed's regional runes, locked until received."""
    names = set(received)
    return {(RUNES.index(rune), region): name not in names
            for name, (rune, region) in sorted(regional_items(item_map).items())
            if rune in RUNES and region in TOWERS}


def patched(read: Callable) -> bool:
    """Whether the game runs the pack's rune stamps (the counter patched)."""
    raw = read(COUNTER, 4)
    return bool(raw) and len(raw) == 4 and int.from_bytes(raw, "big") != COUNTER_VANILLA


def placed(read: Callable) -> dict[tuple[int, str], tuple[int, bool]] | None:
    """{(rune, region): (icon, locked)} of the icons the map holds; None when it is unreadable."""
    def u32(guest):
        raw = read(guest, 4)
        return int.from_bytes(raw, "big") if raw and len(raw) == 4 else None

    target = u32(MAP)
    count = u32(target + POOL_COUNT) if target else None
    array = u32(target + POOL_ARRAY) if target else None
    if not (count and array) or count > POOL_MAX:
        return None
    raw = read(array, 4 * count)
    if not raw or len(raw) != 4 * count:
        return None
    spots = {key: spot(*key) for key in ((rune, region) for region in TOWERS for rune in range(len(RUNES)))}
    found = {}
    for icon in struct.unpack(f">{count}I", raw):
        head = read(icon + KIND, FLAGS + 4 - KIND) if icon else None
        if not head or len(head) != FLAGS + 4 - KIND:
            return None
        kind, = struct.unpack_from(">I", head, 0)
        flags, = struct.unpack_from(">I", head, FLAGS - KIND)
        if kind != TYPE or not flags & IN_USE:
            continue
        x, y, z = struct.unpack_from(">3f", head, POSITION - KIND)
        for key, (sx, sy, sz) in spots.items():
            if abs(x - sx) <= NEAR and abs(z - sz) <= NEAR and int(y) & 3 == key[0]:
                found[key] = (icon, bool(int(y) & LOCKED))
    return found


def place(read: Callable, write: Callable, call: Callable, want: dict, limit: int = 4) -> str:
    """Bring the map to `want` ({(rune, region): locked}): the icons whose state changed
    rewritten (their height, then the map's save of its stamps), the missing ones added,
    `limit` at most. 'styled N', 'placed N' (both: 'styled N, placed M'), 'none' (all as
    wanted), or the step that failed (to ask again). One turn of the invoker: the map
    rebuilds its icons on a load, so the check and the calls go together.
    read(guest, size), write(guest, data), call(address, *args) -> r3 or None, as the horse's."""
    def u32(guest):
        raw = read(guest, 4)
        return int.from_bytes(raw, "big") if raw and len(raw) == 4 else None

    if not patched(read):
        return "pack"
    held = placed(read)
    if held is None:
        return "map"
    changed = {key: locked for key, locked in want.items() if key in held and held[key][1] != locked}
    missing = [key for key in want if key not in held][:limit]
    if not (changed or missing):
        return "none"
    target = u32(MAP)
    if not target:
        return "map"
    done = []
    if changed:
        for (rune, region), locked in changed.items():
            write(held[rune, region][0] + POSITION + 4, struct.pack(">f", spot(rune, region, locked)[1]))
        if call(SAVE, target) is None:           # put back: the next turn asks again
            for (rune, region), locked in changed.items():
                write(held[rune, region][0] + POSITION + 4, struct.pack(">f", spot(rune, region, not locked)[1]))
            return "save"
        done.append(f"styled {len(changed)}")
    if missing:
        holder = u32(HEAP_HOLDER)
        heap = u32(holder + 0x10) if holder else None
        block = call(NEW_IN_HEAP, 0x20, heap, 4) if heap else None
        if not block:
            return "memory"
        for rune, region in missing:
            write(block + VECTOR, struct.pack(">3f", *spot(rune, region, want[rune, region])))
            if call(ADD, target, TYPE, block + VECTOR) is None:
                return f"add {RUNES[rune]} ({region})"
        done.append(f"placed {len(missing)}")
    return ", ".join(done)
