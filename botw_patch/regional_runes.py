"""Runes refused where they were not received (the world's regional_runes option).

* Native, a stage of the injection, only in the packs of a seed with the option, so that
  the others keep their identity. Every rune asks the game's own gate 0x02a2d814(manager,
  N, player) "is rune N usable now?" (0 round bomb, 1 cube bomb, 2 Magnesis, 3 Stasis,
  4 Cryonis, 5 camera, 6 motorcycle, 7 amiibo), every frame for the one in hand and when
  L is pressed (measured with lab/tools/build_rune_probe.py, 30/11). Swimming already
  makes it answer 0: the game then closes the rune's active mode and refuses to open it.
* The hook replaces the gate's first instruction (`mflr r0`, before its frame: r0, r11,
  r12 and cr0 are free at a call). If bit N of apRuneMask is set, the gate answers 0 at
  once and the refusal is counted in apRuneRefused; otherwise it runs as before. A mask
  of 0 refuses nothing.
* The client writes the mask (tools/cemu/mailbox.py, rune_mask) from the runes received
  for Link's region. The fields follow apCenterClosed, at fixed offsets of the cave.

Tested in the lab with the same hook (lab/tools/build_rune_deny.py, 30/11): no crash; a
refusal closes Magnesis' aim, Stasis' and Cryonis' modes (frozen objects and pillars
stay), and a placed bomb no longer detonates while its type is refused.
"""
from __future__ import annotations

MAGIC = 0x52474E31      # "RGN1"
GATE = 0x02A2D814
MFLR_R0 = 0x7C0802A6
# The data block's end, after the held center message's fields (tools/build_center_hold_native.py).
ANCHOR = "apCenterClosed:\n.int 0\n"
SOURCE_FILES = ("botw_patch/regional_runes.py",)

BLOCK = ANCHOR + f"""; --- regional runes (botw_patch/regional_runes.py) ------------------------
; Appended at the END of the block: no existing field moves. On a patch without
; the stage these words are code, whose first is not apRuneMagic's.
apRuneMagic:
.int 0x{MAGIC:08X}
; Bit N set: rune N refused (0x02a2d814's N).
apRuneMask:
.int 0
; The refusals the gate answered.
apRuneRefused:
.int 0

apRuneGate:                      ; 0x{GATE:08x}, the gate's entry: r4 = N
    cmplwi r4, 31
    bgt   apRuneGatePass
    lis   r12, apRuneMask@ha
    lwz   r12, apRuneMask@l(r12)
    .int 0x7D8C2430              ; srw r12, r12, r4
    .int 0x718C0001              ; andi. r12, r12, 1
    beq   apRuneGatePass
    lis   r11, apRuneRefused@ha
    lwz   r12, apRuneRefused@l(r11)
    addi  r12, r12, 1
    stw   r12, apRuneRefused@l(r11)
    li    r3, 0                  ; refused, as while Link swims
    blr
apRuneGatePass:
    .int 0x{MFLR_R0:08X}              ; mflr r0, the gate's own first instruction
    b     0x{GATE + 4:08x}

0x{GATE:08x} = b apRuneGate

"""


def enabled(status: dict | None) -> bool:
    """The slot asks for the runes region by region (the world's regional_runes)."""
    return bool(status and status.get("slot_data", {}).get("regional_runes"))


def patch_injection(text: str) -> str:
    """The injection with the gate's hook, after the center message's fields."""
    if text.count(ANCHOR) != 1:
        raise ValueError("anchor not unique in parent injection: the center message's data end")
    if "apRuneMagic" in text:
        raise ValueError("parent injection already has the regional runes")
    return text.replace(ANCHOR, BLOCK)
