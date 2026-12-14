"""Procedural demo inputs, so the pipeline can be tried and tested without generated assets.

``rock``      a displaced icosphere, about 330k triangles (ico level 8), 0.9 m tall
``creature``  a small horned biped from spheres, capsules and cones fused by a voxel remesh,
              with fine surface noise; about 1.3 m tall, facing -Y, a few hundred thousand triangles
``walker``    a tiny rigged figure (body and two feet) with ``idle`` and ``walk`` clips, for the
              animation gates; ``faulty=True`` sinks the stance 12 mm below the floor and shortens
              the stride by 20 %

The shapes stand in for generator output: dense, triangulated, noisy surfaces with no usable
topology or UVs. They are not meant to look like any particular generator's output.
"""

from __future__ import annotations

import math
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

from .common import log, reset, select_only

# creature layout (metres, facing -Y); examples/regions/creature.json uses the same numbers
CREATURE = {
    "torso": ((0.0, 0.0, 0.62), 0.21, (1.0, 0.82, 1.45)),
    "belly": ((0.0, -0.05, 0.52), 0.17, None),
    "head": ((0.0, -0.02, 0.99), 0.16, None),
    "snout": ((0.0, -0.13, 0.95), 0.085, (1.1, 1.0, 0.8)),
    "horn_base": (0.085, 0.0, 1.10),
    "horn_tip": (0.17, 0.04, 1.30),
    "shoulder": (0.19, 0.0, 0.86),
    "hand": (0.33, -0.04, 0.52),
    "hip": (0.11, 0.0, 0.42),
    "foot": (0.13, -0.03, 0.06),
}


def _apply_all(ob: bpy.types.Object) -> None:
    select_only([ob], ob)
    for m in list(ob.modifiers):
        bpy.ops.object.modifier_apply(modifier=m.name)


def _export(objs: list[bpy.types.Object], path: str, animations: bool = False) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    select_only(objs, objs[0])
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True, export_yup=True,
                              export_materials="NONE", export_animations=animations,
                              **({"export_animation_mode": "ACTIONS", "export_force_sampling": False,
                                  "export_anim_slide_to_zero": False, "export_skins": True}
                                 if animations else {}))


def _noise(ob: bpy.types.Object, kind: str, size: float, strength: float, seed: int, depth: int = 2) -> None:
    tex = bpy.data.textures.new(f"{kind}_{size}", kind)
    if kind == "CLOUDS":
        tex.noise_scale = size
        tex.noise_depth = depth
    elif kind == "VORONOI":
        tex.noise_scale = size
        tex.distance_metric = "DISTANCE"
    anchor = bpy.data.objects.new(f"anchor_{kind}_{size}", None)
    bpy.context.scene.collection.objects.link(anchor)
    rng = np.random.default_rng(seed)
    anchor.location = Vector(rng.uniform(-50, 50, 3).tolist())
    m = ob.modifiers.new(f"disp_{kind}_{size}", "DISPLACE")
    m.texture = tex
    m.texture_coords = "OBJECT"
    m.texture_coords_object = anchor
    m.strength = strength
    m.mid_level = 0.5


def rock(path: str, seed: int = 0) -> None:
    reset()
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=8, radius=0.5)
    ob = bpy.context.active_object
    ob.name = "rock"
    ob.scale = (1.25, 0.95, 0.8)
    select_only([ob], ob)
    bpy.ops.object.transform_apply(scale=True)
    _noise(ob, "CLOUDS", 0.45, 0.28, seed, depth=3)
    _noise(ob, "VORONOI", 0.18, 0.06, seed + 1)
    _noise(ob, "CLOUDS", 0.04, 0.012, seed + 2, depth=2)
    _apply_all(ob)
    for o in list(bpy.data.objects):
        if o.type == "EMPTY":
            bpy.data.objects.remove(o)
    log(f"rock: {len(ob.data.polygons)} faces")
    _export([ob], path)


def _sphere(co: tuple[float, float, float], r: float,
            scale: tuple[float, float, float] = (1.0, 1.0, 1.0)) -> bpy.types.Object:
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=r, location=co)
    ob = bpy.context.active_object
    ob.scale = scale
    return ob


def _capsule(a: tuple[float, float, float], b: tuple[float, float, float], r: float,
             r_end: float | None = None) -> list[bpy.types.Object]:
    va, vb = Vector(a), Vector(b)
    r2 = r if r_end is None else r_end
    bpy.ops.mesh.primitive_cone_add(vertices=48, radius1=r, radius2=r2, depth=(vb - va).length,
                                    location=(va + vb) / 2)
    cyl = bpy.context.active_object
    cyl.rotation_mode = "QUATERNION"
    cyl.rotation_quaternion = Vector((0, 0, 1)).rotation_difference((vb - va).normalized())
    return [cyl, _sphere(a, r), _sphere(b, r2)]


def creature(path: str, seed: int = 0) -> None:
    """Spheres, capsules and two cones, fused by a voxel remesh, lightly smoothed, with fine noise."""
    reset()
    C = CREATURE
    parts: list[bpy.types.Object] = []
    for key in ("torso", "belly", "head", "snout"):
        co, r, size = C[key]
        parts.append(_sphere(co, r, size or (1.0, 1.0, 1.0)))
    for sx in (-1, 1):
        def m(p: tuple[float, float, float]) -> tuple[float, float, float]:
            return (sx * p[0], p[1], p[2])
        parts += _capsule(m(C["shoulder"]), m(C["hand"]), 0.055, 0.05)
        parts.append(_sphere(m(C["hand"]), 0.062, (1.0, 1.0, 1.15)))
        parts += _capsule(m(C["hip"]), m(C["foot"]), 0.085, 0.065)
        parts.append(_sphere(m((C["foot"][0], C["foot"][1] - 0.05, C["foot"][2])), 0.07, (1.0, 1.6, 0.8)))
        parts.append(_sphere(m((0.06, -0.125, 1.03)), 0.032))          # brow ridges
        a = Vector(m(C["horn_base"]))
        b = Vector(m(C["horn_tip"]))
        bpy.ops.mesh.primitive_cone_add(vertices=48, radius1=0.045, radius2=0.004, depth=(b - a).length,
                                        location=(a + b) / 2)
        cone = bpy.context.active_object
        cone.rotation_mode = "QUATERNION"
        cone.rotation_quaternion = Vector((0, 0, 1)).rotation_difference((b - a).normalized())
        parts.append(cone)
    select_only(parts, parts[0])
    bpy.ops.object.join()
    body = bpy.context.active_object
    body.name = "creature"
    select_only([body], body)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    rm = body.modifiers.new("fuse", "REMESH")
    rm.mode = "VOXEL"
    rm.voxel_size = 0.0035
    sm = body.modifiers.new("smooth", "SMOOTH")       # light: soften the voxel steps only
    sm.factor = 0.5
    sm.iterations = 3
    _apply_all(body)
    _noise(body, "CLOUDS", 0.035, 0.006, seed, depth=2)
    _noise(body, "VORONOI", 0.05, 0.004, seed + 1)
    _apply_all(body)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.quads_convert_to_tris()
    bpy.ops.object.mode_set(mode="OBJECT")
    for o in list(bpy.data.objects):
        if o.type == "EMPTY":
            bpy.data.objects.remove(o)
    log(f"creature: {len(body.data.polygons)} faces")
    _export([body], path)


def walker(path: str, faulty: bool = False) -> None:
    """Body on two feet; 30 fps; ``walk`` 1.0 s at 0.6 m/s, ``idle`` 2.0 s."""
    reset()
    scene = bpy.context.scene
    scene.render.fps = 30
    sink = -0.012 if faulty else 0.0
    stride = 0.3 * (0.8 if faulty else 1.0)       # stance covers ``stride`` in 0.5 s

    arm_data = bpy.data.armatures.new("Armature")
    arm = bpy.data.objects.new("Armature", arm_data)
    scene.collection.objects.link(arm)
    select_only([arm], arm)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm_data.edit_bones
    hips = eb.new("hips")
    hips.head, hips.tail = (0, 0, 0.45), (0, 0, 0.75)
    for side, x in (("l", 0.12), ("r", -0.12)):
        b = eb.new(f"foot_{side}")
        b.head, b.tail = (x, 0, 0.0), (x, 0, 0.1)
    bpy.ops.object.mode_set(mode="OBJECT")

    meshes = []
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=0.22, location=(0, 0, 0.62))
    torso = bpy.context.active_object
    torso.scale = (1.0, 0.8, 1.15)
    meshes.append((torso, "hips"))
    for side, x in (("l", 0.12), ("r", -0.12)):
        bpy.ops.mesh.primitive_cube_add(size=1, location=(x, -0.03, 0.035))
        foot = bpy.context.active_object
        foot.scale = (0.09, 0.16, 0.07)
        meshes.append((foot, f"foot_{side}"))
    for ob, bone in meshes:
        select_only([ob], ob)
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        vg = ob.vertex_groups.new(name=bone)
        vg.add(list(range(len(ob.data.vertices))), 1.0, "REPLACE")
    select_only([m for m, _ in meshes], meshes[0][0])
    bpy.ops.object.join()
    body = bpy.context.active_object
    body.name = "walker_body"
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.01)
    bpy.ops.object.mode_set(mode="OBJECT")
    body.parent = arm
    mod = body.modifiers.new("Armature", "ARMATURE")
    mod.object = arm

    arm.animation_data_create()
    pbs = arm.pose.bones

    def local(pb: bpy.types.PoseBone, offset: tuple[float, float, float]) -> Vector:
        return pb.bone.matrix_local.to_3x3().inverted() @ Vector(offset)

    def key(pb: bpy.types.PoseBone, frame: int, offset: tuple[float, float, float]) -> None:
        pb.location = local(pb, offset)
        pb.keyframe_insert("location", frame=frame)

    def new_action(name: str) -> bpy.types.Action:
        act = bpy.data.actions.new(name)
        act.use_fake_user = True
        arm.animation_data.action = act
        return act

    # walk: 30 frames; stance (15 frames) the foot slides back by ``stride``, swing it returns
    walk = new_action("walk")
    for f in range(31):
        for side, phase in (("l", 0.0), ("r", 0.5)):
            u = (f / 30.0 + phase) % 1.0
            if u < 0.5:
                y = -stride / 2 + stride * (u / 0.5)
                z = sink
            else:
                s = (u - 0.5) / 0.5
                y = stride / 2 - stride * s
                z = 0.07 * math.sin(math.pi * s)
            key(pbs[f"foot_{side}"], f, (0.0, y, z))
        key(pbs["hips"], f, (0.0, 0.0, 0.015 * math.cos(4 * math.pi * f / 30.0) + sink))
    # idle: 60 frames, feet planted, body breathes
    new_action("idle")
    for f in range(61):
        for side in "lr":
            key(pbs[f"foot_{side}"], f, (0.0, 0.0, 0.0))
        key(pbs["hips"], f, (0.0, 0.0, 0.01 * math.sin(2 * math.pi * f / 60.0)))
    for act in bpy.data.actions:
        for fc in _fcurves(act):
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
    arm.animation_data.action = walk
    for nla_act in (bpy.data.actions["walk"], bpy.data.actions["idle"]):
        tr = arm.animation_data.nla_tracks.new()
        tr.name = nla_act.name
        tr.strips.new(nla_act.name, 0, nla_act)
    arm.animation_data.action = None
    log(f"walker: {len(body.data.polygons)} faces, faulty={faulty}")
    _export([arm, body], path, animations=True)


def _fcurves(act: bpy.types.Action) -> list[bpy.types.FCurve]:
    """F-curves of an action, for both legacy and slotted (layered) actions."""
    if hasattr(act, "layers") and act.layers:
        out = []
        for layer in act.layers:
            for strip in layer.strips:
                for bag in strip.channelbags:
                    out.extend(bag.fcurves)
        return out
    return list(getattr(act, "fcurves", []))


__all__ = ["CREATURE", "creature", "rock", "walker"]
