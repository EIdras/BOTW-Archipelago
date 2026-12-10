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
* A second hook, where L raises the slate for Magnesis, Stasis or Cryonis: when the gate
  said no and the mask refuses the rune in hand, the game shows "You can't use that here"
  as it does for the motorcycle. The game's own refusal of a rune the mask allows stays
  silent.
* A third hook for the bombs, which L takes out from the player's state (0x02d9984c), not
  from the slate: it asks "round bomb in hand and usable?", then the cube, and leaves when
  both say no. There, a bomb in hand that the mask refuses shows the same message, once per
  press, also when a bomb of the type is already out (L then cannot detonate it).
* The client writes the mask (tools/cemu/mailbox.py, rune_mask) from the runes received
  for Link's region. The fields follow apCenterClosed, at fixed offsets of the cave.

Tested in the lab with the same hook (lab/tools/build_rune_deny.py, 30/11): no crash; a
refusal closes Magnesis' aim, Stasis' and Cryonis' modes (frozen objects and pillars
stay), and a placed bomb no longer detonates while its type is refused. The bombs' hook
was measured in the lab first (lab/tools/build_bomb_deny.py, 10/12): one pass per press of
L, the other runes pass there too and stay silent, no crash.
"""
from __future__ import annotations

MAGIC = 0x52474E31      # "RGN1"
GATE = 0x02A2D814
MFLR_R0 = 0x7C0802A6
# L raising the slate (0x02d12fc0) for Magnesis, Stasis, Cryonis and the camera: the gate's answer
# is tested at LIFT, `beq` to the silent refusal. The motorcycle's refusal shows message 45 first.
LIFT = 0x02D1343C
BEQ_QUIET = 0x41820158          # beq 0x02d13594
LIFT_QUIET = 0x02D13594         # li r3, 0, then the epilogue
LIFT_REFUSED = 0x02D13598       # the epilogue, r3 kept
SELECTED = 0x02A2D71C           # (manager) -> the rune in hand, the N the gate was given
SHOW_MESSAGE = 0x030731EC
CANNOT_USE_HERE = 45            # MainScreen_00 0064
# L with a bomb (0x02d9984c, the player's state): 0x02d33b3c / 0x02d33b54 answer "round / cube bomb in
# hand and usable?" (the gate); when both say no, BOMB_NONE's `beq` leaves silently, r3 = 0.
BOMB_NONE = 0x02D998DC
BEQ_BOMB_QUIET = 0x418204DC     # beq 0x02d99db8
BOMB_QUIET = 0x02D99DB8         # the epilogue
MANAGER = 0x10463798            # *MANAGER = the rune manager, as 0x02d33b3c reads it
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

apRuneLift:                      ; 0x{LIFT:08x}, L raised the slate: r3 = the gate's answer, r29 = the manager
    cmpwi r3, 0
    bne   apRuneLiftUsable
    mr    r3, r29
    bl    0x{SELECTED:08x}             ; the rune the gate was asked about
    cmplwi r3, 31
    bgt   apRuneLiftQuiet
    lis   r12, apRuneMask@ha
    lwz   r12, apRuneMask@l(r12)
    .int 0x7D8C1C30              ; srw r12, r12, r3
    .int 0x718C0001              ; andi. r12, r12, 1
    beq   apRuneLiftQuiet
    li    r3, {CANNOT_USE_HERE}                 ; "You can't use that here", as for the motorcycle (0x02d13410)
    bl    0x{SHOW_MESSAGE:08x}
    li    r3, 0
    b     0x{LIFT_REFUSED:08x}
apRuneLiftQuiet:
    b     0x{LIFT_QUIET:08x}             ; refused by the game itself: silent, as before
apRuneLiftUsable:
    b     0x{LIFT + 4:08x}

apRuneBomb:                      ; 0x{BOMB_NONE:08x}, L and no bomb in hand usable: r3 = the cube's answer
    cmpwi r3, 0
    bne   apRuneBombUsable
    lis   r3, 0x{MANAGER >> 16:04X}
    lwz   r3, 0x{MANAGER & 0xFFFF:04X}(r3)
    bl    0x{SELECTED:08x}             ; the rune in hand
    cmplwi r3, 1
    bgt   apRuneBombQuiet        ; not a bomb: the slate's hook speaks for the others
    lis   r12, apRuneMask@ha
    lwz   r12, apRuneMask@l(r12)
    .int 0x7D8C1C30              ; srw r12, r12, r3
    .int 0x718C0001              ; andi. r12, r12, 1
    beq   apRuneBombQuiet
    li    r3, {CANNOT_USE_HERE}                 ; "You can't use that here", as at the slate
    bl    0x{SHOW_MESSAGE:08x}
apRuneBombQuiet:
    li    r3, 0                  ; as before: no bomb usable
    b     0x{BOMB_QUIET:08x}
apRuneBombUsable:
    b     0x{BOMB_NONE + 4:08x}

0x{GATE:08x} = b apRuneGate
0x{LIFT:08x} = b apRuneLift
0x{BOMB_NONE:08x} = b apRuneBomb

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
