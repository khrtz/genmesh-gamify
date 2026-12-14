"""``gamify bake``: bake maps of the high surface onto the low mesh's UVs (Cycles, selected to
active, with a cage extrusion).

Writes, for ``<name>``:

==========================  =============================================================
``_normal.png``             tangent-space normal, OpenGL convention (+Y up; Godot, Blender)
``_ao.png`` / ``.npy``      ambient occlusion of the high surface (1 = open)
``_curvature.png`` / .npy   Cycles pointiness normalised around its median (0.5 = flat)
``_position.npy``           (H, W, 3) float32 position of the high surface per texel, metres
``_object_normal.npy``      (H, W, 3) float32 object-space normal of the high surface
``_coverage.npy``           (H, W) bool, texel lies inside a UV island
``_bake.json``              manifest (files, size, bounding box, timings)
==========================  =============================================================

All arrays are in image order (row 0 at the top), the same as the PNGs.
"""

from __future__ import annotations

import time
from pathlib import Path

import bpy
import numpy as np

from ..defaults import BakeConfig
from ..maps import normalize_curvature
from ..png import write_png
from .common import image_array, log, select_only, setup_cycles_device, write_json


def _find(name: str | None) -> tuple[bpy.types.Object, bpy.types.Object, str]:
    objs = bpy.data.objects
    if name is None:
        lows = [o for o in objs if o.type == "MESH" and o.name.endswith("_low")]
        if len(lows) != 1:
            raise RuntimeError("cannot tell the low mesh apart; pass --name")
        name = lows[0].name[: -len("_low")]
    lo, hi = objs.get(name + "_low"), objs.get(name + "_high")
    if lo is None or hi is None:
        raise RuntimeError(f"expected objects {name}_low and {name}_high (from gamify lowpoly)")
    return lo, hi, name


def run(blend: str, out_dir: str | None, name: str | None, cfg: BakeConfig) -> dict:
    t0 = time.time()
    bpy.ops.wm.open_mainfile(filepath=blend)
    low, hi, name = _find(name)
    out = Path(out_dir) if out_dir else Path(blend).parent
    out.mkdir(parents=True, exist_ok=True)
    hi.hide_set(False)
    hi.hide_render = False
    co = np.empty(len(hi.data.vertices) * 3, np.float32)
    hi.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    bmin, bmax = co.min(0), co.max(0)
    height = float(bmax[2] - bmin[2])
    size = cfg.size

    scene = bpy.context.scene
    device = setup_cycles_device(scene, cfg.device)
    log(f"bake on {device}, {size}px, {cfg.samples} samples")
    scene.cycles.samples = cfg.samples
    bk = scene.render.bake
    bk.use_selected_to_active = True
    bk.cage_extrusion = cfg.cage_per_height * height
    bk.max_ray_distance = cfg.ray_per_height * height
    bk.margin = cfg.margin_px
    bk.margin_type = "EXTEND"

    lm = bpy.data.materials.new(name + "_bake_target")
    low.data.materials.clear()
    low.data.materials.append(lm)
    tn = lm.node_tree.nodes.new("ShaderNodeTexImage")
    lm.node_tree.nodes.active = tn

    hm = bpy.data.materials.new(name + "_bake_source")
    nt = hm.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    hout = nt.nodes.new("ShaderNodeOutputMaterial")
    hem = nt.nodes.new("ShaderNodeEmission")
    hgeo = nt.nodes.new("ShaderNodeNewGeometry")
    hdif = nt.nodes.new("ShaderNodeBsdfDiffuse")
    hi.data.materials.clear()
    hi.data.materials.append(hm)
    select_only([hi, low], low)

    times: dict[str, float] = {}

    def image(tag: str, color: tuple[float, float, float, float], float_buf: bool) -> bpy.types.Image:
        nm = f"{name}_{tag}"
        if nm in bpy.data.images:
            bpy.data.images.remove(bpy.data.images[nm])
        img = bpy.data.images.new(nm, size, size, alpha=False, float_buffer=float_buf)
        img.generated_color = color
        img.colorspace_settings.name = "Non-Color"
        return img

    def bake(kind: str, img: bpy.types.Image, tag: str, **kw: object) -> np.ndarray:
        tn.image = img
        t = time.time()
        bpy.ops.object.bake(type=kind, **kw)
        times[tag] = round(time.time() - t, 2)
        log(f"baked {tag} in {times[tag]} s")
        return image_array(img)

    files: dict[str, str] = {}
    want = set(cfg.maps)

    nt.links.new(hdif.outputs[0], hout.inputs[0])
    if "normal" in want:
        a = bake("NORMAL", image("normal", (0.5, 0.5, 1, 1), False), "normal", normal_space="TANGENT")
        files["normal"] = f"{name}_normal.png"
        write_png(out / files["normal"], a[..., :3])
    ao = None
    if "ao" in want:
        ao = bake("AO", image("ao", (1, 1, 1, 1), True), "ao")[..., 0]

    nt.links.new(hem.outputs[0], hout.inputs[0])
    raw_curv = None
    if "curvature" in want:
        nt.links.new(hgeo.outputs["Pointiness"], hem.inputs["Color"])
        raw_curv = bake("EMIT", image("curvraw", (0.5, 0.5, 0.5, 1), True), "curvature")[..., 0]
    if "position" in want:
        nt.links.new(hgeo.outputs["Position"], hem.inputs["Color"])
        pos = bake("EMIT", image("position", (0, 0, -9, 1), True), "position")[..., :3]
        files["position"] = f"{name}_position.npy"
        np.save(out / files["position"], pos.astype(np.float32))
    if "object_normal" in want:
        nt.links.new(hgeo.outputs["Normal"], hem.inputs["Color"])
        onr = bake("EMIT", image("object_normal", (0, 0, 0, 1), True), "object_normal")[..., :3]
        files["object_normal"] = f"{name}_object_normal.npy"
        np.save(out / files["object_normal"], onr.astype(np.float32))

    # coverage: constant white with margin 0 (the margin fill would copy neighbours otherwise)
    bk.margin = 0
    for link in list(nt.links):
        if link.to_node == hem and link.to_socket.name == "Color":
            nt.links.remove(link)
    hem.inputs["Color"].default_value = (1, 1, 1, 1)
    cov = bake("EMIT", image("coverage", (0, 0, 0, 1), True), "coverage")[..., 0] > 0.5
    bk.margin = cfg.margin_px
    files["coverage"] = f"{name}_coverage.npy"
    np.save(out / files["coverage"], cov)

    if ao is not None:
        files["ao"] = f"{name}_ao.npy"
        files["ao_png"] = f"{name}_ao.png"
        np.save(out / files["ao"], ao.astype(np.float32))
        write_png(out / files["ao_png"], ao)
    if raw_curv is not None:
        curv = normalize_curvature(raw_curv, cov, cfg.curvature_percentile)
        files["curvature"] = f"{name}_curvature.npy"
        files["curvature_png"] = f"{name}_curvature.png"
        np.save(out / files["curvature"], curv)
        write_png(out / files["curvature_png"], curv)

    lm.node_tree.nodes.remove(tn)
    hi.hide_render = True
    hi.hide_set(True)
    manifest = {
        "name": name,
        "size": size,
        "device": device,
        "samples": cfg.samples,
        "files": files,
        "bbox_min": [round(float(x), 6) for x in bmin],
        "bbox_max": [round(float(x), 6) for x in bmax],
        "height": round(height, 5),
        "cage_extrusion_m": round(bk.cage_extrusion, 6),
        "max_ray_distance_m": round(bk.max_ray_distance, 6),
        "coverage_share": round(float(cov.mean()), 5),
        "seconds": {**times, "total": round(time.time() - t0, 2)},
        "blender": bpy.app.version_string,
    }
    write_json(out / f"{name}_bake.json", manifest)
    log(f"BAKE_DONE {name}: {len(files)} files, coverage {manifest['coverage_share']:.3f}, "
        f"{manifest['seconds']['total']} s")
    return manifest
