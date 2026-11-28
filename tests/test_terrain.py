"""The terrain's table of areas (tools/terrain.py)."""
from __future__ import annotations

import struct
import unittest

from tools import terrain


def table(areas: list[tuple[str, float, float, float]]) -> bytes:
    """A TSCB with only what terrain.areas reads: the area count, the offsets, each area's
    centre, edge and name."""
    header = bytearray(b"TSCB" + bytes(0x2C))
    struct.pack_into(">I", header, 0x1C, len(areas))
    offsets_at = 0x30 + 4                       # the word at 0x30 points to the offsets, just after it
    data = bytearray(header + struct.pack(">I", 4))
    entries_at = offsets_at + 4 * len(areas)
    entry_size = 0x24
    names_at = entries_at + entry_size * len(areas)
    names = b"".join(name.encode() + b"\0" for name, *_ in areas)
    for i in range(len(areas)):
        data += struct.pack(">I", entries_at + entry_size * i - (offsets_at + 4 * i))
    name_offset = 0
    for i, (name, x, z, edge) in enumerate(areas):
        entry = entries_at + entry_size * i
        data += struct.pack(">3f", x / terrain.UNIT, z / terrain.UNIT, edge / terrain.UNIT) + bytes(0x14)
        data += struct.pack(">I", names_at + name_offset - (entry + 0x20))
        name_offset += len(name) + 1
    return bytes(data + names)


class AreaTests(unittest.TestCase):
    def test_the_areas_are_read_in_metres(self):
        areas = [("5000000000", 0.0, 0.0, 16000.0), ("580000DADF", 4968.75, 3718.75, 62.5)]
        self.assertEqual(terrain.areas(table(areas)), areas)

    def test_another_file_is_refused(self):
        with self.assertRaises(ValueError):
            terrain.areas(b"SARC" + bytes(64))


if __name__ == "__main__":
    unittest.main()
