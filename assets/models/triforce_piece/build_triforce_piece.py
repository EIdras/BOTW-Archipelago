"""Build the Triforce Piece and render its icon, headless.

    blender --background --factory-startup --python build_triforce_piece.py -- <folder>

One triangle of the Triforce, in gold: a flat face, a wide chamfer all around
sloping down to a thin side, a flat back. The chamfer is modelled, not a
modifier: its corners meet cleanly on the triangle's bisectors. The gold is
worn: a noise between a bright gold and a dark amber, with fine scratches, the
chamfers catching the light on one side and in shadow on the other.

Output, in <folder>: triforce_piece_icon.png (512 px, transparent), seen from the front and a little
turned; tools/bitemico.py --replace makes the icon file of it
(assets/wiiu/Obj_APTriforcePiece.sbitemico).
"""
import math
import os
import sys

import bpy
import bmesh
import numpy as np

FOLDER = os.path.abspath(sys.argv[sys.argv.index("--") + 1])
ICON = 512
SIDE = 1.0                       # the triangle's side, at its back
THICKNESS = 0.14                 # back to face
RIM = 0.035                      # the straight side, before the chamfer
CHAMFER = 0.085                  # the chamfer's width, seen from the front
GOLD = (0.98, 0.62, 0.08, 1.0)
AMBER = (0.72, 0.36, 0.05, 1.0)
TURN = (math.radians(-10), 0.0, math.radians(-18))     # the side shows on the right


def corners(side, inset=0.0):
    """An equilateral triangle, point up, centred on its centroid (XZ), each
    edge moved `inset` towards the centre."""
    r = side / (2 * math.sqrt(3))                       # inradius
    k = (r - inset) / r
    h = side * math.sqrt(3) / 2
    return [(k * x, k * z) for x, z in ((-side / 2, -h / 3), (side / 2, -h / 3), (0.0, 2 * h / 3))]


def piece():
    """Back (y = +T/2), side up to the rim, chamfer up to the face (y = -T/2)."""
    bm = bmesh.new()
    back_y, rim_y, face_y = THICKNESS / 2, THICKNESS / 2 - RIM, -THICKNESS / 2
    back = [bm.verts.new((x, back_y, z)) for x, z in corners(SIDE)]
    rim = [bm.verts.new((x, rim_y, z)) for x, z in corners(SIDE)]
    face = [bm.verts.new((x, face_y, z)) for x, z in corners(SIDE, CHAMFER)]
    bm.faces.new(back[::-1])
    bm.faces.new(face)
    for i in range(3):
        j = (i + 1) % 3
        bm.faces.new([rim[i], rim[j], back[j], back[i]])
        bm.faces.new([face[i], face[j], rim[j], rim[i]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    mesh = bpy.data.meshes.new("triforce_piece")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new("triforce_piece", mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.rotation_euler = TURN
    mesh.materials.append(gold())
    return obj


def gold():
    """Worn gold: noise between GOLD and AMBER, scratches in the roughness."""
    mat = bpy.data.materials.new("gold")
    mat.use_nodes = True
    tree = mat.node_tree
    nodes, link = tree.nodes, tree.links.new
    shader = nodes.get("Principled BSDF")
    coords = nodes.new("ShaderNodeTexCoord")
    stains = nodes.new("ShaderNodeTexNoise")
    stains.inputs["Scale"].default_value = 4.5
    stains.inputs["Detail"].default_value = 10.0
    stains.inputs["Roughness"].default_value = 0.65
    link(coords.outputs["Object"], stains.inputs["Vector"])
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[0].color = 0.3, AMBER
    ramp.color_ramp.elements[1].position, ramp.color_ramp.elements[1].color = 0.75, GOLD
    link(stains.outputs["Fac"], ramp.inputs["Fac"])
    link(ramp.outputs["Color"], shader.inputs["Base Color"])
    scratches = nodes.new("ShaderNodeTexNoise")            # stretched: fine strokes
    scratches.inputs["Scale"].default_value = 25.0
    scratches.inputs["Detail"].default_value = 4.0
    mapping = nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value = (1.0, 1.0, 12.0)
    mapping.inputs["Rotation"].default_value = (0.0, math.radians(35), 0.0)
    link(coords.outputs["Object"], mapping.inputs["Vector"])
    link(mapping.outputs["Vector"], scratches.inputs["Vector"])
    rough = nodes.new("ShaderNodeMapRange")
    rough.inputs["To Min"].default_value, rough.inputs["To Max"].default_value = 0.35, 0.6
    link(scratches.outputs["Fac"], rough.inputs["Value"])
    link(rough.outputs["Result"], shader.inputs["Roughness"])
    shader.inputs["Metallic"].default_value = 0.25
    shader.inputs["Specular IOR Level"].default_value = 0.25    # no glare on the face
    return mat


def render(obj, name):
    """obj from the front, on nothing: ICON px, rendered at twice and averaged."""
    scene = bpy.context.scene
    bpy.context.view_layer.update()
    points = np.array([obj.matrix_world @ v.co for v in obj.data.vertices])
    lo, hi = points.min(0), points.max(0)
    cam = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    scene.collection.objects.link(cam)
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = max(hi[0] - lo[0], hi[2] - lo[2]) * 1.2      # a margin, as the inventory's icons
    cam.location = ((lo[0] + hi[0]) / 2, -5.0, (lo[2] + hi[2]) / 2)
    cam.rotation_euler = (math.radians(90), 0.0, 0.0)
    scene.camera = cam
    # key light from the upper left, and a grazing one from the left: the left
    # chamfer bright, the face gold, the right and lower chamfers in shadow
    for energy, rotation in ((2.3, (60, 0, -35)), (2.5, (85, 0, -80)), (0.6, (30, 0, 30)), (0.3, (120, 0, 30))):
        light = bpy.data.objects.new("light", bpy.data.lights.new("light", "SUN"))
        light.data.energy = energy
        light.rotation_euler = tuple(math.radians(a) for a in rotation)
        scene.collection.objects.link(light)
    scene.render.film_transparent = True
    scene.render.resolution_x = scene.render.resolution_y = 2 * ICON
    scene.render.filepath = os.path.join(FOLDER, f"{name}_big.png")
    bpy.ops.render.render(write_still=True)
    big = bpy.data.images.load(scene.render.filepath)
    px = np.array(big.pixels[:], dtype=np.float32).reshape(2 * ICON, 2 * ICON, 4)
    small = px.reshape(ICON, 2, ICON, 2, 4).mean(axis=(1, 3))
    rgb = np.where(small[..., 3:] > 0, small[..., :3] / np.maximum(small[..., 3:], 1e-6), 0)   # unpremultiplied edges
    out = bpy.data.images.new(name, ICON, ICON, alpha=True)
    out.pixels[:] = np.concatenate([rgb, small[..., 3:]], -1).astype(np.float32).ravel()
    out.filepath_raw = os.path.join(FOLDER, f"{name}.png")
    out.file_format = "PNG"
    out.save()
    os.remove(scene.render.filepath)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.world = bpy.data.worlds.new("world")
    scene.world.color = (0.3, 0.24, 0.14)
    scene.view_settings.view_transform = "Standard"
    obj = piece()
    render(obj, "triforce_piece_icon")
    print("TRIFORCE_PIECE", {"faces": len(obj.data.polygons), "size_m": [round(d, 3) for d in obj.dimensions]})


main()
