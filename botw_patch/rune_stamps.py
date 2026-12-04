"""The regional runes' map icons: a player's map stamp of type 36 drawn as a rune.

With regional_runes, the client places a map stamp of type 36 by each region's tower for each
rune of the seed (botw_client/rune_stamps.py), its height naming the rune and its state: the
map shows only x and z, and the save keeps y. int(y) & 7 is a slot, rune + 4 * style: the
rune 0 Magnesis, 1 Remote Bomb, 2 Stasis, 3 Cryonis; the style 0 received (green), 1 not yet
(dark). Type 36 (MapStamp09) is a stamp the game never draws.

How the map draws a stamp (Wii U v208): at rest, cell type - 27 of the atlas
Nt_MapStampIconMarge_00 (9 cells of 32 px, the leaf 0x02eea414); under the cursor, a frame of
the animation G_TexPattern_00 of the map icon PaMapIconBtn_00 that 0x02ee1de0 sets for types
27..35, where N_Stamp_00 is shown and P_Stamp_00 / P_StampSh_00 take the stamp's texture and
its shadow. The map's materials tint the textures: each channel from the material's black to
its white (yellow at rest, black to yellow under the cursor): green, yellow, red, never blue.

The native patch: type 36 draws cell 9 + slot and sets frame FRAME + slot; the pool of stamp
icons holds 100 + 60 (the 60 ours), the counter, its "/100" and the stamp menu count the
player's alone; our icons open no "replace / remove" window. The content, in Bootup.pack >
Layout/Common.sblarc: the atlas widened by a cell per slot, a 72 px texture and its shadow per
slot, and the animation's frames FRAME.. for them. Both come together, in the packs of a seed
with regional_runes only: the patch without the content would draw outside the atlas.
"""
from __future__ import annotations

import struct

SOURCE_FILES = ("botw_patch/rune_stamps.py",)
BOOTUP = "Pack/Bootup.pack"
ARCHIVE = "Layout/Common.sblarc"            # inside Pack/Bootup.pack
ANIM = "anim/PaMapIconBtn_00_TexPattern.bflan"
ATLAS = "timg/Nt_MapStampIconMarge_00^f.bflim"
CELL, VANILLA_CELLS = 32, 9                 # the atlas: one cell per type 27..35
VANILLA_FRAMES = 41
# the runes in the order of their number, and their inventory icons
RUNES = (("Magnesis", "Obj_Magnetglove"), ("RemoteBomb", "Obj_RemoteBombBall"),
         ("Stasis", "Obj_StopTimer"), ("Cryonis", "Obj_IceMaker"))
# a style: the texture's channels (times the grey icon) and its alpha; 0 received, 1 not received
STYLES = (((0.0, 1.0, 0.0), 1.0), ((0.25, 0.25, 0.25), 0.6))
SLOTS = len(RUNES) * len(STYLES)            # 8: the 3 low bits of int(y)
BITS = 3
SIZE, FILL = 72, 60                         # the vanilla stamps' textures: 72 px, the icon ~60
OUTLINE = 1                                 # px, at rest
TYPE, FRAME = 36, 42                        # frames FRAME..FRAME + 7, one per slot
PANES = ("N_Stamp_00", "N_DungeonDLC_00", "P_Stamp_00", "P_StampSh_00")

# --- the native patch -------------------------------------------------------------------
NATIVE_GROUP = "BOTW_AP_RuneStamps_V208"
MODULE = 0x6267BFD0                         # moduleMatches of the v208 executable, in every version
OURS = 60                                   # 4 runes x 15 regions
PLAYERS = 100                               # the player's stamps
HOOK = 0x02EE1DEC                           # the hover frame: addi r10, r4, -0x1b
RESUME = 0x02EE1E48                         # after the cases' bctrl
CELL_HOOK = 0x02EEA428                      # the atlas cell (leaf 0x02eea414): addi r3, r12, -0x1b
CELL_BACK = 0x02EEA42C                      # addi r1, r1, 0x18
PROTECT = 0x02EE5110                        # A on a hovered icon (r31): lwz r7, 0x2c(r31)
PROTECT_SKIP = 0x02EE53C4                   # the function's end, no window
POOL = 0x02E9F2C0                           # the pool's size, the maximum of category 28
LEFT = 0x02EA8B64                           # the counter: pool size - icons in use
CAN = 0x02EA83BC                            # the stamp menu: a free icon (r11), after its frame
DENOMINATOR = 0x02F2D6F0                    # the counter's "/100": the pool's size
# address -> (the game's word, the patch); checked against the executable by the tests.
SITES = {
    HOOK: (0x3944FFE5, "bl apStampRune"),
    CELL_HOOK: (0x386CFFE5, "b apStampCell"),
    PROTECT: (0x80FF002C, "b apStampProtect"),
    POOL: (0x38000064, f"li r0, {PLAYERS + OURS}"),
    LEFT: (0x80030468, "b apStampLeft"),
    CAN: (0x7D635B78, "b apStampCan"),
    DENOMINATOR: (0x4BF7B4CD, f"li r3, {PLAYERS}"),
}
# words the code relies on around the sites
CONTEXT = {RESUME: 0x807E0018, CELL_BACK: 0x38210018, 0x02EEA418: 0x81830008,
           0x02EE5114: 0x54E8BFFF, 0x02EA835C: 0x7C6A1B78, 0x02EA83B8: 0x38210008}


def _go(address: int) -> list[str]:
    return [f"lis r12, 0x{address >> 16:04x}", f"ori r12, r12, 0x{address & 0xffff:04x}", "mtctr r12", "bctr"]


def native() -> str:
    """The patch group: the cell, the hover frame, the player's count, the protection."""
    lines = [f"[{NATIVE_GROUP}]", f"moduleMatches = 0x{MODULE:08X}",
             "; The regional runes' map icons: a stamp of type 36 drawn as the rune its height names",
             "; (botw_patch/rune_stamps.py).",
             ".origin = codecave", ".align 8",
             "apStampScratch:", ".int 0", ".int 0",
             "apStampFrames:", *[f".float {FRAME + k}.0" for k in range(SLOTS)],
             "; the atlas cell (r3 the icon, r12 the type, the leaf's frame of 0x18 open)",
             "apStampCell:", f"cmpwi r12, {TYPE}", "beq apStampCellOurs",
             "addi r3, r12, -0x1b", *_go(CELL_BACK),
             "apStampCellOurs:",
             "lwz r12, 8(r3)", "lfs f0, 0x1c(r12)", "fctiwz f0, f0", "stfd f0, 0x10(r1)",
             "lwz r12, 0x14(r1)", f"rlwinm r12, r12, 0, {32 - BITS}, 31", "addi r3, r12, 9", *_go(CELL_BACK),
             "; the hover frame (r31 the stamp node, r3 the icon), set as the vanilla cases set theirs",
             "apStampRune:", f"cmpwi r4, {TYPE}", "beq apStampRuneOurs",
             "addi r10, r4, -0x1b", "blr",
             "apStampRuneOurs:",
             "lfs f0, 0x1c(r31)", "fctiwz f0, f0",
             "lis r11, apStampScratch@ha", "addi r11, r11, apStampScratch@l",
             "stfd f0, 0(r11)", "lwz r12, 4(r11)", f"rlwinm r12, r12, 2, {30 - BITS}, 29",
             "lis r11, apStampFrames@ha", "addi r11, r11, apStampFrames@l", "lfsx f1, r11, r12",
             "lwz r12, 0x14(r3)", "lwz r0, 0xbc(r12)", "mtctr r0", "bctrl", *_go(RESUME),
             "; r12 = 100 - the player's stamps in use (r3 the map's stamp object; keeps r11)",
             "apStampPlayers:",
             "lwz r8, 0x468(r3)", "lwz r9, 0x470(r3)", f"li r12, {PLAYERS}",
             "apStampPlayersLoop:",
             "cmpwi r8, 0", "beq apStampPlayersDone", "addi r8, r8, -1",
             "lwz r10, 0(r9)", "addi r9, r9, 4",
             "lwz r6, 0x2c(r10)", "rlwinm r6, r6, 0, 27, 27", "cmpwi r6, 0", "beq apStampPlayersLoop",
             "lwz r6, 0xc(r10)", f"cmpwi r6, {TYPE}", "beq apStampPlayersLoop",
             "addi r12, r12, -1", "b apStampPlayersLoop",
             "apStampPlayersDone:", "blr",
             "; the counter (a leaf, r3 the object)",
             "apStampLeft:", "mflr r11", "bl apStampPlayers", "mtlr r11", "mr r3, r12", "blr",
             "; the stamp menu: a free icon and a stamp of the player's left (r10 the object)",
             "apStampCan:",
             "li r3, 0", "cmpwi r11, 0", "beq apStampCanDone",
             "mflr r11", "mr r3, r10", "bl apStampPlayers", "mtlr r11",
             "li r3, 0", "cmpwi r12, 0", "blt apStampCanDone", "beq apStampCanDone", "li r3, 1",
             "apStampCanDone:", "blr",
             "; our icons open no \"replace / remove\" window",
             "apStampProtect:", "lwz r7, 0xc(r31)", f"cmpwi r7, {TYPE}", "beq apStampProtectSkip",
             "lwz r7, 0x2c(r31)", *_go(PROTECT + 4),
             "apStampProtectSkip:", *_go(PROTECT_SKIP), ""]
    lines += [f"0x{address:08X} = {patch}" for address, (_, patch) in SITES.items()]
    return "\n".join(lines) + "\n"


def patch_injection(text: str) -> str:
    """The injection with the rune stamps' patch group before its own: the injection's group
    stays the last one, where the message stage appends."""
    if NATIVE_GROUP in text:
        raise ValueError("parent injection already has the rune stamps")
    return native() + "\n" + text


# --- textures ---------------------------------------------------------------------------

def resample(rgba, width: int, height: int):
    """Area average, alpha weighted (no dark fringe on transparent edges)."""
    import numpy as np

    def weights(n_in: int, n_out: int):
        edges = np.linspace(0, n_in, n_out + 1)
        k = np.arange(n_in)[None, :]
        w = np.clip(np.minimum(edges[1:, None], k + 1) - np.maximum(edges[:-1, None], k), 0, None)
        return w / w.sum(1, keepdims=True)

    wy, wx = weights(rgba.shape[0], height), weights(rgba.shape[1], width)
    alpha = rgba[..., 3].astype(np.float64) / 255
    premultiplied = rgba[..., :3].astype(np.float64) * alpha[..., None]
    out_alpha = wy @ alpha @ wx.T
    out = np.einsum("yi,ijc,xj->yxc", wy, premultiplied, wx)
    out = np.where(out_alpha[..., None] > 0, out / np.maximum(out_alpha, 1e-9)[..., None], 0)
    return np.dstack([np.clip(np.round(out), 0, 255), np.round(out_alpha * 255)]).astype(np.uint8)


def rune_rgba(icon_raw: bytes, size: int, fill: int):
    """The rune's inventory icon, trimmed, `fill` px on a transparent `size` px square."""
    import numpy as np
    import oead
    from tools.bitemico import Icon
    icon = Icon(oead.yaz0.decompress(icon_raw) if icon_raw[:4] == b"Yaz0" else icon_raw)
    rgba = np.frombuffer(bytes(icon.read_rgba()), np.uint8).reshape(icon.height, icon.width, 4)
    ys, xs = np.nonzero(rgba[..., 3] > 8)
    rgba = rgba[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = rgba.shape[:2]
    across = fill * w // h                  # the longer side at `fill`, the ratio kept
    width, height = (across, fill) if across <= fill else (fill, fill * h // w)
    small = resample(rgba, width, height)
    canvas = np.zeros((size, size, 4), np.uint8)
    top, left = (size - height) // 2, (size - width) // 2
    canvas[top:top + height, left:left + width] = small
    return canvas


def grey(rgba):
    """The icon's luminance, its brightest pixel white, the alpha kept."""
    import numpy as np
    out = rgba.copy()
    lum = rgba[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    top = lum[rgba[..., 3] > 8].max()
    out[..., :3] = np.clip(lum / top * 255, 0, 255).astype(np.uint8)[..., None]
    return out


def styled(rgba, style: int):
    """A grey icon in `style`: its channels and alpha scaled."""
    import numpy as np
    channels, alpha = STYLES[style]
    out = rgba.copy()
    lum = rgba[..., :3].astype(np.float32) / 255
    out[..., :3] = (lum * np.array(channels, np.float32) * 255).astype(np.uint8)
    out[..., 3] = (rgba[..., 3].astype(np.float32) * alpha).astype(np.uint8)
    return out


def grown(alpha, width: int):
    """The alpha spread `width` px every way."""
    import numpy as np
    out = alpha.copy()
    for dy in range(-width, width + 1):
        for dx in range(-width, width + 1):
            out = np.maximum(out, np.roll(np.roll(alpha, dy, 0), dx, 1))
    return out


def outlined(rgba, width: int):
    """The icon over a black silhouette `width` px wider, as the vanilla cells are drawn."""
    import numpy as np
    alpha = rgba[..., 3].astype(np.float32) / 255
    out = np.zeros_like(rgba)
    out[..., :3] = (rgba[..., :3].astype(np.float32) * alpha[..., None]).astype(np.uint8)
    out[..., 3] = (np.maximum(alpha, grown(alpha, width)) * 255).astype(np.uint8)
    return out


def texture_names(rune: int, style: int) -> tuple[str, str]:
    """The hover textures of a slot: the rune, its shadow (one per alpha)."""
    return (f"Nt_APStampRune{rune}L_{style:02d}^s",
            f"Nt_APStampRune{rune}ShL_{round(STYLES[style][1] * 10):02d}^s")


def slots() -> list[tuple[int, int]]:
    """(rune, style) in the order of int(y) & 7 = rune + 4 * style."""
    return [(i % len(RUNES), i // len(RUNES)) for i in range(SLOTS)]


def atlas_texture(vanilla: bytes, icons: dict[str, bytes]) -> bytes:
    """The map's stamp atlas with a cell per slot after its 9 (cell 9 + slot)."""
    import numpy as np
    from botw_patch.hud_layout import write_flim
    from tools import uitex
    old = uitex.decode(vanilla)
    height, width = old.shape[:2]
    if (width, height) != (CELL * VANILLA_CELLS, CELL):
        raise ValueError(f"atlas {width}x{height}: {VANILLA_CELLS} cells of {CELL} px expected")
    new = np.zeros((height, width + CELL * SLOTS, 4), np.uint8)
    new[:, :width] = old
    for rune, (_, icon) in enumerate(RUNES):
        base = grey(rune_rgba(icons[icon], CELL, CELL - 8))
        for style in range(len(STYLES)):
            at = width + CELL * (rune + len(RUNES) * style)
            new[:, at:at + CELL] = outlined(styled(base, style), OUTLINE)
    return write_flim(new.shape[1], height, np.ascontiguousarray(new).tobytes())


def rune_textures(icon_raw: bytes, style: int) -> tuple[bytes, bytes]:
    """The hover texture of a slot (the map tints it, as at rest) and its shadow, a white
    silhouette a little wider, as the vanilla shadows."""
    import numpy as np
    from botw_patch.hud_layout import write_flim
    canvas = styled(grey(rune_rgba(icon_raw, SIZE, FILL)), style)
    shadow = np.zeros_like(canvas)
    shadow[..., :3] = 255
    shadow[..., 3] = grown(canvas[..., 3], 2)
    return write_flim(SIZE, SIZE, canvas.tobytes()), write_flim(SIZE, SIZE, shadow.tobytes())


# --- the animation ----------------------------------------------------------------------

def _sections(raw: bytes):
    from botw_patch.triforce_aura import file_sections
    return list(file_sections(raw))


def _pai1(raw: bytes) -> int:
    return next(at for magic, at, _ in _sections(raw) if magic == b"pai1")


def pattern_textures(raw: bytes) -> tuple[int, int, list[str], list[bytes]]:
    """(frames, loop, textures, raw entries) of a FLAN's texture pattern."""
    pai = _pai1(raw)
    frames, loop = struct.unpack_from(">HB", raw, pai + 8)
    textures_n, entries_n, entries_at = struct.unpack_from(">HHI", raw, pai + 0xC)
    table = pai + 0x14
    textures = [raw[table + o:raw.index(b"\0", table + o)].decode()
                for o in struct.unpack_from(f">{textures_n}I", raw, table)]
    size = struct.unpack_from(">I", raw, pai + 4)[0]
    offsets = list(struct.unpack_from(f">{entries_n}I", raw, pai + entries_at)) + [size]
    return frames, loop, textures, [raw[pai + offsets[i]:pai + offsets[i + 1]] for i in range(entries_n)]


def write_pai1(frames: int, loop: int, textures: list[str], entries: list[bytes]) -> bytes:
    """A pai1 section: header, texture table, entry offsets, entries."""
    names = b""
    offsets = []
    for texture in textures:
        offsets.append(4 * len(textures) + len(names))
        names += texture.encode() + b"\0"
    table = struct.pack(f">{len(textures)}I", *offsets) + names
    table += b"\0" * (-len(table) % 4)
    entries_at = 0x14 + len(table)
    start = entries_at + 4 * len(entries)
    entry_offsets, body = [], b""
    for entry in entries:
        entry_offsets.append(start + len(body))
        body += entry
    header = b"pai1" + struct.pack(">IHBBHHI", start + len(body), frames, loop, 0,
                                   len(textures), len(entries), entries_at)
    return header + table + struct.pack(f">{len(entries)}I", *entry_offsets) + body


def parse_entry(entry: bytes) -> tuple[str, int, list]:
    """An animation entry: its pane, material flag and tags, each its (index, target, curve,
    step keys)."""
    name = entry[:28].split(b"\0")[0].decode()
    tags = []
    for tag in struct.unpack_from(f">{entry[28]}I", entry, 32):
        found = []
        for e in struct.unpack_from(f">{entry[tag + 4]}I", entry, tag + 8):
            at = tag + e
            keys_n, keys_at = struct.unpack_from(">H", entry, at + 4)[0], struct.unpack_from(">I", entry, at + 8)[0]
            found.append((entry[at], entry[at + 1], entry[at + 2],
                          [struct.unpack_from(">fH", entry, at + keys_at + 8 * k) for k in range(keys_n)]))
        tags.append((entry[tag:tag + 4], found))
    return name, entry[29], tags


def entry_bytes(name: str, material: int, tags: list) -> bytes:
    out = bytearray(name.encode().ljust(28, b"\0") + bytes((len(tags), material, 0, 0)))
    out += b"\0" * (4 * len(tags))
    for k, (magic, tag_entries) in enumerate(tags):
        struct.pack_into(">I", out, 32 + 4 * k, len(out))
        tag = bytearray(magic + bytes((len(tag_entries), 0, 0, 0)) + b"\0" * (4 * len(tag_entries)))
        for j, (index, target, curve, keys) in enumerate(tag_entries):
            struct.pack_into(">I", tag, 8 + 4 * j, len(tag))
            tag += bytes((index, target, curve, 0)) + struct.pack(">HHI", len(keys), 0, 0xC)
            for frame, value in keys:
                tag += struct.pack(">fHH", frame, value, 0)
        out += tag
    return bytes(out)


def rune_animation(raw: bytes) -> bytes:
    """The map icon's texture pattern with frames FRAME.. for the slots: N_Stamp_00 shown,
    N_DungeonDLC_00 hidden (the vanilla shows it from frame 41 on), P_Stamp_00 / P_StampSh_00
    on the slot's textures."""
    frames, loop, textures, entries = pattern_textures(raw)
    pai = _pai1(raw)
    if write_pai1(frames, loop, textures, entries) != raw[pai:pai + struct.unpack_from(">I", raw, pai + 4)[0]]:
        raise ValueError(f"{ANIM}: its pattern does not come back as it was")
    if any(entry_bytes(*parse_entry(e)) != e for e in entries):
        raise ValueError(f"{ANIM}: an entry does not come back as it was")
    if frames != VANILLA_FRAMES:
        raise ValueError(f"{ANIM}: {frames} frames, {VANILLA_FRAMES} expected")
    names = list(dict.fromkeys(f"{n}.bflim" for rune, style in slots() for n in texture_names(rune, style)))
    index = {n: len(textures) + j for j, n in enumerate(names)}
    at = [float(FRAME + i) for i in range(SLOTS)]
    adds = {"N_Stamp_00": [(at[0], 1)], "N_DungeonDLC_00": [(at[0], 0)],
            "P_Stamp_00": [(at[i], index[f"{texture_names(*s)[0]}.bflim"]) for i, s in enumerate(slots())],
            "P_StampSh_00": [(at[i], index[f"{texture_names(*s)[1]}.bflim"]) for i, s in enumerate(slots())]}
    new = []
    for entry in entries:
        name, material, tags = parse_entry(entry)
        if name in adds:
            if len(tags) != 1 or len(tags[0][1]) != 1:
                raise ValueError(f"{ANIM}: {name} is not one curve")
            magic, ((i, target, curve, keys),) = tags[0]
            tags = [(magic, [(i, target, curve, keys + adds.pop(name))])]
        new.append(entry_bytes(name, material, tags))
    if adds:
        raise ValueError(f"{ANIM}: panes not found: {sorted(adds)}")
    pai1 = write_pai1(FRAME + SLOTS, loop, textures + names, new)
    out = bytearray(raw[:struct.unpack_from(">H", raw, 6)[0]])
    for magic, offset, size in _sections(raw):
        out += pai1 if magic == b"pai1" else raw[offset:offset + size]
    struct.pack_into(">I", out, 0xC, len(out))
    return bytes(out)


# --- the archive ------------------------------------------------------------------------

def icons(game) -> dict[str, bytes]:
    """The runes' inventory icons, as the game reads them."""
    return {icon: game.read(f"UI/StockItem/{icon}.sbitemico") for _, icon in RUNES}


def patch_archive(raw_sarc: bytes, rune_icons: dict[str, bytes]) -> tuple[bytes, dict]:
    """Common.sblarc (decompressed SARC) with the rune stamps' atlas, textures and frames."""
    import oead
    archive = oead.Sarc(raw_sarc)
    added = [f"timg/{n}.bflim" for rune, style in slots() for n in texture_names(rune, style)]
    if any(archive.get_file(name) is not None for name in added):
        raise ValueError("the rune stamps are already in the archive")

    def read(name: str) -> bytes:
        found = archive.get_file(name)
        if found is None:
            raise ValueError(f"{ARCHIVE}: {name} missing")
        return bytes(found.data)

    writer = oead.SarcWriter.from_sarc(archive)
    writer.files[ANIM] = rune_animation(read(ANIM))
    writer.files[ATLAS] = atlas_texture(read(ATLAS), rune_icons)
    for rune, style in slots():
        texture, shadow = texture_names(rune, style)
        writer.files[f"timg/{texture}.bflim"], writer.files[f"timg/{shadow}.bflim"] = \
            rune_textures(rune_icons[RUNES[rune][1]], style)
    return bytes(writer.write()[1]), {"animation": ANIM, "atlas": ATLAS,
                                       "added": sorted(dict.fromkeys(added))}


# --- which packs ------------------------------------------------------------------------

def unusable(game) -> str | None:
    """Why the icons cannot be built on the game's files as the packs lay them (a graphic pack
    changed the atlas, the animation or the runes' icons), or None. The native patch and the
    content both follow it: a pack never has one without the other, and the map has no rune icon."""
    import oead
    from botw_patch.resources import unpack
    try:
        archive = oead.Sarc(unpack(game.read(BOOTUP)))
        found = archive.get_file(ARCHIVE)
        if found is None:
            return f"no {ARCHIVE} in {BOOTUP}"
        patch_archive(unpack(bytes(found.data)), icons(game))
    except Exception as error:      # whatever a changed file breaks: no rune icon
        return f"{type(error).__name__}: {error}"
    return None
