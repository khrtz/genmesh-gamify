"""``gamify verify``: pass / fail gates on a game mesh, its maps and (if rigged) its clips.

Mesh gates (always): triangle budget, non-manifold edges, degenerate triangles, outward
orientation of closed meshes, UVs present / inside 0..1 / not overlapping, rest pose above the
floor. Map gates (with ``--bake``): every listed file exists, maps have the expected size.

Animation gates (when the asset has an armature and the config has an ``animation`` block):
clip names and durations, required bones, skin weights (no NaN, no unweighted vertex, sums to 1),
floor penetration over every frame of every clip, planted-foot drift in the idle clip, loop
closure of looping clips, and, per locomotion clip, that the planted foot moves backwards at a
steady speed that matches the speed the game moves the character.

Config (JSON), every key optional::

    {"triangle_budget": 10000,
     "limits": {"floor_penetration_mm": 5.0, ...},          # overrides of VerifyLimits
     "animation": {
        "fps": 30,
        "clips": {"idle": 2.0, "walk": 1.0},                # expected durations, seconds
        "loops": ["idle", "walk"],
        "idle": "idle",
        "feet": {"l": ["foot_l"], "r": ["foot_r"]},         # bones; heads, plus the last tail
        "forward": [0, -1, 0],                              # the way the character faces
        "locomotion": [{"clip": "walk", "speed": 1.2, "scale": 1.0}],
        "required_bones": ["hips", "foot_l", "foot_r"],
        "prop_material_prefix": "prop_"                     # faces allowed to touch the floor
     }}

``scale`` converts model metres to game metres (a model built 1.8 m tall shown as a 1.25 m
character has scale 1.25 / 1.8).
"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import fields, replace
from pathlib import Path
from typing import Any

import bpy
import numpy as np

from ..checks import loop_closure, max_frame_drift, mesh_stats, stance_velocities
from ..defaults import VerifyLimits
from ..maps import uv_stats
from ..report import Report
from .common import import_any, log, mesh_arrays, reset, uv_triangles


def _glb_durations(path: str) -> dict[str, float]:
    raw = Path(path).read_bytes()
    if raw[:4] != b"glTF":
        return {}
    (size,) = struct.unpack_from("<I", raw, 12)
    g = json.loads(raw[20:20 + size])
    out = {}
    for a in g.get("animations", []):
        out[a.get("name", "")] = round(max(g["accessors"][s["input"]]["max"][0] for s in a["samplers"]), 4)
    return out


def _limits(cfg: dict[str, Any]) -> VerifyLimits:
    over = cfg.get("limits", {})
    known = {f.name for f in fields(VerifyLimits)}
    bad = set(over) - known
    if bad:
        raise ValueError(f"unknown limits: {sorted(bad)}")
    return replace(VerifyLimits(), **over)


def _body(objs: list[bpy.types.Object], name: str | None) -> bpy.types.Object:
    meshes = [o for o in objs if o.type == "MESH" and not o.hide_render]
    if name:
        for cand in (name, name + "_low"):
            o = bpy.data.objects.get(cand)
            if o is not None:
                return o
    lows = [o for o in meshes if o.name.endswith("_low")]
    if lows:
        return lows[0]
    rigged = [o for o in meshes if o.find_armature() is not None]
    pool = rigged or meshes
    if not pool:
        raise RuntimeError("no mesh in the asset")
    return max(pool, key=lambda o: len(o.data.vertices))


def run(asset: str, config: dict[str, Any], bake_manifest: str | None, budget: int | None,
        name: str | None = None) -> Report:
    lim = _limits(config)
    anim = config.get("animation") or {}
    reset()
    bpy.context.scene.render.fps = int(anim.get("fps", 30))
    objs = import_any(asset)
    scene = bpy.context.scene
    if Path(asset).suffix.lower() == ".blend":
        scene.render.fps = int(anim.get("fps", scene.render.fps))
    body = _body(objs, name)
    rep = Report(asset)
    log(f"verify {Path(asset).name}: body {body.name}")

    # ------------------------------------------------------------ mesh
    v, tris = mesh_arrays(body)
    st = mesh_stats(v, tris, weld_tol=1e-6)
    budget = budget if budget is not None else config.get("triangle_budget")
    rep.info["mesh"] = {"object": body.name, "vertices": st.vertices, "triangles": st.triangles,
                        "components": st.components, "boundary_edges": st.boundary_edges,
                        "signed_volume_m3": round(st.signed_volume, 6)}
    if budget is not None:
        rep.gate("triangle_budget", st.triangles <= int(budget), st.triangles, int(budget))
    rep.gate("non_manifold_edges", st.non_manifold_edges == 0, st.non_manifold_edges, 0)
    rep.gate("degenerate_triangles", st.degenerate_triangles == 0, st.degenerate_triangles, 0)
    if st.boundary_edges == 0:
        rep.gate("closed_mesh_faces_outward", st.signed_volume > 0, round(st.signed_volume, 6), "> 0")
    below = max(0.0, -st.min_z * 1000)
    rep.gate("rest_pose_below_floor_mm", below <= lim.floor_penetration_mm, round(below, 3),
             f"<= {lim.floor_penetration_mm}")
    uvt = uv_triangles(body)
    rep.gate("uv_present", uvt is not None, uvt is not None, True, "uv")
    if uvt is not None:
        us = uv_stats(uvt, lim.uv_raster)
        rep.gate("uv_in_unit_square", us.out_of_range == 0, us.out_of_range, 0, "uv")
        rep.gate("uv_overlap", us.overlap <= lim.uv_overlap_max, round(us.overlap, 6), f"<= {lim.uv_overlap_max}", "uv")
        rep.info["uv"] = {"utilisation": round(us.utilisation, 4), "flipped_triangles": us.flipped,
                          "degenerate_uv_triangles": us.degenerate, "raster": lim.uv_raster}

    # ------------------------------------------------------------ maps
    if bake_manifest:
        mp = Path(bake_manifest)
        m = json.loads(mp.read_text(encoding="utf-8"))
        missing = [f for f in m["files"].values() if not (mp.parent / f).exists()]
        rep.gate("maps_present", not missing, missing, "all files of the manifest", "maps")
        wrong = {}
        for key, f in m["files"].items():
            p = mp.parent / f
            if not p.exists():
                continue
            shape = np.load(p, mmap_mode="r").shape[:2] if f.endswith(".npy") else _png_size(p)
            if tuple(shape) != (m["size"], m["size"]):
                wrong[key] = list(shape)
        rep.gate("maps_size", not wrong, wrong or m["size"], m["size"], "maps")
        rep.info["maps"] = {"size": m["size"], "coverage_share": m.get("coverage_share")}

    # ------------------------------------------------------------ animation
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    if arm is not None and anim:
        _animation_gates(rep, asset, arm, body, anim, lim)
    elif anim:
        rep.gate("armature_present", False, False, True, "anim")
    log(rep.summary_line())
    return rep


def _png_size(p: Path) -> tuple[int, int]:
    raw = p.read_bytes()[16:24]
    w, h = struct.unpack(">II", raw)
    return (h, w)


def _animation_gates(rep: Report, asset: str, arm: bpy.types.Object, body: bpy.types.Object,
                     anim: dict[str, Any], lim: VerifyLimits) -> None:
    scene = bpy.context.scene
    fps = scene.render.fps
    expect: dict[str, float] = anim.get("clips", {})
    actions = {a.name: a for a in bpy.data.actions}

    def action(name: str) -> bpy.types.Action | None:
        for nm, a in actions.items():
            if nm == name or nm.startswith(name + "_") or nm.startswith(name + "."):
                return a
        return None

    durations = _glb_durations(asset) if Path(asset).suffix.lower() == ".glb" else {}
    if not durations:
        for nm, a in actions.items():
            lo, hi = a.frame_range
            durations[nm] = round((hi - lo) / fps, 4)
    rep.info["clips"] = durations
    for k, want in expect.items():
        got = next((d for nm, d in durations.items() if nm == k or nm.startswith(k + "_") or nm.startswith(k + ".")), None)
        rep.gate(f"duration_{k}", got is not None and abs(got - want) <= lim.duration_tolerance_s, got, want, "anim")
    joints = [b.name for b in arm.data.bones]
    req = anim.get("required_bones", [])
    if req:
        rep.gate("required_bones", all(b in joints for b in req), [b for b in req if b not in joints], "all present", "anim")

    # weights
    bad_nan = bad_zero = bad_norm = 0
    max_dev = 0.0
    for vert in body.data.vertices:
        ws = [g.weight for g in vert.groups]
        if any(math.isnan(w) for w in ws):
            bad_nan += 1
        tot = sum(ws)
        if tot <= 1e-6:
            bad_zero += 1
        else:
            max_dev = max(max_dev, abs(tot - 1))
            bad_norm += abs(tot - 1) > lim.weight_sum_tolerance
    rep.gate("weights_nan", bad_nan == 0, bad_nan, 0, "anim")
    rep.gate("weights_zero", bad_zero == 0, bad_zero, 0, "anim")
    rep.gate("weights_normalised", bad_norm == 0, {"bad": bad_norm, "max_dev": round(max_dev, 6)},
             f"|sum-1| <= {lim.weight_sum_tolerance}", "anim")

    if arm.animation_data is None:
        arm.animation_data_create()

    def use(act: bpy.types.Action) -> None:
        arm.animation_data.action = act
        if getattr(act, "slots", None):
            arm.animation_data.action_slot = act.slots[0]

    def frames(act: bpy.types.Action) -> list[float]:
        lo, hi = act.frame_range
        n = int(round(hi - lo))
        out = [lo + i for i in range(n + 1)]
        return out + ([hi] if abs(lo + n - hi) > 1e-4 else [])

    def setf(f: float) -> None:
        scene.frame_set(int(math.floor(f)), subframe=f - math.floor(f))

    mw = np.array(arm.matrix_world, np.float64)

    def world(p: Any) -> np.ndarray:
        return mw[:3, :3] @ np.array(p, np.float64) + mw[:3, 3]

    feet: dict[str, list[str]] = anim.get("feet", {})

    def foot_points(side: str) -> np.ndarray:
        pb = arm.pose.bones
        names = feet[side]
        pts = [world(pb[n].head) for n in names] + [world(pb[names[-1]].tail)]
        return np.array(pts)

    prefix = anim.get("prop_material_prefix")
    prop_faces = set()
    if prefix and body.material_slots:
        for p in body.data.polygons:
            if body.material_slots[p.material_index].name.startswith(prefix):
                prop_faces.update(p.vertices)
    keep = np.array([i not in prop_faces for i in range(len(body.data.vertices))])

    def lowest_body_z() -> float:
        v, _ = mesh_arrays(body, evaluated=True)
        return float(v[keep[: len(v)]][:, 2].min()) if len(v) == len(keep) else float(v[:, 2].min())

    # floor penetration over every frame of every expected clip
    pen = {}
    for nm in expect:
        act = action(nm)
        if act is None:
            continue
        use(act)
        worst = 0.0       # only depth below z = 0 counts
        for f in frames(act):
            setf(f)
            worst = min(worst, lowest_body_z())
        pen[nm] = round(-worst * 1000, 3) + 0.0
    if pen:
        rep.gate("floor_penetration_mm", max(pen.values()) <= lim.floor_penetration_mm, pen,
                 f"<= {lim.floor_penetration_mm}", "anim")

    idle = anim.get("idle")
    if idle and feet and action(idle) is not None:
        use(action(idle))
        track = []
        for f in frames(action(idle)):
            setf(f)
            track.append(np.concatenate([foot_points(s) for s in feet]))
        drift = max_frame_drift(np.array(track)) * 1000
        rep.gate("idle_foot_drift_mm_per_frame", drift <= lim.idle_foot_drift_mm, round(drift, 4),
                 f"<= {lim.idle_foot_drift_mm}", "anim")

    for nm in anim.get("loops", []):
        act = action(nm)
        if act is None:
            rep.gate(f"loop_closure_{nm}_mm", False, "missing clip", f"<= {lim.loop_closure_mm}", "anim")
            continue
        use(act)
        fr = frames(act)
        setf(fr[0])
        a = np.array([world(b.head) for b in arm.pose.bones])
        setf(fr[-1])
        b = np.array([world(b.head) for b in arm.pose.bones])
        err = loop_closure(a, b) * 1000
        rep.gate(f"loop_closure_{nm}_mm", err <= lim.loop_closure_mm, round(err, 4), f"<= {lim.loop_closure_mm}", "anim")

    fwd = np.asarray(anim.get("forward", [0, -1, 0]), np.float64)
    back = -fwd / max(np.linalg.norm(fwd), 1e-9)
    for loco in anim.get("locomotion", []):
        nm = loco["clip"]
        act = action(nm)
        if act is None or not feet:
            rep.gate(f"locomotion_{nm}", False, "missing clip or feet", "present", "anim")
            continue
        use(act)
        fr = frames(act)
        tracks: dict[str, list[tuple[float, float, float]]] = {s: [] for s in feet}
        for f in fr:
            setf(f)
            for s in feet:
                p = foot_points(s)
                tracks[s].append((f / fps, float(p[:, 2].min()), float((p @ back).mean())))
        ground = min(h for s in feet for _, h, _ in tracks[s])
        speeds = []
        stance = {}
        for s in feet:
            arr = np.array(tracks[s])
            vel = stance_velocities(arr[:, 0], arr[:, 1], arr[:, 2], lim.contact_height_m, ground)
            stance[s] = {"frames": int(len(vel)), "min": round(float(vel.min()), 4) if len(vel) else None,
                         "max": round(float(vel.max()), 4) if len(vel) else None}
            speeds += list(vel)
        if speeds:
            mean = float(np.mean(speeds))
            spread = float(np.max(np.abs(np.array(speeds) - mean)) / abs(mean)) if mean else 1.0
        else:
            mean, spread = 0.0, 1.0
        scale = float(loco.get("scale", 1.0))
        want = float(loco["speed"])
        rep.info.setdefault("locomotion", {})[nm] = {"stance_speeds_m_per_s": stance, "mean_m_per_s": round(mean, 4)}
        rep.gate(f"{nm}_stance_moves_backwards", mean > 0 and all(x > 0 for x in speeds), round(mean, 4), "> 0", "anim")
        rep.gate(f"{nm}_stance_steady_speed", spread <= lim.stance_speed_spread, round(spread, 4),
                 f"<= {lim.stance_speed_spread}", "anim")
        game = mean * scale
        rep.gate(f"{nm}_speed_matches_game", abs(game - want) / want <= lim.speed_tolerance,
                 {"stance_game_m_per_s": round(game, 4), "game_m_per_s": want}, f"within {lim.speed_tolerance:.0%}", "anim")
