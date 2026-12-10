"""A remote bomb refused by the regional runes says so when L is pressed
(botw_patch/regional_runes.py, the bombs' hook in the player's take-out)."""
from __future__ import annotations

from pathlib import Path
import struct
import sys
import unittest

from botw_patch import regional_runes as runes
from tools.build_native_from_source import generate

ROOT = Path(__file__).resolve().parents[1]
HAS_RPX = (ROOT / "U-King.rpx").is_file()
INJECTION = "runtime/patch_apInject.asm"


def branch(at: int, target: int, link: int = 1) -> int:
    return 0x48000000 | ((target - at) & 0x03FFFFFC) | link


class BombTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = generate(regional_runes=True)[INJECTION].decode("utf-8")

    def test_l_with_a_refused_bomb_in_hand_shows_the_message(self):
        hook = self.text[self.text.index("apRuneBomb:"):self.text.index("apRuneBombQuiet:")]
        order = ["cmpwi r3, 0\n    bne   apRuneBombUsable", "lis   r3, 0x1046", "lwz   r3, 0x3798(r3)",
                 f"bl    0x{runes.SELECTED:08x}", "cmplwi r3, 1\n    bgt   apRuneBombQuiet", "apRuneMask@l",
                 ".int 0x7D8C1C30", ".int 0x718C0001", "beq   apRuneBombQuiet", "li    r3, 45",
                 f"bl    0x{runes.SHOW_MESSAGE:08x}"]
        self.assertEqual([hook.index(step) for step in order], sorted(hook.index(step) for step in order))
        rest = self.text[self.text.index("apRuneBombQuiet:"):]
        self.assertIn(f"apRuneBombQuiet:\n    li    r3, 0", rest)
        self.assertIn(f"b     0x{runes.BOMB_QUIET:08x}\napRuneBombUsable:\n    b     0x{runes.BOMB_NONE + 4:08x}",
                      rest)
        self.assertEqual(self.text.count(f"\n0x{runes.BOMB_NONE:08x} = b apRuneBomb\n"), 1)
        self.assertEqual(runes.MANAGER, 0x1046 << 16 | 0x3798)

    def test_only_the_bombs_are_answered_there(self):
        # The other runes pass there at every L too: the slate's hook speaks for them.
        hook = self.text[self.text.index("apRuneBomb:"):self.text.index("apRuneBombQuiet:")]
        self.assertEqual(hook.count("cmplwi r3, 1"), 1)
        self.assertEqual(hook.count(f"bl    0x{runes.SHOW_MESSAGE:08x}"), 1)

    @unittest.skipUnless(HAS_RPX, "the game's executable is read")
    def test_the_hook_is_where_no_bomb_in_hand_is_usable(self):
        sys.path.insert(0, str(ROOT / "tools/cemu"))
        from rpx import Rpx
        rpx = Rpx(ROOT / "U-King.rpx")

        def word(address):
            return struct.unpack(">I", rpx.read(address, 4))[0]
        round_bomb, cube, in_hand_and_usable = 0x02D33B3C, 0x02D33B54, 0x02A2D934
        self.assertEqual(word(runes.BOMB_NONE), runes.BEQ_BOMB_QUIET)
        self.assertEqual(runes.BOMB_NONE + (runes.BEQ_BOMB_QUIET & 0xFFFC), runes.BOMB_QUIET)
        self.assertEqual(word(runes.BOMB_NONE - 0x18), branch(runes.BOMB_NONE - 0x18, round_bomb))
        self.assertEqual(word(runes.BOMB_NONE - 8), branch(runes.BOMB_NONE - 8, cube))
        for function, rune in ((round_bomb, 0), (cube, 1)):
            self.assertEqual(word(function), 0x3D800000 | runes.MANAGER >> 16)            # lis r12
            self.assertEqual(word(function + 4), 0x818C0000 | runes.MANAGER & 0xFFFF)     # lwz r12, (r12)
            self.assertEqual(word(function + 8), 0x38800000 | rune)                         # li r4, N
            self.assertEqual(word(function + 0x14), branch(function + 0x14, in_hand_and_usable, 0))
        self.assertEqual(word(in_hand_and_usable + 0x28), branch(in_hand_and_usable + 0x28, runes.GATE))


if __name__ == "__main__":
    unittest.main()
