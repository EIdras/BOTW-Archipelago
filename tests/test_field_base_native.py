"""Each field of the cave through its own high half (tools/build_field_base_native.py)."""
from __future__ import annotations

import itertools
import re
import unittest
from unittest import mock

from tools import build_field_base_native as field_base
from tools.build_native_from_source import generate

GROUP = "[BOTW_AP_InjectionTest_V208]"
# Where a player's mods put the cave: the field block straddled 0x018b0000.
STRADDLING = 0x018A6200
CONDITIONAL = re.compile(r"^b(?:eq|ne|lt|gt|le|ge|dnz|dz|so|ns)[+-]?\s+([A-Za-z_]\w*)$")


def layout(text: str) -> tuple[dict[str, int], list[tuple[int, str]]]:
    """Offset of each label in the cave, from its directives and instructions,
    and (offset, label) of each conditional branch."""
    labels, branches, offset, inside = {}, [], 0, False
    for line in text.split("\n"):
        code = line.split(";", 1)[0].strip()
        if code.startswith("["):
            inside = False
            continue
        if code.startswith(".origin"):
            inside = code.endswith("codecave")
            continue
        if not inside or not code or "=" in code:
            continue
        match = re.match(r"^(\w+):\s*(.*)$", code)
        if match:
            labels[match.group(1)] = offset
            code = match.group(2)
        if not code:
            continue
        if code.startswith(".string"):
            body = code[code.index('"') + 1:code.rindex('"')]
            offset += len(body.encode().decode("unicode_escape")) + 1
        elif code.startswith(".align"):
            size = int(code.split()[1], 0)
            offset = -(-offset // size) * size
        else:
            branch = CONDITIONAL.match(code)
            if branch:
                branches.append((offset, branch.group(1)))
            offset += 4
    return labels, branches


def high(address: int) -> int:
    return ((address + 0x8000) >> 16) & 0xFFFF


def low(address: int) -> int:
    value = address & 0xFFFF
    return value - 0x10000 if value & 0x8000 else value


def pairs(text: str) -> list[tuple[str, int, int]]:
    """(field, its offset, offset of the field whose high half the base holds)
    of each access; past a label, the cave's convention: apTick's half."""
    labels, _ = layout(text)
    return [(field, labels[field], labels[held.get(reg, "apTick")])
            for _, _, _, accesses, held in field_base._walk(text) for field, reg in accesses]


def wrong_addresses(text: str, base: int, accesses=None) -> list[str]:
    """Fields an access would miss with the cave at base."""
    return [field for field, offset, held in (accesses or pairs(text))
            if (high(base + held) << 16) + low(base + offset) != base + offset]


class FieldBaseTests(unittest.TestCase):
    def test_every_pack_addresses_each_field_through_its_own_high_half(self):
        for tower, bike, cutscene in itertools.product((False, True), repeat=3):
            with self.subTest(tower_maps=tower, bike_anywhere=bike, cutscene_skip=cutscene):
                files = generate(tower_maps=tower, bike_anywhere=bike, cutscene_skip=cutscene)
                for name, raw in files.items():
                    self.assertEqual(field_base.ungoverned(raw.decode("utf-8")), [], name)

    def test_the_cave_reaches_every_field_wherever_it_lands(self):
        # Cemu hands out the caves in 256-byte steps (RPLLoader_AllocateCodeCaveMem):
        # 256 positions cover every low half, whatever the mods and the OS.
        for options in ({}, {"tower_maps": True, "bike_anywhere": True, "cutscene_skip": True}):
            injection = generate(**options)["runtime/patch_apInject.asm"].decode()
            accesses = pairs(injection)
            self.assertGreater(len(accesses), 1500)
            missed = {base: wrong for base in range(0x01800000, 0x01810000, 0x100)
                      if (wrong := wrong_addresses(injection, base, accesses))}
            self.assertEqual(missed, {}, options)

    def test_the_shared_base_missed_fields_there(self):
        # The cave as the stages before this one leave it: the fault the players met.
        with mock.patch.object(field_base, "patch_injection", lambda text: text):
            shared = generate()["runtime/patch_apInject.asm"].decode()
        self.assertIn("apResolveN", wrong_addresses(shared, STRADDLING))
        self.assertEqual(wrong_addresses(shared, 0x01800000), [])

    def test_conditional_branches_stay_in_range(self):
        text = generate(tower_maps=True, bike_anywhere=True, cutscene_skip=True)["runtime/patch_apInject.asm"]
        labels, branches = layout(text.decode())
        self.assertGreater(len(branches), 400)
        self.assertLess(max(abs(labels[target] - offset) for offset, target in branches), 0x8000)

    def test_the_client_finds_the_owner_block_labels(self):
        # tools/cemu/owned_presentation.py measures the owner code from its source:
        # it must measure it with this stage's instructions.
        from tools.cemu.owned_presentation import layout as owner_layout
        labels, _ = layout(generate()["runtime/patch_apInject.asm"].decode())
        owner, _ = owner_layout(2, retired_guard=True, resource_gate=False, event_gate=False,
                                field_base=True)
        self.assertGreater(len(owner), 50)
        self.assertEqual({name: labels[name] - labels["apOwnedData"] for name in owner},
                         {name: offset - owner["apOwnedData"] for name, offset in owner.items()})

    def test_a_label_or_a_call_forgets_the_base(self):
        source = "\n".join([
            "[G]", ".origin = codecave", "apA:", ".int 0", "apB:", ".int 0", "go:",
            "    lis   r11, apA@ha", "    lwz   r12, apA@l(r11)", "    stw   r12, apB@l(r11)",
            "    stw   r12, apB@l(r11)", "next:", "    lwz   r12, apB@l(r11)",
            "    bl    0x02000000", "    lwz   r12, apB@l(r11)", "    lis   r4, apA@ha",
            "    addi  r4, r4, apA@l", "    blr"])
        patched = field_base.patch_injection(source).split("\n")
        self.assertEqual(sum("lis   r11, apB@ha" in line for line in patched), 3)
        self.assertEqual(sum("lis   r4" in line for line in patched), 1)
        self.assertEqual(field_base.ungoverned("\n".join(patched)), [])


if __name__ == "__main__":
    unittest.main()
