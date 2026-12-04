"""The regional runes' map icons: their native patch and their textures in Common.sblarc."""
from pathlib import Path
import struct
import sys
import unittest

import numpy as np
import oead

from botw_patch import rune_stamps as rs
from botw_patch.resources import unpack
from tools.patch_lint import lint

CONTENT = Path.home() / "AppData/Roaming/Cemu/mlc01/usr/title/0005000e/101c9500/content"
ROOT = Path(__file__).resolve().parents[1]
HAS_RPX = (ROOT / "U-King.rpx").is_file()
INJECTION = "runtime/patch_apInject.asm"


def bootup():
    return unpack((CONTENT / rs.BOOTUP).read_bytes())


def common():
    archive = oead.Sarc(bootup())          # kept alive while its file is read
    return unpack(bytes(archive.get_file(rs.ARCHIVE).data))


def icons():
    return {icon: (CONTENT / f"UI/StockItem/{icon}.sbitemico").read_bytes() for _, icon in rs.RUNES}


class Game:
    """The game's files with Common.sblarc replaced."""

    def __init__(self, common_raw):
        writer = oead.SarcWriter()
        writer.files[rs.ARCHIVE] = common_raw
        self.bootup = bytes(writer.write()[1])

    def read(self, name):
        return self.bootup if name == rs.BOOTUP else (CONTENT / name).read_bytes()


@unittest.skipUnless((CONTENT / rs.BOOTUP).is_file(), "requires the Wii U update")
class ContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vanilla = common()
        cls.raw, cls.detail = rs.patch_archive(cls.vanilla, icons())
        cls.archive = oead.Sarc(cls.raw)

    def file(self, name):
        return bytes(self.archive.get_file(name).data)

    def test_the_rest_of_the_archive_is_untouched(self):
        vanilla = oead.Sarc(self.vanilla)
        changed = {f.name for f in self.archive.get_files()
                   if vanilla.get_file(f.name) is None or bytes(vanilla.get_file(f.name).data) != bytes(f.data)}
        self.assertEqual(changed, {rs.ANIM, rs.ATLAS, *self.detail["added"]})
        self.assertEqual(len(self.detail["added"]), 16)       # a texture per slot, a shadow per rune and alpha

    def test_the_atlas_keeps_its_cells_and_adds_one_per_slot(self):
        from tools import uitex
        vanilla = oead.Sarc(self.vanilla)
        old, new = uitex.decode(bytes(vanilla.get_file(rs.ATLAS).data)), uitex.decode(self.file(rs.ATLAS))
        self.assertEqual(new.shape, (rs.CELL, rs.CELL * (rs.VANILLA_CELLS + rs.SLOTS), 4))
        self.assertTrue(np.array_equal(new[:, :old.shape[1]], old))
        for slot, (_, style) in enumerate(rs.slots()):
            cell = new[:, rs.CELL * (rs.VANILLA_CELLS + slot):][:, :rs.CELL].astype(int)
            shown = cell[..., 3] > 100
            self.assertGreater(shown.sum(), 100, slot)
            if style == 0:                                      # received: green, no red nor blue
                self.assertEqual(cell[shown][:, [0, 2]].max(), 0, slot)
                self.assertGreater(cell[shown][:, 1].max(), 200, slot)

    def test_the_animation_gives_each_slot_its_frame_and_textures(self):
        frames, _, textures, entries = rs.pattern_textures(self.file(rs.ANIM))
        self.assertEqual(frames, rs.FRAME + rs.SLOTS)
        keys = {name: tags[0][1][0][3] for name, _, tags in map(rs.parse_entry, entries) if name in rs.PANES}
        self.assertEqual(keys["N_Stamp_00"][-1], (float(rs.FRAME), 1))
        self.assertEqual(keys["N_DungeonDLC_00"][-1], (float(rs.FRAME), 0))
        for pane, which in (("P_Stamp_00", 0), ("P_StampSh_00", 1)):
            added = keys[pane][-rs.SLOTS:]
            self.assertEqual([frame for frame, _ in added], [float(rs.FRAME + i) for i in range(rs.SLOTS)])
            self.assertEqual([textures[index] for _, index in added],
                             [rs.texture_names(*slot)[which] + ".bflim" for slot in rs.slots()])
        for texture in textures:
            self.assertIsNotNone(self.archive.get_file(f"timg/{texture}"), texture)

    def test_a_second_time_is_refused(self):
        with self.assertRaises(ValueError):
            rs.patch_archive(self.raw, icons())

    def test_it_goes_over_the_hud_the_loading_icon_and_the_triforce_aura(self):
        from botw_patch import hud_layout, loading_icon, triforce_aura
        icon = (ROOT / "assets/wiiu/Item_AP.sbitemico").read_bytes()
        out = loading_icon.patch_archive(hud_layout.patch_archive(self.vanilla, icon)[0], icon)[0]
        out = triforce_aura.patch_archive(out, triforce_aura.ICON.read_bytes())[0]
        rs.patch_archive(out, icons())

    def test_the_game_as_it_is_takes_it_and_a_changed_file_is_left_out(self):
        from botw_patch.game_files import GameFiles
        self.assertIsNone(rs.unusable(GameFiles(CONTENT)))
        archive = oead.Sarc(self.vanilla)
        other = next(f.name for f in archive.get_files() if f.name.startswith("anim/") and f.name != rs.ANIM)
        for replaced in (rs.ATLAS, rs.ANIM):
            writer = oead.SarcWriter.from_sarc(archive)
            writer.files[replaced] = bytes(archive.get_file(other).data)    # another animation
            self.assertIsNotNone(rs.unusable(Game(bytes(writer.write()[1]))), replaced)


class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.build_native_from_source import generate
        cls.plain = generate(regional_runes=True)[INJECTION].decode("utf-8")
        cls.text = generate(regional_runes=True, rune_stamps=True)[INJECTION].decode("utf-8")

    def test_the_group_comes_only_with_the_icons_and_adds_nothing_else(self):
        self.assertNotIn(rs.NATIVE_GROUP, self.plain)
        self.assertEqual(self.text, rs.native() + "\n" + self.plain)
        self.assertEqual(lint(self.text), [])
        with self.assertRaises(ValueError):
            rs.patch_injection(self.text)

    def test_type_36_reads_its_slot_from_the_height_and_leaves_no_trace(self):
        text = rs.native()
        self.assertEqual(text.count("rlwinm r12, r12, 0, 29, 31\naddi r3, r12, 9\n"), 1)     # the cell
        self.assertEqual(text.count("rlwinm r12, r12, 2, 27, 29\n"), 1)                      # the frame
        self.assertEqual(text.count(".float "), rs.SLOTS)
        self.assertIn(f".float {rs.FRAME}.0\n", text)
        for traced in ("0x02E9C2CC", "0x02EA2904", "0x02E9C3F4", "0x41505354"):       # the lab's traces
            self.assertNotIn(traced.lower(), text.lower())
        self.assertIn("0x02E9F2C0 = li r0, 160\n", text)                                   # 100 + 60
        self.assertEqual(rs.OURS, len(rs.RUNES) * 15)

    def test_player_packs_may_not_patch_its_addresses(self):
        from tools.player_packs import our_addresses
        self.assertTrue(set(rs.SITES) <= our_addresses())

    @unittest.skipUnless(HAS_RPX, "the game's executable is read")
    def test_the_sites_are_the_games(self):
        sys.path.insert(0, str(ROOT / "tools/cemu"))
        from rpx import Rpx
        rpx = Rpx(ROOT / "U-King.rpx")
        for address, word in [*((a, w) for a, (w, _) in rs.SITES.items()), *rs.CONTEXT.items()]:
            self.assertEqual(struct.unpack(">I", rpx.read(address, 4))[0], word, hex(address))
        word = rs.SITES[rs.DENOMINATOR][0]                       # bl the pool's size
        self.assertEqual(rs.DENOMINATOR + ((word & 0x03FFFFFC) ^ 0x02000000) - 0x02000000, 0x02EA8BBC)


if __name__ == "__main__":
    unittest.main()
