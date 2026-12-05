"""The Triforce Piece's animated icon: its part in the inventory and get window screens."""
from pathlib import Path
import struct
import sys
import unittest

import oead

from botw_patch import triforce_aura as aura
from botw_patch.hud_layout import pane_name, read_layout
from botw_patch.resources import unpack
from tools.patch_lint import lint

CONTENT = Path.home() / "AppData/Roaming/Cemu/mlc01/usr/title/0005000e/101c9500/content"
ROOT = Path(__file__).resolve().parents[1]
ICON = ROOT / "assets/wiiu/Obj_APTriforcePiece.sbitemico"
HAS_RPX = (ROOT / "U-King.rpx").is_file()
INJECTION = "runtime/patch_apInject.asm"


def common():
    boot = oead.Sarc(unpack((CONTENT / "Pack/Bootup.pack").read_bytes()))
    return unpack(bytes(boot.get_file(aura.ARCHIVE).data))


def flan_contents(raw):
    """(name, kind) of every pai1 content: kind 0 a pane, 1 a material."""
    out = []
    for magic, at, _ in aura.file_sections(raw):
        if magic == b"pai1":
            count, table = struct.unpack_from(">HI", raw, at + 14)
            for o in struct.unpack_from(f">{count}I", raw, at + table):
                out.append((raw[at + o:at + o + 28].split(b"\0")[0].decode(), raw[at + o + 29]))
    return out


class AnimationBlockTests(unittest.TestCase):
    def test_waves_restart_and_cover_the_loop(self):
        for block in aura.wave_contents():
            self.assertEqual(block[28], 2)                        # FLPA (scale), FLVC (alpha)
            info = struct.unpack_from(">I", block, 32)[0]
            target = info + struct.unpack_from(">I", block, info + 8)[0]
            keys = struct.unpack_from(">H", block, target + 4)[0]
            frames = [struct.unpack_from(">f", block, target + 12 + 12 * k)[0] for k in range(keys)]
            self.assertLessEqual(frames[0], 0)
            self.assertGreaterEqual(frames[-1], aura.LOOP_FRAMES)
            self.assertEqual(frames, sorted(frames))

    def test_extend_content_keeps_the_infos(self):
        block = aura.extend_content(aura._name("P_X", 28) + bytes(4), [aura.info("FLVC", [(16, [(0, 1, 0)])])])
        grown = aura.extend_content(block, [aura.info("FLPA", [(6, [(0, 1, 0)])])])
        offsets = struct.unpack_from(">2I", grown, 32)
        self.assertEqual([grown[o:o + 4] for o in offsets], [b"FLVC", b"FLPA"])


@unittest.skipUnless((CONTENT / "Pack/Bootup.pack").is_file(), "requires the Wii U update")
class TriforceAuraTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vanilla = common()
        cls.raw, cls.detail = aura.patch_archive(cls.vanilla, ICON.read_bytes())
        cls.archive = oead.Sarc(cls.raw)

    def file(self, name):
        return bytes(self.archive.get_file(name).data)

    def test_the_part_follows_the_orbs_in_both_screens(self):
        for screen in aura.SCREENS:
            sections = read_layout(self.file(screen))[1]
            names = [pane_name(d) if m == b"prt1" else None for m, d in sections]
            at = names.index(aura.MODEL)
            self.assertEqual(names[at + 1], aura.PART)
            self.assertEqual(sections[at + 1][1][0x58:].split(b"\0")[0].decode(), aura.LAYOUT)

    def test_a_second_time_is_refused(self):
        with self.assertRaises(ValueError):
            aura.patch_archive(self.raw, ICON.read_bytes())

    def test_layout_resolves_its_materials_textures_and_groups(self):
        sections = read_layout(self.file(f"blyt/{aura.LAYOUT}.bflyt"))[1]
        found = {m: d for m, d in sections if m in (b"txl1", b"mat1")}
        tex, mats = aura.textures(found[b"txl1"]), aura.materials(found[b"mat1"])
        for name in tex:
            self.assertIsNotNone(self.archive.get_file(f"timg/{name}"), name)
        for block in mats:
            for i in range(struct.unpack_from(">I", block, 0x24)[0] & 3):
                self.assertLess(struct.unpack_from(">H", block, 0x28 + 4 * i)[0], len(tex))
        panes = {pane_name(d): (m, d) for m, d in sections if m in (b"pan1", b"pic1")}
        for magic, data in panes.values():
            if magic == b"pic1":
                self.assertLess(struct.unpack_from(">H", data, 0x5c)[0], len(mats))
        groups = {d[:34].split(b"\0")[0].decode(): [d[36 + 24 * i:60 + 24 * i].split(b"\0")[0].decode()
                                                    for i in range(struct.unpack_from(">H", d, 34)[0])]
                  for m, d in sections if m == b"grp1"}
        self.assertEqual(groups[aura.CHECK_GROUP], [aura.HALOS[1], aura.GOAL])
        for members in groups.values():
            self.assertTrue(set(members) <= set(panes))
        for name in (*aura.WAVES, *aura.FIRE_MATERIALS):
            self.assertIn(name, groups[aura.LOOP_GROUP])
        goal = panes[aura.GOAL][1]
        self.assertEqual((goal[0] & 3, goal[2]), (3, 0))           # alpha 0 at rest, passed to its children
        for name in (*aura.CAPTURES, *aura.HALOS, aura.SPARE):
            self.assertEqual(panes[name][1][0] & 1, 0, name)
        names = [pane_name(d) if m in (b"pan1", b"pic1") else None for m, d in sections]
        self.assertLess(names.index(aura.GOAL), names.index(aura.CREST))   # behind the piece
        self.assertNotIn("P_EnvGlow_03", panes)
        self.assertNotIn("N_Ptcl_00", [n for n in names[names.index(aura.GOAL):names.index(aura.CREST)]])

    def test_animations_name_panes_and_materials_of_the_layout(self):
        sections = read_layout(self.file(f"blyt/{aura.LAYOUT}.bflyt"))[1]
        panes = {pane_name(d) for m, d in sections if m in (b"pan1", b"pic1")}
        mats = {aura.material_name(b) for b in aura.materials(dict(sections)[b"mat1"])}
        for anim in ("In", "Loop", "Check"):
            raw = self.file(f"anim/{aura.LAYOUT}_{anim}.bflan")
            self.assertEqual(struct.unpack_from(">I", raw, 0x0c)[0], len(raw))
            for name, kind in flan_contents(raw):
                self.assertIn(name, mats if kind == 1 else panes, f"{anim}: {name}")
        loop = flan_contents(self.file(f"anim/{aura.LAYOUT}_Loop.bflan"))
        self.assertEqual(len(loop), len(flan_contents(bytes(oead.Sarc(self.vanilla).get_file(
            f"anim/{aura.ORB}_Loop.bflan").data))) + len(aura.WAVES) + len(aura.FIRE_MATERIALS))
        self.assertEqual([n for n, _ in flan_contents(self.file(f"anim/{aura.LAYOUT}_Check.bflan"))],
                         [aura.HALOS[1], aura.GOAL])     # N_Check_00, N_Check_01 (0 -> 255)

    def test_the_rest_of_the_archive_is_untouched(self):
        vanilla = oead.Sarc(self.vanilla)
        changed = {f.name for f in self.archive.get_files()
                   if vanilla.get_file(f.name) is None or bytes(vanilla.get_file(f.name).data) != bytes(f.data)}
        self.assertEqual(changed, set(aura.SCREENS) | set(aura.ADDED))

    def test_it_goes_over_the_hud_indicator_and_the_loading_icon(self):
        from botw_patch import hud_layout, loading_icon
        icon = (ROOT / "assets/wiiu/Item_AP.sbitemico").read_bytes()
        out = loading_icon.patch_archive(hud_layout.patch_archive(self.vanilla, icon)[0], icon)[0]
        aura.patch_archive(out, ICON.read_bytes())

    def test_the_game_as_it_is_takes_it_and_a_changed_part_is_left_out(self):
        from botw_patch.game_files import GameFiles
        self.assertIsNone(aura.unusable(GameFiles(CONTENT)))

        class Game:
            def __init__(self, common):
                writer = oead.SarcWriter()
                writer.files[aura.ARCHIVE] = common
                self.bootup = bytes(writer.write()[1])

            def read(self, name):
                return self.bootup

        archive = oead.Sarc(self.vanilla)
        for replaced, by in ((f"blyt/{aura.ORB}.bflyt", f"blyt/{aura.URBOSA}.bflyt"),
                             (aura.SCREENS[0], "blyt/PaIconChallenge_00.bflyt")):
            writer = oead.SarcWriter.from_sarc(archive)
            writer.files[replaced] = bytes(archive.get_file(by).data)
            self.assertIsNotNone(aura.unusable(Game(bytes(writer.write()[1]))), replaced)


class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.build_native_from_source import generate
        cls.plain = generate()[INJECTION].decode("utf-8")
        cls.text = generate(triforce_aura=9)[INJECTION].decode("utf-8")

    def test_the_group_comes_only_with_the_seeds_pieces_and_adds_nothing_else(self):
        self.assertNotIn(aura.NATIVE_GROUP, self.plain)
        self.assertEqual(self.text, aura.native(9) + "\n" + self.plain)
        self.assertEqual(lint(self.text), [])

    def test_the_hook_compares_the_quantity_with_the_goal_and_leaves_no_trace(self):
        hook = self.text[self.text.index("apTfCheckOurs:"):self.text.index("apTfItem:")]
        self.assertIn("lwz r12, -8(r3)\ncmpwi r12, 9\nblt apTfCheckSet\nli r4, 0\n", hook)
        self.assertIn("li r4, 1\ncmpwi r3, 0\nbeq apTfCheckSet", hook)      # no item: on, no effect
        self.assertNotIn("Dbg", aura.native(9))
        for register in ("r11", "r6", "r7", "r8"):                          # only r0, r3-r5, r12, r1
            self.assertNotIn(register, hook)
        self.assertEqual(self.text.count(" = bla apTfCheck\n"), 1)
        forced = self.text[self.text.index("apTfOff:"):self.text.index("apTfCheck:")]
        self.assertIn("cmpwi r19, 14\nbne apTfOffGame\nli r4, 1\n", forced)   # the piece's on
        self.assertEqual(self.text.count(" = bla apTfOff\n"), 1)
        window = self.text[self.text.index("apTfWinOurs:"):self.text.index("apTfItem:")]
        self.assertIn("li r4, 1\ncmpwi r3, 9\nblt apTfWinSet\nli r4, 0\n", window)  # getItemCount
        self.assertIn("li r4, 1\nlis r3, 0x1047\nlwz r3, -26248(r3)\ncmpwi r3, 0\nbeq apTfWinSet", window)
        for register in ("r11", "r6", "r7", "r8"):
            self.assertNotIn(register, window)
        self.assertIn("lis r4, apTfNames@ha\naddi r4, r4, apTfNames@l\naddi r4, r4, 112\n", window)
        self.assertEqual(self.text.count(" = bla apTfWin\n"), 1)
        self.assertEqual(self.text.count(" = bla apTfOpen\n"), 1)
        self.assertIn("apTfOpen:\ncmpwi r27, 14\nbeq apTfWinOurs\n", self.text)
        with self.assertRaises(ValueError):
            aura.native(0)

    def test_the_goal_is_the_triforce_goals_else_the_sanctums(self):
        from botw_patch import triforce_piece
        cases = [({}, 0), ({"sanctum_triforce_pieces": 7}, 7),
                 ({"goal": 3, "goal_triforce_pieces": 20, "sanctum_triforce_pieces": 7}, 20),
                 ({"goal": 3, "goal_triforce_pieces": 0, "sanctum_triforce_pieces": 7}, 7),
                 ({"goal": 0, "goal_triforce_pieces": 20}, 0)]
        for data, pieces in cases:
            status = {"slot_data": data}
            self.assertEqual(aura.goal(status), pieces, data)
            self.assertEqual(triforce_piece.enabled(status), pieces > 0, data)   # the part comes with it

    def test_player_packs_may_not_patch_its_addresses(self):
        from tools.player_packs import our_addresses
        self.assertTrue(set(aura.SITES) <= our_addresses())

    @unittest.skipUnless(HAS_RPX, "the game's executable is read")
    def test_the_sites_and_tables_are_the_games(self):
        sys.path.insert(0, str(ROOT / "tools/cemu"))
        from rpx import Rpx
        rpx = Rpx(ROOT / "U-King.rpx")
        for address, (game, _) in aura.SITES.items():
            self.assertEqual(struct.unpack(">I", rpx.read(address, 4))[0], game, hex(address))
        for site in (0x02FEE548, 0x02FEE590, 0x02FCF420, 0x02FD0C6C):     # bl setCheck
            word = aura.SITES[site][0]
            self.assertEqual(site + ((word & 0x03FFFFFC) ^ 0x02000000) - 0x02000000, aura.SET_CHECK)
        for address in aura.TABLES_B.values():
            self.assertEqual(struct.unpack(f">{3 * aura.COUNT}I", rpx.read(address, 12 * aura.COUNT)),
                             tuple(w for i in range(aura.COUNT) for w in (i, 0, 0)))
        words = {0x02FCF2C8: 0x3FA01047, 0x02FCF2CC: 0x83BD9978,     # r29 = the PauseMenuDataMgr
                 0x02FCF370: 0x80DC1C94, 0x02FCF378: 0x83FC1C98,     # the window's handles
                 0x02FCF410: 0x4BEEE93D,                             # bl isHeroSoulEnabled
                 0x02FCF2AC: 0x7C7C1B78,                             # r28 = the screen
                 0x02FD0BFC: 0x2C190009, 0x02FD0C24: 0x7C7B1B79,     # an aura item's window: r27 index
                 0x02FD0C68: 0x38800001,                             # setCheck(handle, on)
                 0x02EB4264: 0x38A00001, 0x02EB4268: 0x4BFFAEF1}     # addToPouch: getItemCount(.., 1)
        for address, word in words.items():
            self.assertEqual(struct.unpack(">I", rpx.read(address, 4))[0], word, hex(address))
        self.assertEqual(0x02EB4268 + (0x4BFFAEF1 & 0x03FFFFFC) - 0x04000000, aura.ITEM_COUNT)
        self.assertEqual(0x10470000 - 0x6688, aura.POUCH)
        high, low = aura.SITES[0x0308C110][0] & 0xFFFF, aura.SITES[0x0308C118][0] & 0xFFFF
        self.assertEqual((high << 16) + (low - 0x10000 if low & 0x8000 else low), aura.TABLE_A)


if __name__ == "__main__":
    unittest.main()
