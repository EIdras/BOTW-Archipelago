"""Heights of the main field's water and ground, from the game's terrain.

Terrain/A/MainField.tscb (base game) lists the terrain's areas: a quadtree of
square tiles, from one over the whole map to 62.5 m ones, each with its centre,
its edge (in units of 500 m) and its name. Their data are in .sstera archives
(Yaz0 SARC) of Terrain/A/MainField/, several tiles in one archive: in the base
game the ground (<name>.hght: 256 x 256 heights) and in the update the water
(<name>.water.extm: 64 x 64 entries of 8 bytes, the height first). Heights are
little-endian u16 over the terrain's 800 m, unlike the console's other files.
Where a tile has no water, its height is 0.

Used by tools/chest_locations.py for the chests floating on water.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import struct

import oead

from botw_patch.resources import unpack

TERRAIN = "Terrain/A"
UNIT = 500.0                # metres per unit of the area table
HEIGHT = 800.0 / 65535      # metres per step of a height
GRIDS = {"hght": (256, 2), "water.extm": (64, 8)}


class Terrain:
    def __init__(self, base: Path, update: Path):
        """`base` and `update`: the base game's and the update's content/."""
        self.roots = (Path(base) / TERRAIN / "MainField", Path(update) / TERRAIN / "MainField")
        self.areas = areas((Path(base) / TERRAIN / "MainField.tscb").read_bytes())

    def water(self, x: float, z: float) -> float | None:
        """The water's surface at (x, z), 0 where a tile has none; None where no tile has water."""
        return self._height(x, z, "water.extm")

    def ground(self, x: float, z: float) -> float | None:
        return self._height(x, z, "hght")

    def _height(self, x: float, z: float, kind: str) -> float | None:
        tiles = self._index(kind)
        found = [(edge, name, cx, cz) for name, cx, cz, edge in self.areas
                 if name in tiles and abs(x - cx) <= edge / 2 and abs(z - cz) <= edge / 2]
        if not found:
            return None
        edge, name, cx, cz = min(found)
        size, step = GRIDS[kind]
        column = min(size - 1, int((x - cx + edge / 2) / edge * size))
        row = min(size - 1, int((z - cz + edge / 2) / edge * size))
        return struct.unpack_from("<H", self._tile(name, kind), (row * size + column) * step)[0] * HEIGHT

    @lru_cache(None)
    def _index(self, kind: str) -> dict[str, Path]:
        """Tile name: its archive, the update's over the base game's."""
        found = {}
        for root in self.roots:
            for archive in sorted(root.glob(f"*.{kind}.sstera")):
                for file in oead.Sarc(unpack(archive.read_bytes())).get_files():
                    found[file.name.split(".")[0]] = archive
        return found

    @lru_cache(None)
    def _tile(self, name: str, kind: str) -> bytes:
        archive = oead.Sarc(unpack(self._index(kind)[name].read_bytes()))
        return bytes(archive.get_file(f"{name}.{kind}").data)


def areas(tscb: bytes) -> list[tuple[str, float, float, float]]:
    """(name, centre x, centre z, edge) of every area, in metres."""
    def word(offset: int) -> int:
        return struct.unpack_from(">I", tscb, offset)[0]

    if tscb[:4] != b"TSCB":
        raise ValueError("not a terrain table (TSCB)")
    table = 0x30 + word(0x30)
    out = []
    for i in range(word(0x1C)):
        area = table + 4 * i + word(table + 4 * i)
        x, z, edge = struct.unpack_from(">3f", tscb, area)
        name = area + 0x20 + word(area + 0x20)
        out.append((tscb[name:tscb.index(b"\0", name)].decode("ascii"), x * UNIT, z * UNIT, edge * UNIT))
    return out
