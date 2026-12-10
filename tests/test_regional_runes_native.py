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

    def test_at_l_a_rune_of_the_mask_shows_the_motorcycles_message(self):
        lift = self.text[self.text.index("apRuneLift:"):self.text.index("apRuneLiftQuiet:")]
        order = ["cmpwi r3, 0\n    bne   apRuneLiftUsable", "mr    r3, r29", f"bl    0x{runes.SELECTED:08x}",
                 "cmplwi r3, 31\n    bgt   apRuneLiftQuiet", "apRuneMask@l", ".int 0x7D8C1C30", ".int 0x718C0001",
                 "beq   apRuneLiftQuiet", "li    r3, 45", f"bl    0x{runes.SHOW_MESSAGE:08x}", "li    r3, 0",
                 f"b     0x{runes.LIFT_REFUSED:08x}"]
        self.assertEqual([lift.index(step) for step in order], sorted(lift.index(step) for step in order))
        rest = self.text[self.text.index("apRuneLiftQuiet:"):]
        self.assertIn(f"apRuneLiftQuiet:\n    b     0x{runes.LIFT_QUIET:08x}", rest)
        self.assertIn(f"apRuneLiftUsable:\n    b     0x{runes.LIFT + 4:08x}", rest)
        self.assertEqual(self.text.count(f"\n0x{runes.LIFT:08x} = b apRuneLift\n"), 1)
        self.assertEqual(0x7D8C1C30, 31 << 26 | 12 << 21 | 12 << 16 | 3 << 11 | 536 << 1)

    @unittest.skipUnless(HAS_RPX, "the game's executable is read")
    def test_the_lift_is_where_the_motorcycle_shows_its_refusal(self):
        sys.path.insert(0, str(ROOT / "tools/cemu"))
        from rpx import Rpx
        rpx = Rpx(ROOT / "U-King.rpx")

        def word(address):
            return struct.unpack(">I", rpx.read(address, 4))[0]

        def branch(at, target, link=1):
            return 0x48000000 | ((target - at) & 0x03FFFFFC) | link
        self.assertEqual(word(runes.LIFT), runes.BEQ_QUIET)
        self.assertEqual(runes.LIFT + (runes.BEQ_QUIET & 0xFFFC), runes.LIFT_QUIET)
        self.assertEqual(word(runes.LIFT - 8), branch(runes.LIFT - 8, runes.GATE))      # bl gate
        self.assertEqual(word(runes.LIFT - 0x18), branch(runes.LIFT - 0x18, runes.SELECTED))
        self.assertEqual(word(runes.LIFT_QUIET), 0x38600000)                                        # li r3, 0
        # The motorcycle: li r3, 45 ; bl message ; li r3, 0 ; b to the epilogue.
        bike = 0x02D13410
        self.assertEqual(word(bike), 0x38600000 | runes.CANNOT_USE_HERE)
        self.assertEqual(word(bike + 4), branch(bike + 4, runes.SHOW_MESSAGE))
        self.assertEqual(word(bike + 12), branch(bike + 12, runes.LIFT_REFUSED, 0))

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


class DeliveryTests(unittest.TestCase):
    """A regional rune's delivery: the rune at its first copy of any region, nothing more after."""

    def test_the_first_copy_gives_the_rune_and_the_next_ones_nothing(self):
        from botw_client.delivery_plan import MutationKind, compile_delivery_plan
        first = compile_delivery_plan("Magnesis (Hebra)", 0)
        rune = compile_delivery_plan("Magnesis", 0)
        self.assertEqual((first.item_name, first.steps), ("Magnesis (Hebra)", rune.steps))
        again = compile_delivery_plan("Magnesis (Akkala)", 1)
        self.assertEqual([[m.kind for m in step.mutations] for step in again.steps],
                         [[MutationKind.ALREADY_OWNED]])
        bomb = compile_delivery_plan("Remote Bomb (Faron)", 0)
        self.assertEqual(bomb.steps, compile_delivery_plan("Progressive Remote Bomb", 0).steps)

    def test_an_upgrade_is_its_progressive_runes_second_copy(self):
        from botw_client.delivery_plan import MutationKind, compile_delivery_plan
        for upgrade, rune in (("Remote Bomb+", "Progressive Remote Bomb"), ("Stasis+", "Progressive Stasis")):
            plan = compile_delivery_plan(upgrade, 0)
            self.assertEqual(plan.steps, compile_delivery_plan(rune, 1).steps)
            self.assertIn(MutationKind.RUNE_POWER_UP, [m.kind for m in plan.steps[0].mutations])

    def test_their_entries_only_in_the_packs_of_a_seed_with_the_option(self):
        from botw_patch.delivery_flow import compile_native_entries, delivery_catalog, host_of, QUIET_FLOW
        plain, _ = compile_native_entries()
        regional, _ = compile_native_entries(regional_runes=True)
        names = {entry.item_name for entry in regional} - {entry.item_name for entry in plain}
        self.assertEqual(len(names), 62)
        self.assertEqual([entry for entry in regional if entry.item_name not in names], plain)
        catalog = delivery_catalog(regional_runes=True)["items"]
        self.assertEqual(sorted(catalog["Cryonis (Lake)"]["variants"]), ["0", "1"])
        self.assertEqual(sorted(catalog["Stasis+"]["variants"]), ["default"])
        owned = [entry for entry in regional if entry.item_name == "Cryonis (Lake)" and entry.progressive_tier == 1]
        self.assertEqual(len(owned), 1)
        self.assertEqual(host_of(owned[0]), QUIET_FLOW)     # no window, the entry only commits
        self.assertNotIn("Cryonis (Lake)", delivery_catalog()["items"])

    def test_a_runes_first_copy_after_its_plus_gives_both(self):
        from botw_patch.delivery_flow import QUIET_FLOW, delivery_catalog
        catalog = delivery_catalog(regional_runes=True)["items"]
        for copy, flag in (("Remote Bomb (Hebra)", "IsGet_Obj_RemoteBombLv2"), ("Stasis (Lake)", "IsGet_Obj_StopTimerLv2")):
            rune, plus = catalog[copy]["variants"]["upgraded"]
            # The rune as its first copy gives it, under entries of its own.
            first = catalog[copy]["variants"]["0"][0]
            self.assertNotEqual(rune["entry"], first["entry"])
            self.assertEqual({**rune, "entry": "", "quiet_entry": ""},
                             {**first, "entry": "", "quiet_entry": "", "step_count": 2, "cursor_delta": 1})
            self.assertEqual((plus["flow"], plus["cursor_delta"], plus["mutations"][0]["target"]), (QUIET_FLOW, 255, flag))
            self.assertEqual(plus["mutations"][0]["kind"], "set_bool")
        self.assertNotIn("upgraded", catalog["Cryonis (Lake)"]["variants"])

    def test_the_copies_are_counted_by_rune_every_region_together(self):
        from types import SimpleNamespace
        from botw_client.items import delivery_key, load_item_map
        from botw_client.runtime import BotwClientRuntime
        mapping = load_item_map()
        self.assertEqual(delivery_key(mapping, "Stasis (Hebra)"), "Progressive Stasis")
        self.assertEqual(delivery_key(mapping, "Stasis+"), "Stasis+")
        self.assertEqual(delivery_key(mapping, "Hylian Shield"), "Hylian Shield")
        received = dict(enumerate(["Magnesis (Hebra)", "Cryonis (Lake)", "Magnesis (Akkala)", "Magnesis (Hebra)"]))
        runtime = SimpleNamespace(game=SimpleNamespace(item_map=mapping),
                                  ap=SimpleNamespace(received_items=received, item_name=lambda name: name))
        counts = [BotwClientRuntime._received_before(runtime, index, name) for index, name in received.items()]
        self.assertEqual(counts, [0, 0, 1, 2])


class MaskTests(unittest.TestCase):
    """The mask the client writes: every rune but those received for Link's region."""

    @classmethod
    def setUpClass(cls):
        from botw_client.items import load_item_map
        cls.map = load_item_map()

    def test_a_rune_works_only_in_the_regions_it_was_received_for(self):
        from botw_client.regional_runes import REFUSABLE, allowed, mask
        received = ["Magnesis (Hebra)", "Remote Bomb (Hebra)", "Cryonis (Lake)", "Stasis+", "Hylian Shield"]
        self.assertEqual(REFUSABLE, 0b11111)
        self.assertEqual(allowed(received, "Hebra", self.map), ["Magnesis (Hebra)", "Remote Bomb (Hebra)"])
        self.assertEqual(mask(received, "Hebra", self.map), 1 << 3 | 1 << 4)      # Stasis, Cryonis refused
        self.assertEqual(mask(received, "Lake", self.map), 0b01111)               # Cryonis alone
        self.assertEqual(mask(received, "Akkala", self.map), REFUSABLE)
        self.assertEqual(mask(received, None, self.map), REFUSABLE)               # no region known yet

    def test_the_regions_are_those_of_the_towers_areas(self):
        from botw_client.regional_runes import regional_items
        from tools.map_regions import LOCATIONS
        towers = {row["region"] for row in json_rows(LOCATIONS) if "Tower" in row["category"].split("|")}
        self.assertEqual({region for _, region in regional_items(self.map).values()}, towers)

    def test_the_line_names_the_runes_of_the_region(self):
        from botw_client.regional_runes import line
        self.assertEqual(line("Hebra", ["Magnesis (Hebra)", "Cryonis (Hebra)"]), "{1}Hebra{/}: Magnesis, Cryonis")
        self.assertEqual(line("Lake", []), "{1}Lake{/}: no rune works here")

    def test_the_client_plays_the_seeds_of_the_option(self):
        from botw_client.compatibility import CLIENT_SCHEMAS
        self.assertIn(24, CLIENT_SCHEMAS)
        source = inspect.getsource(__import__("botw_client.runtime", fromlist=["x"]))
        self.assertIn('asyncio.create_task(self._rune_loop(), name="BOTW regional runes")', source)
        self.assertIn("runes.cancel()", source)


def json_rows(path):
    import json
    return json.loads(Path(path).read_text(encoding="utf-8"))
