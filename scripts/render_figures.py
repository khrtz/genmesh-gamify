"""Blender side of make_figures.py: renders of the demo creature for the README figures.

blender -b --factory-startup --python scripts/render_figures.py -- <asset_dir> <name> <out_dir> [samples]

<asset_dir> holds the output of ``gamify run`` for <name> (blend, bake, regions). Writes
transparent PNGs into <out_dir>; make_figures.py lays them out with labels.
"""

import math
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from genmesh_gamify.blender.common import array_image, image_array  # noqa: E402
from genmesh_gamify.png import read_png  # noqa: E402

ASSET, NAME, OUT = sys.argv[sys.argv.index("--") + 1:][:3]
SAMPLES = int(sys.argv[sys.argv.index("--") + 4]) if len(sys.argv) > sys.argv.index("--") + 4 else 24
os.makedirs(OUT, exist_ok=True)

# region colours: base light grey, one accent (blue) for the belt, greys for the rest
BASE = np.array([0.62, 0.62, 0.62])
COLORS = {"horn": [0.10, 0.10, 0.10], "belly": [0.52, 0.52, 0.52], "belt": [0.05, 0.22, 0.75],
          "stripe": [0.28, 0.28, 0.28]}
ORDER = ["horn", "belly", "belt", "stripe"]

bpy.ops.wm.open_mainfile(filepath=os.path.join(ASSET, NAME + ".blend"))
scene = bpy.context.scene
low = bpy.data.objects[NAME + "_low"]
high = bpy.data.objects[NAME + "_high"]
for o in (low, high):
    o.hide_set(False)
    o.hide_render = True
H = max((low.matrix_world @ v.co).z for v in low.data.vertices)


def cycles(samples=SAMPLES, res=(700, 1000)):
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.render.film_transparent = True
    scene.render.resolution_x, scene.render.resolution_y = res
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"


def world_and_lights():
    w = bpy.data.worlds.new("w")
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.9, 0.9, 0.9, 1)
    w.node_tree.nodes["Background"].inputs[1].default_value = 0.35
    scene.world = w
    for nm, rot, e in (("key", (50, 0, -35), 2.2), ("rim", (60, 0, 150), 0.9)):
        L = bpy.data.objects.new(nm, bpy.data.lights.new(nm, "SUN"))
        L.data.energy = e
        L.data.angle = math.radians(8)
        L.rotation_euler = [math.radians(a) for a in rot]
        scene.collection.objects.link(L)


cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
scene.collection.objects.link(cam)
scene.camera = cam
cam.data.type = "ORTHO"


def aim(angle_deg, target=(0, 0, None), ortho=None, elev=0.25):
    tz = target[2] if target[2] is not None else H * 0.5
    r = math.radians(angle_deg)
    t = Vector((target[0], target[1], tz))
    cam.location = t + Vector((6 * math.sin(r), -6 * math.cos(r), 6 * elev))
    cam.rotation_euler = (t - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.ortho_scale = ortho or H * 1.12


def render(path):
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    print("RENDERED", path, flush=True)


def clay(name, color=(0.45, 0.45, 0.45), rough=0.55):
    m = bpy.data.materials.new(name)
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    return m


def solo(*objs):
    for o in bpy.data.objects:
        if o.type == "MESH":
            o.hide_render = o not in objs


cycles()
world_and_lights()

# ------------------------------------------------------------------ hero panels
high.data.materials.clear()
high.data.materials.append(clay("clay"))
solo(high)
aim(-25)
render(os.path.join(OUT, "hero_high.png"))

low.data.materials.clear()
low.data.materials.append(clay("clay_low"))
wire = low.copy()
wire.data = low.data.copy()
scene.collection.objects.link(wire)
wm = wire.modifiers.new("wire", "WIREFRAME")
wm.thickness = 0.0011 * H / 1.3
wm.use_even_offset = True
wire.data.materials.clear()
wire.data.materials.append(clay("wire", (0.08, 0.08, 0.08), 0.8))
solo(low, wire)
render(os.path.join(OUT, "hero_low_wire.png"))

# low + baked normal map and AO
mat = bpy.data.materials.new("baked")
nt = mat.node_tree
bsdf = nt.nodes["Principled BSDF"]
bsdf.inputs["Roughness"].default_value = 0.55
nimg = bpy.data.images.load(os.path.join(ASSET, NAME + "_normal.png"))
nimg.colorspace_settings.name = "Non-Color"
ntex = nt.nodes.new("ShaderNodeTexImage")
ntex.image = nimg
nmap = nt.nodes.new("ShaderNodeNormalMap")
nt.links.new(ntex.outputs[0], nmap.inputs["Color"])
nt.links.new(nmap.outputs[0], bsdf.inputs["Normal"])
ao = np.load(os.path.join(ASSET, NAME + "_ao.npy"))
albedo = np.clip(0.45 * (0.35 + 0.65 * ao), 0, 1)
aimg = array_image("albedo_ao", np.repeat(albedo[..., None], 3, -1), "Linear Rec.709")
atex = nt.nodes.new("ShaderNodeTexImage")
atex.image = aimg
nt.links.new(atex.outputs[0], bsdf.inputs["Base Color"])
low.data.materials.clear()
low.data.materials.append(mat)
solo(low)
render(os.path.join(OUT, "hero_low_baked.png"))

# ------------------------------------------------------------------ regions: texel masks
mask = read_png(os.path.join(ASSET, NAME + "_mask0.png"))          # image order, RGBA = ORDER
w = mask[..., :4]
rgb = (1 - w.sum(-1, keepdims=True)).clip(0, 1) * BASE + sum(w[..., i:i + 1] * np.array(COLORS[n]) for i, n in enumerate(ORDER))
timg = array_image("texel_regions", rgb, "Linear Rec.709")
tm = bpy.data.materials.new("texel_regions")
tt = tm.node_tree.nodes.new("ShaderNodeTexImage")
tt.image = timg
tt.interpolation = "Closest"
tm.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.7
tm.node_tree.links.new(tt.outputs[0], tm.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
low.data.materials.clear()
low.data.materials.append(tm)
solo(low)
VIEWS = {"front": (-25, None, None), "back": (155, None, None),
         "close": (-70, (-0.14, -0.04, 0.45), 0.32)}
for v, (ang, tgt, orth) in VIEWS.items():
    aim(ang, tgt or (0, 0, None), orth, elev=0.12 if v == "close" else 0.25)
    render(os.path.join(OUT, f"regions_texel_{v}.png"))

# ------------------------------------------------------------------ regions: front projection
# the earlier method: a front image of the regions, projected along Y onto every face; one label
# per face. The "front image" is an orthographic front render of the texel result, so both
# methods start from the same information about the front.
scene.render.engine = "BLENDER_WORKBENCH"
scene.display.shading.light = "FLAT"
scene.display.shading.color_type = "TEXTURE"
scene.render.film_transparent = True
RES = 1024
scene.render.resolution_x = scene.render.resolution_y = RES
cam.location = Vector((0, -6, H * 0.5))
cam.rotation_euler = (math.radians(90), 0, 0)
cam.data.ortho_scale = H * 1.05
front_path = os.path.join(OUT, "_front_reference.png")
render(front_path)
ref = image_array(bpy.data.images.load(front_path))                 # image order
palette = np.array([BASE] + [COLORS[n] for n in ORDER])
srgb = lambda c: np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.power(np.clip(c, 0, None), 1 / 2.4) - 0.055)  # noqa: E731
pal_disp = srgb(palette)
low.data.calc_loop_triangles()
labels = []
half = cam.data.ortho_scale / 2
for p in low.data.polygons:
    c = low.matrix_world @ p.center
    u = int(np.clip((c.x + half) / (2 * half) * RES, 0, RES - 1))
    v = int(np.clip((1 - (c.z - (H * 0.5 - half)) / (2 * half)) * RES, 0, RES - 1))
    px = ref[v, u]
    if px[3] < 0.5:
        labels.append(0)
        continue
    d = np.minimum(((pal_disp - px[:3]) ** 2).sum(-1), ((palette - px[:3]) ** 2).sum(-1))
    labels.append(int(np.argmin(d)))
# how often the per-face projection disagrees with the texel result (area-weighted, per face at
# its UV centroid); back-facing faces separately
uvl = low.data.uv_layers.active.data
T = mask.shape[0]
full = np.concatenate([(1 - w.sum(-1, keepdims=True)).clip(0, 1), w], -1)
agree = {"all": [0.0, 0.0], "front": [0.0, 0.0], "back": [0.0, 0.0]}
for p, lab in zip(low.data.polygons, labels):
    uv = np.mean([tuple(uvl[li].uv) for li in p.loop_indices], axis=0)
    ti = int(np.clip((1 - uv[1]) * T, 0, T - 1))
    tj = int(np.clip(uv[0] * T, 0, T - 1))
    truth = int(np.argmax(full[ti, tj]))
    side = "front" if p.normal.y < 0 else "back"
    for k in ("all", side):
        agree[k][0] += p.area * (truth != lab)
        agree[k][1] += p.area
import json  # noqa: E402
stats = {k: round(100 * a / max(b, 1e-12), 2) for k, (a, b) in agree.items()}
with open(os.path.join(OUT, "projection_disagreement.json"), "w") as fh:
    json.dump({"percent_of_area_with_a_different_label": stats,
               "faces": len(labels), "note": "per-face front projection vs per-texel regions, demo creature"}, fh, indent=1)
print("DISAGREE", stats, flush=True)
mats = []
for i, col in enumerate(palette):
    m = clay(f"proj_{i}", tuple(col), 0.7)
    mats.append(m)
low.data.materials.clear()
for m in mats:
    low.data.materials.append(m)
for p, lab in zip(low.data.polygons, labels):
    p.material_index = lab
os.remove(front_path)
cycles()
for v, (ang, tgt, orth) in VIEWS.items():
    aim(ang, tgt or (0, 0, None), orth, elev=0.12 if v == "close" else 0.25)
    render(os.path.join(OUT, f"regions_proj_{v}.png"))
print("FIGURES_RENDERED")
