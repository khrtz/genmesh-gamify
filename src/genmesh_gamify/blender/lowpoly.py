"""``gamify lowpoly``: clean a generated high-poly mesh and build a low-poly game mesh with UVs.

1. Join all meshes of the input, drop floating shells (< ``shell_min_ratio`` of the largest).
2. Optionally scale to a height, put the lowest point on z = 0, centre on the base.
3. Low mesh: voxel remesh (closes cracks and self-intersections), then QuadriFlow to an even
   quad layout, or collapse decimation if QuadriFlow fails; triangulated, smooth shaded with
   no split normals (detail goes to the normal map; a closed hull keeps outline shaders working).
4. Smart UV project with island margins.
5. Measure the surface deviation between the low and the high mesh both ways.

Writes ``<name>.blend`` (``<name>_high`` hidden + ``<name>_low``), ``<name>_low.glb`` and
``<name>_lowpoly.json``.
"""

from __future__ import annotations

import math
import os
import time
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

from ..checks import mesh_stats, surface_deviation_summary, triangle_quality
from ..defaults import LowpolyConfig
from .common import import_any, log, mesh_arrays, reset, select_only, write_json


def _drop_floaters(me: bpy.types.Mesh, min_ratio: float, weld: float) -> tuple[int, int]:
    bm = bmesh.new()
    bm.from_mesh(me)
    # exporters split vertices along flat-shaded or UV seams; weld them so shells are real shells
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
    bm.verts.ensure_lookup_table()
    bm.verts.index_update()
    seen: set[int] = set()
    shells: list[list[bmesh.types.BMVert]] = []
    for v in bm.verts:
        if v.index in seen:
            continue
        stack, comp = [v], []
        seen.add(v.index)
        while stack:
            x = stack.pop()
            comp.append(x)
            for e in x.link_edges:
                w = e.other_vert(x)
                if w.index not in seen:
                    seen.add(w.index)
                    stack.append(w)
        shells.append(comp)
    shells.sort(key=len, reverse=True)
    dead = [v for c in shells if len(c) < min_ratio * len(shells[0]) for v in c]
    n_dead_shells = sum(1 for c in shells if len(c) < min_ratio * len(shells[0]))
    if dead:
        bmesh.ops.delete(bm, geom=dead, context="VERTS")
    bm.to_mesh(me)
    bm.free()
    return len(shells), n_dead_shells


def _make_manifold(ob: bpy.types.Object, merge_dist: float) -> int:
    """Prepare the voxel mesh for QuadriFlow.

    QuadriFlow refuses meshes with edges shorter than 0.1 mm on every axis (Blender's check
    compares the end points with a 1e-4 tolerance), and voxel remeshing leaves a few dozen of
    those (measured: 27 on the demo creature). Merge them, then delete any non-manifold
    vertices (possible where a part is about one voxel thin) and fill the holes.
    """
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_mode(type="VERT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=merge_dist)
    total = 0
    for _ in range(3):
        bpy.ops.mesh.select_all(action="DESELECT")
        bpy.ops.mesh.select_non_manifold(extend=False, use_wire=True, use_boundary=True, use_multi_face=True,
                                         use_non_contiguous=True, use_verts=True)
        bpy.ops.object.mode_set(mode="OBJECT")
        n = sum(v.select for v in ob.data.vertices)
        bpy.ops.object.mode_set(mode="EDIT")
        if n == 0:
            break
        total += n
        bpy.ops.mesh.delete(type="VERT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.fill_holes(sides=0)
        bpy.ops.mesh.delete_loose()
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.normals_make_consistent(inside=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    return total


def _swap_data(ob: bpy.types.Object, data: bpy.types.Mesh) -> None:
    old = ob.data
    ob.data = data
    bpy.data.meshes.remove(old)


def _deviation(src: bpy.types.Object, dst: bpy.types.Object, max_points: int = 60_000) -> np.ndarray:
    """Distances from (a sample of) ``src`` vertices to the surface of ``dst``."""
    v, _ = mesh_arrays(src)
    dv, dt = mesh_arrays(dst)
    bvh = BVHTree.FromPolygons([tuple(p) for p in dv], [tuple(t) for t in dt])
    if len(v) > max_points:
        v = v[np.random.default_rng(0).choice(len(v), max_points, replace=False)]
    out = np.empty(len(v))
    for i, p in enumerate(v):
        hit = bvh.find_nearest(tuple(p))
        out[i] = hit[3] if hit[0] is not None else np.nan
    return out[np.isfinite(out)]


def run(input_path: str, out_dir: str, name: str, cfg: LowpolyConfig) -> dict:
    t0 = time.time()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    reset()
    new = import_any(input_path)
    meshes = [o for o in new if o.type == "MESH"]
    if not meshes:
        raise RuntimeError(f"{input_path}: no mesh objects")
    select_only(meshes, meshes[0])
    bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    bpy.ops.object.convert(target="MESH")
    if len(meshes) > 1:
        bpy.ops.object.join()
    hi = bpy.context.view_layer.objects.active
    for o in list(bpy.data.objects):
        if o is not hi:
            bpy.data.objects.remove(o)
    select_only([hi], hi)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    me = hi.data
    n_in = len(me.polygons)
    co0 = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co0)
    ext = float(np.ptp(co0.reshape(-1, 3), axis=0).max()) if len(co0) else 1.0
    shells, dropped = _drop_floaters(me, cfg.shell_min_ratio, cfg.weld_per_size * ext)

    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    lo, top = co.min(0), co.max(0)
    k = 1.0 if cfg.height is None else cfg.height / float(top[2] - lo[2])
    if cfg.ground:
        base = co[co[:, 2] < lo[2] + cfg.base_band * (top[2] - lo[2])]
        cx = (base[:, 0].min() + base[:, 0].max()) / 2
        cy = (base[:, 1].min() + base[:, 1].max()) / 2
        shift = np.array([-cx, -cy, -lo[2]], np.float64)
    else:
        shift = np.zeros(3)
    co = (co + shift) * k
    me.vertices.foreach_set("co", co.ravel())
    me.update()
    height = float(co[:, 2].max() - co[:, 2].min())
    hi.name = me.name = name + "_high"
    for p in me.polygons:
        p.use_smooth = True
    log(f"high: {n_in} faces in, {len(me.polygons)} after dropping {dropped} of {shells} shells, height {height:.3f} m")

    # ---- low poly
    low = hi.copy()
    low.data = hi.data.copy()
    bpy.context.scene.collection.objects.link(low)
    low.name = low.data.name = name + "_low"
    select_only([low], low)
    t_rm = time.time()
    rm = low.modifiers.new("remesh", "REMESH")
    rm.mode = "VOXEL"
    rm_size = cfg.voxel_per_height * height
    rm.voxel_size = rm_size
    rm.adaptivity = 0.0
    bpy.ops.object.modifier_apply(modifier=rm.name)
    n_voxel = len(low.data.polygons)
    repaired = _make_manifold(low, max(2e-4, 0.05 * rm_size))
    method = "decimate"
    qf_runs = 0
    qf_rejected: dict | None = None
    if cfg.use_quadriflow:
        vox = low.data.copy()
        faces = int(cfg.target_tris / 2)
        for _ in range(2):
            try:
                n0 = len(low.data.polygons)
                qf_runs += 1
                bpy.ops.object.quadriflow_remesh(
                    target_faces=faces, use_mesh_symmetry=False, use_preserve_sharp=False,
                    use_preserve_boundary=False, preserve_attributes=False, smooth_normals=False,
                    mode="FACES", seed=cfg.quadriflow_seed)
            except Exception as e:  # noqa: BLE001 - QuadriFlow raises plain RuntimeErrors
                log("QuadriFlow failed, falling back to decimation:", e)
                break
            n1 = len(low.data.polygons)
            if n1 == n0 or n1 <= cfg.target_tris / 4:
                log("QuadriFlow returned too few faces, falling back to decimation")
                break
            method = "quadriflow"
            tris_qf = sum(len(p.vertices) - 2 for p in low.data.polygons)
            if tris_qf >= cfg.quadriflow_retry_below * cfg.target_tris:
                break
            # QuadriFlow lands under the target on shapes with thin parts; one retry, scaled
            _swap_data(low, vox.copy())
            faces = int(faces * cfg.target_tris / max(tris_qf, 1))
        if method == "quadriflow":
            # shape guard: QuadriFlow shortens thin protrusions (horns, spikes, fingers)
            dev = _deviation(hi, low, max_points=20_000)
            worst = float(np.percentile(dev, 99.9)) if len(dev) else 0.0
            if worst > cfg.quadriflow_max_deviation * height:
                qf_rejected = {"p999_deviation_mm": round(worst * 1000, 2),
                               "limit_mm": round(cfg.quadriflow_max_deviation * height * 1000, 2)}
                log(f"QuadriFlow lost shape (99.9th pct deviation {worst * 1000:.1f} mm), using decimation")
                _swap_data(low, vox.copy())
                method = "decimate"
        bpy.data.meshes.remove(vox)
    tri_now = sum(len(p.vertices) - 2 for p in low.data.polygons)
    if tri_now > cfg.target_tris * cfg.tri_tolerance:
        dec = low.modifiers.new("decimate", "DECIMATE")
        dec.decimate_type = "COLLAPSE"
        dec.ratio = cfg.target_tris / tri_now
        dec.use_collapse_triangulate = True
        bpy.ops.object.modifier_apply(modifier=dec.name)
        if method == "quadriflow":
            method = "quadriflow+decimate"
    # clean up and triangulate on the mesh data directly (the edit-mode operators did not apply
    # to the QuadriFlow result in background mode)
    bm = bmesh.new()
    bm.from_mesh(low.data)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bmesh.ops.triangulate(bm, faces=bm.faces[:], quad_method="BEAUTY", ngon_method="BEAUTY")
    bm.to_mesh(low.data)
    bm.free()
    low.data.update()
    for p in low.data.polygons:
        p.use_smooth = True
    t_remesh = time.time() - t_rm
    log(f"low: {method}, {len(low.data.polygons)} triangles ({t_remesh:.1f} s), "
        f"{repaired} non-manifold vertices repaired")

    # ---- UVs
    t_uv = time.time()
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(cfg.uv_angle_deg), island_margin=cfg.uv_island_margin,
                             area_weight=0.0, correct_aspect=True, scale_to_bounds=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    t_uv = time.time() - t_uv

    # ---- deviation, both ways
    t_dev = time.time()
    d_lh = _deviation(low, hi)
    d_hl = _deviation(hi, low)
    t_dev = time.time() - t_dev
    v, tris = mesh_arrays(low)
    st = mesh_stats(v, tris)

    # ---- save
    blend = out / f"{name}.blend"
    hi.hide_render = True
    hi.hide_set(True)
    bpy.ops.wm.save_as_mainfile(filepath=str(blend))
    glb = out / f"{name}_low.glb"
    hi.hide_set(False)
    select_only([low], low)
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format="GLB", use_selection=True, export_yup=True,
                              export_materials="NONE", export_animations=False)
    hi.hide_set(True)
    manifest = {
        "name": name,
        "input": os.path.basename(input_path),
        "blend": blend.name,
        "low_glb": glb.name,
        "high_faces_in": n_in,
        "high_faces": len(hi.data.polygons),
        "shells": shells,
        "shells_dropped": dropped,
        "height": round(height, 5),
        "transform": {"note": "working = (input + offset) * scale",
                      "offset": [round(float(x), 6) for x in shift], "scale": round(float(k), 6)},
        "voxel_size_m": round(cfg.voxel_per_height * height, 6),
        "voxel_faces": n_voxel,
        "non_manifold_vertices_repaired": repaired,
        "method": method,
        "quadriflow_runs": qf_runs,
        "quadriflow_rejected": qf_rejected,
        "target_tris": cfg.target_tris,
        "low_tris": st.triangles,
        "low_verts": st.vertices,
        "low_components": st.components,
        "low_boundary_edges": st.boundary_edges,
        "low_non_manifold_edges": st.non_manifold_edges,
        "deviation_low_to_high": surface_deviation_summary(d_lh, height),
        "low_triangle_quality": triangle_quality(v, tris),
        "deviation_high_to_low": surface_deviation_summary(d_hl, height),
        "seconds": {"remesh": round(t_remesh, 2), "uv": round(t_uv, 2), "deviation": round(t_dev, 2),
                    "total": round(time.time() - t0, 2)},
        "blender": bpy.app.version_string,
    }
    write_json(out / f"{name}_lowpoly.json", manifest)
    log(f"LOWPOLY_DONE {name}: {st.triangles} tris, deviation p95 "
        f"{manifest['deviation_high_to_low']['p95_mm']} mm, {manifest['seconds']['total']} s")
    return manifest
