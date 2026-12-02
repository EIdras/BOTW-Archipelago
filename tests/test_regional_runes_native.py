"""Runes refused where they were not received (botw_patch/regional_runes.py): the gate's
hook in the injection, only with the option, and the mask the client writes."""
from __future__ import annotations

import inspect
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import Mock

from botw_patch import regional_runes as runes
from tools.build_native_from_source import generate
from tools.patch_lint import lint

ROOT = Path(__file__).resolve().parents[1]
HAS_RPX = (ROOT / "U-King.rpx").is_file()
INJECTION = "runtime/patch_apInject.asm"


class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plain = generate()[INJECTION].decode("utf-8")
        cls.text = generate(regional_runes=True)[INJECTION].decode("utf-8")

    def test_the_stage_comes_only_with_the_option_and_adds_nothing_else(self):
        self.assertNotIn("apRuneMagic", self.plain)
        self.assertEqual(self.text.count("apRuneMagic:"), 1)
        self.assertEqual(self.text, self.plain.replace(runes.ANCHOR, runes.BLOCK))
        self.assertEqual(lint(self.text), [])

    def test_the_fields_follow_the_center_messages_where_the_client_writes_them(self):
        tail = self.text[self.text.index("apCenterClosed:"):]
        words = [line for line in tail.split("\n")[:20] if line.startswith(".int") or line.endswith(":")]
        self.assertEqual(words[:8], ["apCenterClosed:", ".int 0", "apRuneMagic:", f".int 0x{runes.MAGIC:08X}",
                                     "apRuneMask:", ".int 0", "apRuneRefused:", ".int 0"])
        self.assertEqual(runes.MAGIC, int.from_bytes(b"RGN1", "big"))
        sys.path.insert(0, str(ROOT / "tools/cemu"))
        import mailbox
        source = inspect.getsource(mailbox)
        self.assertIn("self.hold_closed = version_addr + 9344", source)
        for name, offset in (("rune_magic", 9348), ("rune_mask", 9352), ("rune_refused", 9356)):
            self.assertIn(f"self.{name} = version_addr + {offset}", source)
        self.assertEqual(mailbox.Cave.RUNE_MAGIC, runes.MAGIC)

    def test_a_rune_of_the_mask_is_refused_at_once_and_counted(self):
        gate = self.text[self.text.index("apRuneGate:"):self.text.index("apRuneGatePass:")]
        # N above 31 (none, -1 unsigned) runs the game's gate.
        self.assertLess(gate.index("cmplwi r4, 31\n    bgt   apRuneGatePass"), gate.index("apRuneMask@l"))
        self.assertIn(".int 0x7D8C2430", gate)      # srw r12, r12, r4
        self.assertIn(".int 0x718C0001", gate)      # andi. r12, r12, 1
        self.assertIn("beq   apRuneGatePass", gate)
        self.assertIn("addi  r12, r12, 1\n    stw   r12, apRuneRefused@l(r11)", gate)
        self.assertTrue(gate.rstrip().endswith("li    r3, 0                  ; refused, as while Link swims\n    blr"))
        # Only the registers free at a call before the gate's frame.
        for line in gate.split("\n"):
            for register in ("r3", "r4", "r11", "r12"):
                line = line.replace(register, "")
            self.assertNotRegex(line.split(";")[0], r"\br\d+\b")

    def test_otherwise_the_gate_runs_from_its_own_first_instruction(self):
        passed = self.text[self.text.index("apRuneGatePass:"):]
        self.assertIn(f".int 0x{runes.MFLR_R0:08X}", passed.split("\n")[1])
        self.assertIn(f"b     0x{runes.GATE + 4:08x}", passed.split("\n")[2])
        self.assertEqual(self.text.count(f"\n0x{runes.GATE:08x} = b apRuneGate\n"), 1)

    @unittest.skipUnless(HAS_RPX, "the game's executable is read")
    def test_the_hooked_instruction_is_the_gates_mflr(self):
        sys.path.insert(0, str(ROOT / "tools/cemu"))
        from rpx import Rpx
        word, = struct.unpack(">I", Rpx(ROOT / "U-King.rpx").read(runes.GATE, 4))
        self.assertEqual(word, runes.MFLR_R0)

    def test_the_option_of_the_slot(self):
        self.assertTrue(runes.enabled({"slot_data": {"regional_runes": 1}}))
        self.assertFalse(runes.enabled({"slot_data": {"regional_runes": 0}}))
        self.assertFalse(runes.enabled(None))


class CaveTests(unittest.TestCase):
    @staticmethod
    def cave(magic: bytes):
        sys.path.insert(0, str(ROOT / "tools/cemu"))
        from mailbox import Cave
        words = {}
        memory = Mock()
        memory.read.side_effect = lambda address, size: b"".join(
            words.get(address + offset, bytes(4)) for offset in range(0, size, 4))
        cave = Cave(memory, 0x1000, 0)
        words[cave.rune_magic] = magic
        return cave, memory, words

    def test_the_mask_is_written_where_the_gate_reads_it(self):
        cave, memory, words = self.cave(runes.MAGIC.to_bytes(4, "big"))
        self.assertTrue(cave.set_rune_mask(1 << 2 | 1 << 4))
        self.assertEqual([call.args for call in memory.write.call_args_list],
                         [(cave.rune_mask, (0x14).to_bytes(4, "big"))])
        words[cave.rune_mask], words[cave.rune_refused] = (0x14).to_bytes(4, "big"), (7).to_bytes(4, "big")
        self.assertEqual(cave.rune_state(), (0x14, 7))

    def test_a_pack_without_the_gate_is_left_alone(self):
        cave, memory, _ = self.cave(bytes(4))
        self.assertFalse(cave.regional_runes_ready())
        self.assertFalse(cave.set_rune_mask(4))
        self.assertIsNone(cave.rune_state())
        memory.write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
