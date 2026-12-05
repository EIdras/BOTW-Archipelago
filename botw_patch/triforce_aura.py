"""The Triforce Piece's animated inventory icon: its part, made of the game's own layouts.

Fourteen items of the game (the Champions' abilities, the Spirit Orb, the DLC's) show no
.sbitemico in the inventory and the get window: a part of the screen draws them, an animated
layout. The native patch (tools/build_triforce_aura_native.py) makes Obj_APTriforcePiece a 15th
one, drawn by the part Pa_IconAPTriforce_00; this module adds that part and its layout to
Bootup.pack > Layout/Common.sblarc. Both come together, in the packs of a seed with Triforce
Pieces only: the patch without the part would look for a part the screens lack.

The part (PaAPTriforceEf_00):
* the Spirit Orb's (PaAkashiEf_00, a part of the inventory and of the get window) in gold, its
  sphere and its round halos hidden; the Hylian crest becomes a soft gold glow in the shape of
  the piece, the piece's icon on it; the orb's breathing overlay shows the glow too;
* under N_Goal_00, shown by the part's Check animation when the inventory says so (the native
  patch: the quantity held reaches the seed's goal), three outlines of the triangle that grow
  from it and fade, like Urbosa+'s rings, and Urbosa+'s flames (PaEiketuEfYDLC_00, in the
  update), smaller, fainter, their colours going from gold to white and back.
"""
from __future__ import annotations

from pathlib import Path
import struct

from botw_patch.triforce_piece import TRIFORCE_GOAL
from botw_patch.hud_layout import (_name, _pane, _string, logo_rgba, pane_name, read_layout, shrink,
                                   write_flim, write_layout)

SOURCE_FILES = ("botw_patch/triforce_aura.py",)
ARCHIVE = "Layout/Common.sblarc"            # inside Pack/Bootup.pack
SCREENS = ("blyt/PauseMenu_00.bflyt", "blyt/MessageGet_00.bflyt")
MODEL = "Pa_IconDungeonClear_00"            # the Spirit Orb's part in both screens
PART = "Pa_IconAPTriforce_00"
ORB = "PaAkashiEf_00"
LAYOUT = "PaAPTriforceEf_00"
URBOSA = "PaEiketuEfYDLC_00"
URBOSA_LOOP = f"anim/{URBOSA}_LoopRandom.bflan"
CHECK_MODEL = "anim/PaEiketuEfR_00_Check.bflan"     # Daruk's: N_Check_00 255 -> 0, N_Check_01 0 -> 255
TEMPLATE = "blyt/PaIconChallenge_00.bflyt"           # its one material shows a texture untinted
TEXTURE_SIZE = 128
PIECE_TEXTURE = "Nt_APTriforce_00^l.bflim"
GLOW_TEXTURE = "Nt_APTriforceGlow_00^l.bflim"
WAVE_TEXTURE = "Nt_APTriforceWave_00^l.bflim"
ADDED = (f"blyt/{LAYOUT}.bflyt", f"anim/{LAYOUT}_In.bflan", f"anim/{LAYOUT}_Loop.bflan",
         f"anim/{LAYOUT}_Check.bflan", *(f"timg/{t}" for t in (PIECE_TEXTURE, GLOW_TEXTURE, WAVE_TEXTURE)))

# The gold of the orb.
GOLD = (1.0, 0.80, 0.30)        # channel ratios, the brightest channel at 1
BRIGHTER = 1.4                  # a little brighter than the orb's own colour
CREST = "HyruleMark"
CREST_ALPHA = (45, 110)
CAPTURES = ("P_Capture_00", "P_Capture_01", "P_Capture_02")   # the orb's sphere
HALOS = ("CircleEnv_00", "P_Moya_00", "P_Fuwa_00")             # its round halos
OVERLAY = "P_Overlay_00"
SPARE = "P_EnvGlow_00"          # a glow of the orb's, kept hidden
CHECK_GROUP = "G_Check_00"
LOOP_GROUP = "G_Loop_00"
PIECE = "P_Triforce_00"
GLOW_COLOUR = (255, 210, 90)
GLOW_FILL = 0.48                # the triangle's width in the glow texture
GLOW_SIGMA = 10.0               # blur, texture pixels
TRIANGLE = 80.0                 # the piece's pane: x0.68 (the crest's scale) x0.84 (the icon's fill) = 46 px
GLOW_SIZE = TRIANGLE * 0.84 / GLOW_FILL
ICON_FILL = 0.84                # the triangle's width in the icon

# The goal's effect.
GOAL = "N_Goal_00"
FIRE_ROOT = "N_Check_00"                        # in Urbosa+'s part: its flames, a glow, sparks
FIRE_SKIP = ("N_Ptcl_00", "P_EnvGlow_03")       # its sparks (ours already rise), its round glow
FIRE_MATERIALS = ("P_Fire_00", "P_Fire_06", "P_Fire_01", "P_Fire_02")
FIRE_GOLD = ((255, 150, 20), (255, 215, 90))    # (black, white) of the fire materials
FIRE_WHITE = ((235, 215, 170), (255, 255, 250))
FIRE_PERIOD = 240                               # gold -> white -> gold
FIRE_SCALE, FIRE_ALPHA = 0.6, 150
WAVES = ("P_Wave_00", "P_Wave_01", "P_Wave_02")
WAVE_FILL = 0.75                                # the triangle's width in the wave texture
WAVE_PERIOD, WAVE_START, WAVE_ALPHA = 60, 0.6, 220
WAVE_REACH = 1.6                                # the largest wave, in the piece's widths
LOOP_FRAMES = 480


# --- sections ---------------------------------------------------------------------

def file_sections(raw: bytes):
    """(magic, offset in the file, size) of the sections of a FLYT or a FLAN."""
    at = struct.unpack_from(">H", raw, 6)[0]
    for _ in range(struct.unpack_from(">H", raw, 0x10)[0]):
        size = struct.unpack_from(">I", raw, at + 4)[0]
        yield raw[at:at + 4], at, size
        at += size


def materials(mat: bytes) -> list[bytes]:
    """The material blocks of a mat1 body (offsets from the section start, 8-byte header)."""
    count = struct.unpack_from(">H", mat, 0)[0]
    offsets = struct.unpack_from(f">{count}I", mat, 4)
    ends = list(offsets[1:]) + [len(mat) + 8]
    return [mat[o - 8:e - 8] for o, e in zip(offsets, ends)]


def mat1(blocks: list[bytes]) -> bytes:
    offsets, at = [], 8 + 4 + 4 * len(blocks)
    for b in blocks:
        offsets.append(at)
        at += len(b)
    return struct.pack(">HH", len(blocks), 0) + struct.pack(f">{len(blocks)}I", *offsets) + b"".join(blocks)


def material_name(block: bytes) -> str:
    return block[:0x1c].split(b"\0")[0].decode()


def textures(txl: bytes) -> list[str]:
    count = struct.unpack_from(">H", txl, 0)[0]
    return [txl[4 + o:].split(b"\0")[0].decode() for o in struct.unpack_from(f">{count}I", txl, 4)]


def txl1(names: list[str]) -> bytes:
    raw = [n.encode() + b"\0" for n in names]
    table, at = b"", 4 * len(raw)
    for r in raw:
        table += struct.pack(">I", at)
        at += len(r)
    data = struct.pack(">HH", len(raw), 0) + table + b"".join(raw)
    return data + b"\0" * (-len(data) % 4)


def subtree(sections: list, root: str) -> list:
    """The sections of pane `root` and its children (pan1, pas1 ... pae1)."""
    names = [pane_name(d) if m in (b"pan1", b"pic1", b"prt1") else None for m, d in sections]
    at = names.index(root)
    if at + 1 == len(sections) or sections[at + 1][0] != b"pas1":
        return [sections[at]]
    depth, end = 0, at + 1
    while True:
        depth += {b"pas1": 1, b"pae1": -1}.get(sections[end][0], 0)
        if depth == 0:
            return sections[at:end + 1]
        end += 1


def add_to_group(sections: list, group: str, members: list[str]) -> list:
    out, found = [], False
    for magic, data in sections:
        if magic == b"grp1" and data[:34].split(b"\0")[0].decode() == group:
            count = struct.unpack_from(">H", data, 34)[0]
            data = (data[:34] + struct.pack(">H", count + len(members)) + data[36:]
                    + b"".join(_name(n, 24) for n in members))
            found = True
        out.append((magic, data))
    if not found:
        raise ValueError(f"{LAYOUT}: no group {group}")
    return out


# --- the gold orb -------------------------------------------------------------------

def gold(r: int, g: int, b: int) -> tuple[int, int, int]:
    level = min(255, max(r, g, b) * BRIGHTER)
    return tuple(min(255, round(level * k)) for k in GOLD)


def gold_layout(raw: bytes) -> bytes:
    """The orb's layout, its tinted materials in gold, the crest whiter and more opaque."""
    out = bytearray(raw)
    for magic, at, _ in file_sections(raw):
        if magic == b"mat1":
            for i in range(struct.unpack_from(">H", raw, at + 8)[0]):
                m = at + struct.unpack_from(">I", raw, at + 12 + 4 * i)[0]
                name = raw[m:m + 28].split(b"\0")[0].decode()
                for field, place in (("black", m + 28), ("white", m + 32)):
                    r, g, b = raw[place:place + 3]
                    if name == CREST and field == "white":
                        out[place:place + 3] = bytes(gold(255, 255, 255))
                    elif not r == g == b:
                        out[place:place + 3] = bytes(gold(r, g, b))
        elif magic == b"pic1" and raw[at + 12:at + 36].split(b"\0")[0].decode() == CREST:
            if out[at + 10] != CREST_ALPHA[0]:
                raise ValueError(f"{CREST}: alpha {out[at + 10]}, {CREST_ALPHA[0]} expected")
            out[at + 10] = CREST_ALPHA[1]
    return bytes(out)


def hermite(keys: list[tuple[float, float, float]], frame: float) -> float:
    """A FLAN hermite curve (frame, value, slope per frame) at `frame`."""
    if frame <= keys[0][0]:
        return keys[0][1]
    for (f0, v0, s0), (f1, v1, s1) in zip(keys, keys[1:]):
        if f0 <= frame <= f1:
            if f1 == f0:
                return v1
            span = f1 - f0
            u = (frame - f0) / span
            return ((2 * u**3 - 3 * u**2 + 1) * v0 + (u**3 - 2 * u**2 + u) * s0 * span
                    + (-2 * u**3 + 3 * u**2) * v1 + (u**3 - u**2) * s1 * span)
    return keys[-1][1]


def gold_loop(raw: bytes) -> bytes:
    """The orb's Loop, its colour curves (FLMC black and white r/g/b) gold at each key."""
    out = bytearray(raw)
    for magic, at, _ in file_sections(raw):
        if magic != b"pai1":
            continue
        count, table = struct.unpack_from(">HI", raw, at + 14)
        for c in range(count):
            content = at + struct.unpack_from(">I", raw, at + table + 4 * c)[0]
            for k in range(raw[content + 28]):
                info = content + struct.unpack_from(">I", raw, content + 32 + 4 * k)[0]
                if raw[info:info + 4] != b"FLMC":
                    continue
                curves = {}
                for t in range(raw[info + 4]):
                    target = info + struct.unpack_from(">I", raw, info + 8 + 4 * t)[0]
                    curves[raw[target + 1]] = (raw[target + 2], target + struct.unpack_from(">I", raw, target + 8)[0],
                                               struct.unpack_from(">H", raw, target + 4)[0])
                for base in (0, 4):
                    rgb = [curves.get(base + i) for i in range(3)]
                    if not all(rgb):
                        continue
                    if {curve[0] for curve in rgb} != {2}:
                        raise ValueError(f"{ORB} Loop: hermite colour curves expected")
                    keys = [[struct.unpack_from(">fff", raw, curve[1] + 12 * j) for j in range(curve[2])]
                            for curve in rgb]
                    for channel, (_, place, n) in enumerate(rgb):
                        for j in range(n):
                            frame = keys[channel][j][0]
                            level = gold(*(max(0, min(255, round(hermite(k, frame)))) for k in keys))
                            struct.pack_into(">ff", out, place + 12 * j + 4, float(level[channel]), 0.0)
    return bytes(out)


# --- the part's layout ----------------------------------------------------------------

def add_part(raw: bytes) -> bytes:
    """A screen with PART, a copy of the orb's part MODEL on LAYOUT, right after it."""
    header, sections = read_layout(raw)
    names = [pane_name(data) if magic in (b"pan1", b"pic1", b"prt1") else None for magic, data in sections]
    if PART in names:
        raise ValueError(f"{PART} already present")
    if MODEL not in names:
        raise ValueError(f"{MODEL} not in the screen")
    at = names.index(MODEL)
    model = sections[at][1]
    if sections[at][0] != b"prt1" or (at + 1 < len(sections) and sections[at + 1][0] == b"pas1"):
        raise ValueError(f"{MODEL}: a part without children expected")
    if struct.unpack_from(">I", model, 0x4c)[0] or model[0x58:].split(b"\0")[0] != ORB.encode():
        raise ValueError(f"{MODEL}: a part of {ORB} without property expected")
    data = bytearray(model[:0x58])
    data[4:28] = _name(PART, 24)
    data += _string(LAYOUT)
    return write_layout(header, sections[:at + 1] + [(b"prt1", bytes(data))] + sections[at + 1:])


def plain_material(template: bytes, name: str, texture: int) -> bytes:
    """The template's material, untinted, on `texture`."""
    mat = dict(read_layout(template)[1])[b"mat1"]
    count, first = struct.unpack_from(">H", mat, 0)[0], struct.unpack_from(">I", mat, 4)[0]
    material = bytearray(mat[first - 8:])
    if count != 1 or len(material) != 0x48 or struct.unpack_from(">I", material, 0x24)[0] != 0x15:
        raise ValueError(f"{TEMPLATE}: unexpected material")
    material[:0x1c] = _name(name, 0x1c)
    material[0x1c:0x24] = b"\0\0\0\0\xff\xff\xff\xff"
    struct.pack_into(">H", material, 0x28, texture)
    return bytes(material)


def material_colours(block: bytes, black: tuple, white: tuple) -> bytes:
    out = bytearray(block)
    out[0x1c:0x1f], out[0x20:0x23] = bytes(black), bytes(white)
    return bytes(out)


def add_goal(sections: list, urbosa: bytes, template: bytes, wave_pane: bytes,
             centre: tuple[float, float]) -> tuple[list, list[str]]:
    """The layout with N_Goal_00 (the waves, then Urbosa+'s flames) before the crest, and
    the panes the Loop animates."""
    found = {m: d for m, d in sections if m in (b"txl1", b"mat1")}
    tex, mats = textures(found[b"txl1"]), materials(found[b"mat1"])
    theirs = read_layout(urbosa)[1]
    their = {m: d for m, d in theirs if m in (b"txl1", b"mat1")}
    their_tex, their_mats = textures(their[b"txl1"]), materials(their[b"mat1"])

    def texture(name: str) -> int:
        if name not in tex:
            tex.append(name)
        return tex.index(name)

    def material(block: bytes) -> int:
        if any(material_name(m) == material_name(block) for m in mats):
            raise ValueError(f"material {material_name(block)} already in {LAYOUT}")
        out = bytearray(block)
        for i in range(struct.unpack_from(">I", out, 0x24)[0] & 3):       # its texture maps
            index = struct.unpack_from(">H", out, 0x28 + 4 * i)[0]
            struct.pack_into(">H", out, 0x28 + 4 * i, texture(their_tex[index]))
        mats.append(bytes(out))
        return len(mats) - 1

    ours = {pane_name(d) for m, d in sections if m in (b"pan1", b"pic1", b"prt1")}
    fire = subtree(theirs, FIRE_ROOT)
    skip = [k for name in FIRE_SKIP for k in subtree(fire, name)]
    children = [s for s in fire[1:] if not any(s is k for k in skip)]
    if fire[0][0] != b"pan1" or fire[0][1][0] & 3 != 3 or children[0][0] != b"pas1" or children[-1][0] != b"pae1":
        raise ValueError(f"{URBOSA}: {FIRE_ROOT} is not the node studied")
    root = bytearray(_pane(fire[0][1], GOAL))
    root[2] = 0                                                  # alpha: Check raises it
    group, animated = [(b"pan1", bytes(root)), children[0]], []
    wave_material = len(mats)
    mats.append(plain_material(template, WAVES[0], texture(WAVE_TEXTURE)))
    for name in WAVES:
        pane = bytearray(_pane(wave_pane, name, visible=True, position=centre, scale=(1.0, 1.0)))
        pane[2] = 0                                              # alpha: the Loop raises it
        struct.pack_into(">H", pane, 0x5c, wave_material)
        group.append((b"pic1", bytes(pane)))
        animated.append(name)
    for magic, data in children[1:-1]:
        if magic in (b"pan1", b"pic1"):
            if pane_name(data) in ours:
                raise ValueError(f"pane {pane_name(data)} already in {LAYOUT}")
            animated.append(pane_name(data))
        if magic == b"pan1" and pane_name(data).startswith("N_Fire_"):
            sx, sy = struct.unpack_from(">ff", data, 0x3c)
            entry = bytearray(_pane(data, position=centre, scale=(sx * FIRE_SCALE, sy * FIRE_SCALE)))
            entry[2] = FIRE_ALPHA
            data = bytes(entry)
        elif magic == b"pic1":
            block = their_mats[struct.unpack_from(">H", data, 0x5c)[0]]
            if material_name(block) != pane_name(data) or pane_name(data) not in FIRE_MATERIALS:
                raise ValueError(f"{URBOSA}: {pane_name(data)} is not a flame studied")
            entry = bytearray(data)
            struct.pack_into(">H", entry, 0x5c, material(material_colours(block, *FIRE_GOLD)))
            data = bytes(entry)
        group.append((magic, data))
    group.append(children[-1])
    names = [pane_name(d) if m in (b"pan1", b"pic1", b"prt1") else None for m, d in sections]
    at = names.index(CREST)
    out = []
    for magic, data in sections[:at] + group + sections[at:]:
        if magic == b"txl1":
            data = txl1(tex)
        elif magic == b"mat1":
            data = mat1(mats)
        out.append((magic, data))
    return out, animated


def triforce_layout(orb: bytes, template: bytes, urbosa: bytes, centroid: tuple[float, float]) -> bytes:
    """LAYOUT: the gold orb, sphere and round halos hidden, the crest a triangle glow with the
    piece as its child, the overlay the same glow, and N_Goal_00 behind the crest."""
    header, sections = read_layout(gold_layout(orb))
    out, hidden, crest, overlay = [], set(), None, None
    for magic, data in sections:
        if magic == b"lyt1":
            if data[0x14:].split(b"\0")[0] != ORB.encode():
                raise ValueError(f"{ORB}: unexpected lyt1")
            data = data[:0x14] + _string(LAYOUT)
        elif magic == b"txl1":
            names = textures(data)
            piece_tex, glow_tex = len(names), len(names) + 1
            data = txl1(names + [PIECE_TEXTURE, GLOW_TEXTURE])
        elif magic == b"mat1":
            blocks = materials(data)
            piece_mat, glow_mat = len(blocks), len(blocks) + 1
            data = mat1(blocks + [plain_material(template, PIECE, piece_tex),
                                  plain_material(template, "P_TriGlow_00", glow_tex)])
        elif magic == b"gre1" and not any(m == b"grp1" and d.startswith(CHECK_GROUP.encode()) for m, d in out):
            members = (HALOS[1], GOAL)            # Daruk's Check names two nodes: the second a halo hidden
            out.append((b"grp1", _name(CHECK_GROUP, 34) + struct.pack(">H", len(members))
                        + b"".join(_name(n, 24) for n in members)))
        elif magic == b"pic1" and pane_name(data) in CAPTURES + HALOS + (SPARE,):
            data = _pane(data, visible=False)
            hidden.add(pane_name(data))
        elif magic == b"pic1" and pane_name(data) == OVERLAY:
            entry = bytearray(_pane(data, size=(GLOW_SIZE * 0.68, GLOW_SIZE * 0.68)))
            struct.pack_into(">H", entry, 0x5c, glow_mat)
            struct.pack_into(">8f", entry, 0x60, 0, 0, 1, 0, 0, 1, 1, 1)
            data, overlay = bytes(entry), True
        elif magic == b"pic1" and pane_name(data) == CREST:
            if data[0x5e] != 1:
                raise ValueError(f"{CREST}: one texture coordinate set expected")
            glow = bytearray(_pane(data, position=(0.0, 0.0), size=(GLOW_SIZE, GLOW_SIZE)))
            glow[2] = 255
            struct.pack_into(">H", glow, 0x5c, glow_mat)
            struct.pack_into(">8f", glow, 0x60, 0, 0, 1, 0, 0, 1, 1, 1)
            piece = bytearray(_pane(bytes(glow), PIECE, scale=(1.0, 1.0), size=(TRIANGLE, TRIANGLE)))
            struct.pack_into(">H", piece, 0x5c, piece_mat)
            out += [(magic, bytes(glow)), (b"pas1", b""), (b"pic1", bytes(piece)), (b"pae1", b"")]
            crest = bytes(glow)
            continue
        out.append((magic, data))
    if hidden != set(CAPTURES + HALOS + (SPARE,)) or not crest or not overlay:
        raise ValueError(f"{ORB}: not the part studied")
    # The waves and the flames centred on the piece's centroid (the waves grow evenly from each edge).
    texel = TRIANGLE * struct.unpack_from(">f", crest, 0x3c)[0] / TEXTURE_SIZE
    size = WAVE_REACH * ICON_FILL * texel * TEXTURE_SIZE / WAVE_FILL
    row, column = centroid
    centre = ((column - (TEXTURE_SIZE - 1) / 2) * texel, -(row - (TEXTURE_SIZE - 1) / 2) * texel)
    out, animated = add_goal(out, urbosa, template, _pane(crest, size=(size, size)), centre)
    return write_layout(header, add_to_group(out, LOOP_GROUP, animated))


def check_animation(model: bytes) -> bytes:
    """Daruk's Check on our panes. setCheck(on) brings it to frame 0, (off) to its end; the get
    window leaves it at frame 0 (test 62, 03/12: there the Champions' flames burn). N_Check_01's
    0 -> 255 goes on N_Goal_00: the effect only at the end, where the inventory's hook sends the
    piece once its goal is reached; N_Check_00's on a halo kept hidden."""
    out = model
    for old, new in (("N_Check_01", GOAL), ("N_Check_00", HALOS[1])):
        field, repl = old.encode().ljust(28, b"\0"), new.encode().ljust(28, b"\0")
        if out.count(field) != 1:
            raise ValueError(f"{CHECK_MODEL}: {old} not found once")
        out = out.replace(field, repl)
    return out


# --- the part's animations --------------------------------------------------------------

def contents(raw: bytes, names: set[str]) -> list[bytes]:
    """The pai1 contents of a FLAN named in `names`, as raw blocks."""
    out = []
    for magic, at, size in file_sections(raw):
        if magic != b"pai1":
            continue
        count, table = struct.unpack_from(">HI", raw, at + 14)
        offsets = list(struct.unpack_from(f">{count}I", raw, at + table)) + [size]
        for o, e in zip(offsets, offsets[1:]):
            if raw[at + o:at + o + 28].split(b"\0")[0].decode() in names:
                out.append(raw[at + o:at + e])
    return out


def append_contents(raw: bytes, blocks: list[bytes]) -> bytes:
    """The FLAN with `blocks` added to its pai1 (offsets relative to the section)."""
    out = bytearray(raw[:struct.unpack_from(">H", raw, 6)[0]])
    for magic, at, size in file_sections(raw):
        section = raw[at:at + size]
        if magic == b"pai1":
            count, table = struct.unpack_from(">HI", section, 14)
            offsets = struct.unpack_from(f">{count}I", section, table)
            head = bytearray(section[:table])
            struct.pack_into(">H", head, 14, count + len(blocks))
            body = section[table + 4 * count:]
            new, at_new, extra = [], table + 4 * (count + len(blocks)) + len(body), b""
            for b in blocks:
                b += b"\0" * (-len(b) % 4)
                new.append(at_new)
                at_new += len(b)
                extra += b
            section = (bytes(head) + struct.pack(f">{count + len(blocks)}I",
                                                 *(o + 4 * len(blocks) for o in offsets), *new) + body + extra)
            section = section[:4] + struct.pack(">I", len(section)) + section[8:]
        out += section
    struct.pack_into(">I", out, 0x0c, len(out))
    return bytes(out)


def info(tag: str, targets: list[tuple[int, list]]) -> bytes:
    """An animation info (FLPA, FLVC, FLMC): targets = [(target, [(frame, value, slope)...])], hermite."""
    bodies = [struct.pack(">BBBBHHI", 0, target, 2, 0, len(keys), 0, 12)
              + b"".join(struct.pack(">fff", *map(float, k)) for k in keys) for target, keys in targets]
    offsets, at = [], 8 + 4 * len(targets)
    for b in bodies:
        offsets.append(at)
        at += len(b)
    return tag.encode() + struct.pack(">B3x", len(targets)) + struct.pack(f">{len(targets)}I", *offsets) + b"".join(bodies)


def extend_content(block: bytes, infos: list[bytes]) -> bytes:
    """A pai1 content with more infos (offsets relative to the content)."""
    count = block[28]
    offsets = struct.unpack_from(f">{count}I", block, 32)
    body = block[32 + 4 * count:]
    new, at = [], 32 + 4 * (count + len(infos)) + len(body)
    for i in infos:
        new.append(at)
        at += len(i)
    return (block[:28] + bytes([count + len(infos)]) + block[29:32]
            + struct.pack(f">{count + len(infos)}I", *(o + 4 * len(infos) for o in offsets), *new)
            + body + b"".join(infos))


def wave_contents() -> list[bytes]:
    """Each wave: scale WAVE_START -> 1 and alpha WAVE_ALPHA -> 0 over WAVE_PERIOD frames, the
    next a third of a period later; two keys on one frame restart it."""
    out, slope = [], (1.0 - WAVE_START) / WAVE_PERIOD
    for i, name in enumerate(WAVES):
        scale, alpha = [], []
        start = i * WAVE_PERIOD // len(WAVES) - WAVE_PERIOD
        while start < LOOP_FRAMES + WAVE_PERIOD:
            end = start + WAVE_PERIOD
            scale += [(start, WAVE_START, slope), (end, 1.0, slope)]
            alpha += [(start, WAVE_ALPHA, -WAVE_ALPHA / WAVE_PERIOD), (end, 0.0, -WAVE_ALPHA / WAVE_PERIOD)]
            start = end
        block = _name(name, 28) + bytes([0, 0, 0, 0])               # a pane's content, no info yet
        out.append(extend_content(block, [info("FLPA", [(6, scale), (7, scale)]), info("FLVC", [(16, alpha)])]))
    return out


def fire_contents(urbosa_loop: bytes) -> list[bytes]:
    """Urbosa+'s fire scrolling, and the flames' black and white colours gold -> white -> gold."""
    half = FIRE_PERIOD // 2
    targets = [(base + c, [(f, (FIRE_GOLD if (f // half) % 2 == 0 else FIRE_WHITE)[which][c], 0.0)
                           for f in range(0, LOOP_FRAMES + 1, half)])
               for base, which in ((0, 0), (4, 1)) for c in range(3)]
    out = [extend_content(block, [info("FLMC", targets)]) for block in contents(urbosa_loop, set(FIRE_MATERIALS))]
    if sorted(b[:28].split(b"\0")[0].decode() for b in out) != sorted(FIRE_MATERIALS) or any(b[29] != 1 for b in out):
        raise ValueError(f"{URBOSA_LOOP}: not the flames' curves studied")
    return out


# --- textures ---------------------------------------------------------------------------

def icon_alpha(icon_raw: bytes):
    import numpy as np
    width, height, rgba = logo_rgba(icon_raw)
    full = np.frombuffer(shrink(width, height, rgba, TEXTURE_SIZE), np.uint8)
    return full.reshape(TEXTURE_SIZE, TEXTURE_SIZE, 4)[..., 3] / 255.0


def centroid(alpha) -> tuple[float, float]:
    import numpy as np
    rows, cols = np.indices(alpha.shape)
    return float((alpha * rows).sum() / alpha.sum()), float((alpha * cols).sum() / alpha.sum())


def blur(a, sigma: float):
    import numpy as np
    r = int(3 * sigma)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    for axis in (0, 1):
        a = np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), axis, a)
    return a


def placed(alpha, fill: float):
    """The icon's silhouette at `fill` of the texture (its triangle's width), centred."""
    import numpy as np
    side = round(TEXTURE_SIZE * fill / ICON_FILL)
    grid = np.linspace(0, TEXTURE_SIZE - 1, side)
    rows = np.array([np.interp(grid, np.arange(TEXTURE_SIZE), r) for r in alpha])
    small = np.array([np.interp(grid, np.arange(TEXTURE_SIZE), c) for c in rows.T]).T
    canvas = np.zeros((TEXTURE_SIZE, TEXTURE_SIZE))
    at = (TEXTURE_SIZE - side) // 2
    canvas[at:at + side, at:at + side] = small
    return canvas


def coloured(level, colour) -> bytes:
    import numpy as np
    out = np.zeros((TEXTURE_SIZE, TEXTURE_SIZE, 4), np.uint8)
    out[..., :3] = colour
    out[..., 3] = np.round(level * 255).astype(np.uint8)
    out[out[..., 3] == 0, :3] = 0
    return write_flim(TEXTURE_SIZE, TEXTURE_SIZE, out.tobytes())


def glow_texture(alpha) -> bytes:
    """The piece's silhouette, blurred: a gold glow in its shape."""
    import numpy as np
    canvas = blur(placed(alpha, GLOW_FILL), GLOW_SIGMA)
    return coloured(np.clip(canvas / canvas.max() * 1.6, 0, 1) ** 1.4, GLOW_COLOUR)


def wave_texture(alpha) -> bytes:
    """A thin outline of the piece, centred on its centroid: the waves grow evenly from each edge."""
    import numpy as np
    canvas = placed(alpha, WAVE_FILL)
    row, column = centroid(canvas)
    canvas = np.roll(canvas, (round((TEXTURE_SIZE - 1) / 2 - row), round((TEXTURE_SIZE - 1) / 2 - column)), (0, 1))
    soft = blur(canvas, 0.8)
    line = np.clip(4 * soft * (1 - soft), 0, 1)                  # peaks on the edge
    glow = blur(line, 1.8)
    return coloured(np.clip(line + 0.35 * glow / max(glow.max(), 1e-6), 0, 1), (255, 225, 140))


# --- the archive ------------------------------------------------------------------------

def patch_archive(raw_sarc: bytes, icon_raw: bytes) -> tuple[bytes, dict]:
    """Common.sblarc (decompressed SARC) with the piece's part in both screens and its layout."""
    import oead
    archive = oead.Sarc(raw_sarc)
    if any(archive.get_file(name) is not None for name in ADDED):
        raise ValueError("the Triforce Piece's part is already in the archive")

    def read(name: str) -> bytes:
        found = archive.get_file(name)
        if found is None:
            raise ValueError(f"{ARCHIVE}: {name} missing")
        return bytes(found.data)

    writer = oead.SarcWriter.from_sarc(archive)
    for screen in SCREENS:
        writer.files[screen] = add_part(read(screen))
    width, height, rgba = logo_rgba(icon_raw)
    alpha = icon_alpha(icon_raw)
    writer.files[f"blyt/{LAYOUT}.bflyt"] = triforce_layout(
        read(f"blyt/{ORB}.bflyt"), read(TEMPLATE), read(f"blyt/{URBOSA}.bflyt"), centroid(alpha))
    writer.files[f"anim/{LAYOUT}_In.bflan"] = read(f"anim/{ORB}_In.bflan")
    writer.files[f"anim/{LAYOUT}_Loop.bflan"] = append_contents(
        gold_loop(read(f"anim/{ORB}_Loop.bflan")), wave_contents() + fire_contents(read(URBOSA_LOOP)))
    writer.files[f"anim/{LAYOUT}_Check.bflan"] = check_animation(read(CHECK_MODEL))
    writer.files[f"timg/{PIECE_TEXTURE}"] = write_flim(TEXTURE_SIZE, TEXTURE_SIZE,
                                                       shrink(width, height, rgba, TEXTURE_SIZE))
    writer.files[f"timg/{GLOW_TEXTURE}"] = glow_texture(alpha)
    writer.files[f"timg/{WAVE_TEXTURE}"] = wave_texture(alpha)
    return bytes(writer.write()[1]), {"screens": list(SCREENS), "part": PART, "added": list(ADDED)}


# --- the native patch ---------------------------------------------------------------------
# The aura items are listed by three tables of 14 entries in the executable (study:
# lab/journal/aura_prodiges.md): table A, the item names (0x03084ea8 name -> id, 0x03084fb4
# "is an aura item": id <= 13); the tables B of PauseMenu_00 and MessageGet_00, id -> the
# screen's part. The patch moves the three into its cave with a 15th entry (Obj_APTriforcePiece,
# Pa_IconAPTriforce_00), the game's initialisers fill entries 0-13 there, and every count, loop
# bound and handle allocation (12 bytes a handle) goes from 14 to 15.
# The inventory plays a part's Check as the game decides (for the Champions, PouchItem::mEquipped,
# then setCheck 0x02e6c858 at 0x02fee590; the loop's r19 is the handle, r28 the screen, r30 the
# tab, r23 the slot). setCheck(on) brings Check to frame 0, (off) to its end. The piece's Check
# shows the effect at its end only (check_animation), so there, for handle 14 only, Check is off
# once the quantity held reaches the seed's goal (PouchItem::mValue, 8 bytes before the name
# 0x02ebadfc returns), on below it. Where the game forces Check off (0x02fee548), the piece's is
# on: no effect there. The get window sets Check on as it opens an aura item's (0x02fd0c6c, r27
# the index), then to PauseMenuDataMgr::isHeroSoulEnabled(name) when it updates (0x02fcf420, r28
# the screen): for the piece, the pieces in the pouch decide both (getItemCount 0x02eaf158 with
# table A's entry, a SafeString of its name).
NATIVE_GROUP = "BOTW_AP_TriforceAura_V208"
MODULE = 0x6267BFD0             # moduleMatches of the v208 executable, in every version
ITEM = "Obj_APTriforcePiece"
COUNT = 14
SAFE_STRING_VTABLE = 0x10263910
SET_CHECK = 0x02E6C858          # (handle, on, immediately)
SLOT_NAME = 0x02EBADFC          # (screen+0x1b68, tab, slot) -> &PouchItem::mName, or 0
ITEM_COUNT = 0x02EAF158         # PauseMenuDataMgr::getItemCount(this, name, count_equipped)
POUCH = 0x10469978              # -> the PauseMenuDataMgr
GET_HANDLES = 0x1C98            # MessageGet_00: its handles, their count at -4
TABLE_A = 0x105494E4            # {name, SafeString vtable}, filled by the initialiser
TABLES_B = {"apTfPause": 0x1046B270, "apTfGet": 0x1046AE14}    # {id, name, vtable}: ids in .data
# address -> (the game's word, the patch); checked against the executable by the tests.
SITES = {
    0x0308C110: (0x3C801055, "lis r4, apTfNames@ha"),        # table A, its initialiser
    0x0308C118: (0x388494E4, "addi r4, r4, apTfNames@l"),
    0x0308C208: (0x38E0000E, "li r7, 0xf"),
    0x03084EC8: (0x3B00000E, "li r24, 0xf"),                 # name -> id
    0x03084FC4: (0x2803000D, "cmplwi r3, 0xe"),              # is an aura item
    0x02FF82EC: (0x3FA01047, "lis r29, apTfPause@ha"),       # PauseMenu_00's table B
    0x02FF82F4: (0x3BBDB270, "addi r29, r29, apTfPause@l"),
    0x02FF8464: (0x3800000E, "li r0, 0xf"),
    0x02FEDFD8: (0x3920000E, "li r9, 0xf"),
    0x02FEE0D0: (0x3AE0000E, "li r23, 0xf"),
    0x02FF583C: (0x388000A8, "li r4, 0xb4"),                 # its handles
    0x02FF5854: (0x3B80000E, "li r28, 0xf"),
    0x02FF587C: (0x3940000E, "li r10, 0xf"),
    0x02FF5890: (0x3B00000E, "li r24, 0xf"),
    0x02FF6BE4: (0x3B20000E, "li r25, 0xf"),
    0x02FD1BC4: (0x3FE01047, "lis r31, apTfGet@ha"),         # MessageGet_00's table B
    0x02FD1BC8: (0x3BFFAE14, "addi r31, r31, apTfGet@l"),
    0x02FD1CF4: (0x3800000E, "li r0, 0xf"),
    0x02FCF24C: (0x3920000E, "li r9, 0xf"),
    0x02FD01F4: (0x388000A8, "li r4, 0xb4"),                 # its handles
    0x02FD020C: (0x3BA0000E, "li r29, 0xf"),
    0x02FD0240: (0x3B40000E, "li r26, 0xf"),
    0x02FD024C: (0x3B40000E, "li r26, 0xf"),
    0x02FEE548: (0x4BE7E311, "bla apTfOff"),                 # was bl 0x02e6c858: Check forced off
    0x02FEE590: (0x4BE7E2C9, "bla apTfCheck"),               # was bl 0x02e6c858: the game's choice
    0x02FD0C6C: (0x4BE9BBED, "bla apTfOpen"),                # was bl 0x02e6c858: the get window opens
    0x02FCF420: (0x4BE9D439, "bla apTfWin"),                 # was bl 0x02e6c858: it updates
}


def native(goal: int) -> str:
    """The patch group: the tables, the Check hook, then the sites."""
    if not 0 < goal < 0x8000:
        raise ValueError(f"goal {goal}: 1 to 32767 pieces")

    def call(address: int) -> list[str]:
        return [f"lis r12, 0x{address >> 16:04x}", f"ori r12, r12, 0x{address & 0xffff:04x}", "mtctr r12"]

    lines = [f"[{NATIVE_GROUP}]", f"moduleMatches = 0x{MODULE:08X}",
             "; The Triforce Piece as a 15th aura item of the inventory (botw_patch/triforce_aura.py).",
             ".origin = codecave", ".align 4",
             "; table A: {name, SafeString vtable}; 0-13 written by the game's initialiser",
             "apTfNames:", *[".int 0"] * (2 * COUNT), ".uint apTfItem", f".int 0x{SAFE_STRING_VTABLE:08x}"]
    for label in TABLES_B:
        lines += [f"; {label}: {{id, pane name, SafeString vtable}}", f"{label}:"]
        lines += [f".int {word}" for i in range(COUNT) for word in (i, 0, 0)]
        lines += [f".int {COUNT}", ".uint apTfPart", f".int 0x{SAFE_STRING_VTABLE:08x}"]
    lines += ["; where the game forces Check off: the piece's on, at frame 0 (no effect)",
              "apTfOff:", f"cmpwi r19, {COUNT}", "bne apTfOffGame", "li r4, 1",
              "apTfOffGame:", *call(SET_CHECK), "bctr",
              "; setCheck(r3 handle, r4 on, r5 at once) of the inventory's slot loop",
              "apTfCheck:", f"cmpwi r19, {COUNT}", "beq apTfCheckOurs", *call(SET_CHECK), "bctr",
              "apTfCheckOurs:", "mflr r0", "stwu r1, -0x18(r1)", "stw r0, 0x1c(r1)", "stw r3, 0x8(r1)",
              "lwz r3, 0x1b68(r28)", "mr r4, r30", "mr r5, r23", *call(SLOT_NAME), "bctrl",
              "li r4, 1", "cmpwi r3, 0", "beq apTfCheckSet",          # on: frame 0, no effect
              "lwz r12, -8(r3)",                       # PouchItem::mValue
              f"cmpwi r12, {goal}", "blt apTfCheckSet", "li r4, 0",   # off: its end, the effect
              "apTfCheckSet:", "lwz r3, 0x8(r1)", "li r5, 0", *call(SET_CHECK), "bctrl",
              "lwz r0, 0x1c(r1)", "mtlr r0", "addi r1, r1, 0x18", "blr",
              "; setCheck(r3 handle, r4 on, r5 at once) of the get window: as it opens (r27 the index),",
              "apTfOpen:", f"cmpwi r27, {COUNT}", "beq apTfWinOurs", *call(SET_CHECK), "bctr",
              "; then when it updates (r28 the screen)",
              "apTfWin:", f"lwz r12, 0x{GET_HANDLES - 4:x}(r28)", f"cmplwi r12, {COUNT}", "ble apTfWinGame",
              f"lwz r12, 0x{GET_HANDLES:x}(r28)", f"addi r12, r12, {COUNT * 12}", "cmplw r3, r12",
              "beq apTfWinOurs",
              "apTfWinGame:", *call(SET_CHECK), "bctr",
              "; the piece's: off (the effect) once the pouch holds the goal's pieces",
              "apTfWinOurs:", "mflr r0", "stwu r1, -0x18(r1)", "stw r0, 0x1c(r1)", "stw r3, 0x8(r1)",
              "stw r5, 0xc(r1)", "li r4, 1",
              f"lis r3, 0x{(POUCH + 0x8000) >> 16:04x}", f"lwz r3, {(POUCH & 0xffff) - 0x10000}(r3)",
              "cmpwi r3, 0", "beq apTfWinSet",
              "lis r4, apTfNames@ha", "addi r4, r4, apTfNames@l", f"addi r4, r4, {8 * COUNT}",  # its SafeString
              "li r5, 1", *call(ITEM_COUNT), "bctrl",
              "li r4, 1", f"cmpwi r3, {goal}", "blt apTfWinSet", "li r4, 0",
              "apTfWinSet:", "lwz r3, 0x8(r1)", "lwz r5, 0xc(r1)", *call(SET_CHECK), "bctrl",
              "lwz r0, 0x1c(r1)", "mtlr r0", "addi r1, r1, 0x18", "blr",
              "apTfItem:", f'.string "{ITEM}"', ".align 4", "apTfPart:", f'.string "{PART}"', ".align 4", ""]
    lines += [f"0x{address:08X} = {patch}" for address, (_, patch) in SITES.items()]
    return "\n".join(lines) + "\n"


def goal(status: dict | None) -> int:
    """The pieces that light the icon's effect: the goal's with the triforce goal, else the
    sanctum's; 0 when the seed has none."""
    data = (status or {}).get("slot_data", {})
    if int(data.get("goal", 0)) == TRIFORCE_GOAL and int(data.get("goal_triforce_pieces", 0)) > 0:
        return int(data["goal_triforce_pieces"])
    return int(data.get("sanctum_triforce_pieces", 0))


def patch_injection(text: str, pieces: int) -> str:
    """The injection with the piece's patch group before its own: the injection's group stays
    the last one, where the message stage appends."""
    if NATIVE_GROUP in text:
        raise ValueError("parent injection already has the Triforce Piece's aura")
    return native(pieces) + "\n" + text


# --- which packs ------------------------------------------------------------------------

ICON = Path(__file__).resolve().parents[1] / "assets/wiiu/Obj_APTriforcePiece.sbitemico"
BOOTUP = "Pack/Bootup.pack"


def unusable(game) -> str | None:
    """Why the part cannot be built on the game's files as the packs lay them (a graphic pack
    changed the screens or the parts it copies), or None. The native patch and the part both
    follow it: a pack never has one without the other, and the piece keeps its plain icon."""
    import oead
    from botw_patch.resources import unpack
    try:
        bootup = unpack(game.read(BOOTUP))
        archive = oead.Sarc(bootup)
        found = archive.get_file(ARCHIVE)
        if found is None:
            return f"no {ARCHIVE} in {BOOTUP}"
        patch_archive(unpack(bytes(found.data)), ICON.read_bytes())
    except Exception as error:      # whatever a changed file breaks: the plain icon
        return f"{type(error).__name__}: {error}"
    return None
