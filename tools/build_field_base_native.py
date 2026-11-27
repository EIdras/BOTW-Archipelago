"""Every field of the cave is addressed through its own high half. The last stage
of the native build, in every pack, after all the others.

The cave's code reaches its fields with one base for all of them:
``lis r11, apTick@ha`` and then ``field@l(r11)``. That is right only while every
field has the same ``@ha`` as apTick. Cemu places the cave after the caves of the
packs loaded before it (256-byte steps), so with other mods the field block can
straddle an address whose low half is 0x8000. The fields past it then have a
``@ha`` one higher, and ``field@l(r11)`` lands 0x10000 lower, in other code.
Measured in a player's logs: the cave at 0x018a6200, apResolveN written at
0x0189863c, inside the EventRequest cave, and "invalid pointer resolver".

Cemu's ``.align`` stops at 255, so the block cannot be aligned. This stage puts
``lis rN, field@ha`` before each access whose register does not already hold that
field's half: each address is then right wherever the cave lands. The stages
before it keep their anchors (``field@l(r11)`` is unchanged).
"""
from __future__ import annotations

import re

LABEL = re.compile(r"^\s*[A-Za-z_][A-Za-z0-9_]*:")
INSTRUCTION = re.compile(r"^(\s*)([a-z][a-z0-9.+-]*)\s+(.*)$")
HIGH = re.compile(r"^(r\d+),\s*([A-Za-z_]\w*)@ha$")
MEMORY = re.compile(r"([A-Za-z_]\w*)@l\((r\d+)\)")
ADD_LOW = re.compile(r"^r\d+,\s*(r\d+),\s*([A-Za-z_]\w*)@l$")
# Instructions whose first operand is read, not written.
READS_FIRST = ("st", "cmp", "b", "mt", "tw", "dcb", "icb")
# A call or a raw word may change any register.
CALLS = {"bl", "bla", "bctrl", "blrl"}


def _accesses(op: str, args: str) -> list[tuple[str, str]]:
    """(field, base register) of each low-half use in one instruction."""
    found = [(field, reg) for field, reg in MEMORY.findall(args)]
    match = ADD_LOW.match(args) if op == "addi" else None
    if match:
        found.append((match.group(2), match.group(1)))
    return found


def _walk(text: str, inserting: bool = False):
    """Yield (index, line, indent, accesses, held): held maps each register to
    the field whose high half it holds before the line, as far as straight-line
    code shows; a label or a call forgets everything. inserting: as if each
    access had its high half loaded just before it."""
    held: dict[str, str] = {}
    for index, line in enumerate(text.split("\n")):
        code = line.split(";", 1)[0].rstrip()
        if not code.strip() or code.lstrip().startswith("[") or "=" in code:
            if code.lstrip().startswith("["):
                held = {}
            continue
        if LABEL.match(code):
            held = {}
            continue
        match = INSTRUCTION.match(code)
        if not match:
            continue
        indent, op, args = match.groups()
        if op.startswith("."):
            if op == ".int":
                held = {}
            continue
        accesses = _accesses(op, args)
        yield index, line, indent, accesses, dict(held)
        if inserting:
            held.update((reg, field) for field, reg in accesses)
        if op in CALLS:
            held = {}
            continue
        high = HIGH.match(args) if op == "lis" else None
        if high:
            held[high.group(1)] = high.group(2)
            continue
        first = args.split(",", 1)[0].strip()
        if not op.startswith(READS_FIRST) and re.fullmatch(r"r\d+", first):
            held.pop(first, None)


def ungoverned(text: str) -> list[tuple[int, str, str]]:
    """(line number, field, register) of each low-half use whose register is not
    loaded with that field's high half just before it."""
    return [(index + 1, field, reg) for index, _, _, accesses, held in _walk(text)
            for field, reg in accesses if held.get(reg) != field]


def patch_injection(text: str) -> str:
    lines = text.split("\n")
    inserts: dict[int, list[str]] = {}
    for index, _, indent, accesses, held in _walk(text, inserting=True):
        regs = {reg for _, reg in accesses}
        for field, reg in accesses:
            if held.get(reg) == field:
                continue
            if sum(1 for _, r in accesses if r == reg) > 1 or len(regs) != len(accesses):
                raise ValueError(f"line {index + 1}: two fields on one base")
            inserts.setdefault(index, []).append(f"{indent or '    '}lis   {reg}, {field}@ha")
    out = []
    for index, line in enumerate(lines):
        out.extend(inserts.get(index, ()))
        out.append(line)
    result = "\n".join(out)
    left = ungoverned(result)
    if left:
        raise ValueError(f"field addressing left shared: {left[:3]}")
    return result
