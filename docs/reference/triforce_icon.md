# The Triforce Piece's animated icon

In the packs of a seed with Triforce Pieces, the piece has an animated icon in the inventory and the get window, as the
Champions' abilities and the Spirit Orb have: a gold aura with a soft glow in the shape of the triangle, and the
piece on it. Once the player holds the pieces the seed asks for, the inventory and the get window add an effect: outlines of the
triangle that grow from it and fade, and flames going from gold to white.

The threshold is the triforce goal's pieces (`goal_triforce_pieces`) with that goal, otherwise the sanctum's
(`sanctum_triforce_pieces`); it is written into the pack when it is built.

## How the game draws an animated icon

Fourteen items have no `.sbitemico` in the inventory: the four Champions' abilities and their "+" versions, the
Spirit Orb, the four seals of the Champions' Ballad and the travel medallion. A part of the screen draws each of
them, an animated layout (`Bootup.pack > Layout/Common.sblarc`). Three tables of the executable list them, each with
room for 14 entries:

| Table | Address | Content |
|---|---|---|
| A | `0x105494e4` | the item names; `0x03084ea8` name -> id, `0x03084fb4` "is an aura item" (id <= 13) |
| B of `PauseMenu_00` | `0x1046b270` | id -> the inventory's part |
| B of `MessageGet_00` | `0x1046ae14` | id -> the get window's part |

The inventory gives an aura item's slot no `.sbitemico`: it moves the item's part onto the slot and shows it. The
part's animations are `In`, `Loop` and, for the Champions, `Check`. The inventory plays `Check` when the game
decides (`setCheck` `0x02e6c858`, called at `0x02fee590` with `PouchItem::mEquipped`). Only the inventory and the
get window read these tables (every call to `0x03084ea8` and `0x03084fb4` is in their code). The one other user
of the id is the Champions' recharge (`0x0307bb18`), which handles ids 0-3 and 10-13 and treats any other id as
the orb's.

## What the pack changes

**The native patch** (`botw_patch/triforce_aura.py`, `native()`, the patch group `BOTW_AP_TriforceAura_V208`):
- moves the three tables into its code cave with a 15th entry, `Obj_APTriforcePiece` -> `Pa_IconAPTriforce_00`.
  The game's own initialisers still fill entries 0-13;
- makes every count, loop bound and handle allocation go from 14 to 15 (27 instructions, each checked against
  the executable by `tests/test_triforce_aura.py`);
- hooks the inventory's two `setCheck` calls and the get window's two. `setCheck(on)` takes `Check` to its first
  frame and `setCheck(off)` to its last. The piece's `Check` shows the effect at its last frame only, so for the
  piece's handle `Check` goes off once the slot's quantity (`PouchItem::mValue`) reaches the threshold, and stays
  on below it. Where the game forces `Check` off, the piece's stays on: no effect there. The get window sets an
  aura item's `Check` on as it opens (`0x02fd0c6c`), where the Champions' flames burn, then to
  `isHeroSoulEnabled(name)` when it updates (`0x02fcf420`); for the piece, the pieces in the pouch decide both
  (`PauseMenuDataMgr::getItemCount`, `0x02eaf158`).

**The resources** (`patch_archive()`, called by `tools/build_resources_from_source.py`):
- `PauseMenu_00` and `MessageGet_00` get the part `Pa_IconAPTriforce_00`, a copy of the orb's;
- its layout `PaAPTriforceEf_00` is the orb's (`PaAkashiEf_00`) in gold, with the sphere and the round halos
  hidden. The Hylian crest becomes a glow in the shape of the piece, with the piece's icon on it;
- the node `N_Goal_00` behind the crest holds three wave outlines and Urbosa+'s flames (`PaEiketuEfYDLC_00`, in
  the update), smaller and fainter. Their materials are copied, and their colours are animated between gold and
  white;
- `Loop` is the orb's in gold, plus the waves' and the flames' curves. `Check` is Daruk's: its curve from 0 to
  255 goes on `N_Goal_00`;
- three 128 px textures are computed from `assets/wiiu/Obj_APTriforcePiece.sbitemico`: the piece, its glow and
  its outline. The archive grows by about 240 KB; the resource size table is recomputed.

**Always together.** The patch without the part would look for a part the screens lack. Both come from the same
condition, and `unusable()` checks first that the part can be built on the game's files as the graphic packs lay
them. When a player's mod has changed the screens or the parts it copies, the pack has neither, and the piece keeps
its plain icon. The patch's addresses are in `our_addresses()` (`tools/player_packs.py`), so a player's pack that
patches them is refused.

## Changing it

The look is data: colours, sizes, speeds and textures are the constants at the top of `botw_patch/triforce_aura.py`.
Nothing renders a layout outside the game: check every change in Cemu. The lab scripts it comes from, and the
measurements, are not published.
