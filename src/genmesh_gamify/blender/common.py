"""Helpers used inside Blender (``bpy`` is only importable there)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Iterable

import bpy
import numpy as np

_T0 = time.time()


def log(*args: Any) -> None:
    print("[gamify]", *args, flush=True)


def elapsed() -> float:
    return time.time() - _T0


def reset() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_any(path: str | os.PathLike[str]) -> list[bpy.types.Object]:
    """Import a mesh file into the current scene and return the new objects."""
    p = str(path)
    ext = Path(p).suffix.lower()
    before = set(bpy.data.objects)
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=p)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=p)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=p)
    elif ext == ".ply":
        bpy.ops.wm.ply_import(filepath=p)
    elif ext == ".stl":
        bpy.ops.wm.stl_import(filepath=p)
    elif ext == ".blend":
        bpy.ops.wm.open_mainfile(filepath=p)
        return list(bpy.data.objects)
    else:
        raise ValueError(f"unsupported input format: {ext}")
    return [o for o in bpy.data.objects if o not in before]


def select_only(objs: Iterable[bpy.types.Object], active: bpy.types.Object | None = None) -> None:
    objs = list(objs)
    bpy.context.view_layer.update()
    for o in bpy.context.view_layer.objects:
        if o is not None:
            o.select_set(o in objs)
    if active is not None:
        bpy.context.view_layer.objects.active = active
    elif objs:
        bpy.context.view_layer.objects.active = objs[0]


def mesh_arrays(obj: bpy.types.Object, world: bool = True, evaluated: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """Vertices (V, 3) float64 and triangles (F, 3) int64 of a mesh object."""
    if evaluated:
        dg = bpy.context.evaluated_depsgraph_get()
        ob = obj.evaluated_get(dg)
        me = ob.to_mesh()
    else:
        ob, me = obj, obj.data
    me.calc_loop_triangles()
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    tri = np.empty(len(me.loop_triangles) * 3, np.int32)
    me.loop_triangles.foreach_get("vertices", tri)
    v = co.reshape(-1, 3).astype(np.float64)
    if world:
        m = np.array(obj.matrix_world, np.float64)
        v = v @ m[:3, :3].T + m[:3, 3]
    if evaluated:
        ob.to_mesh_clear()
    return v, tri.reshape(-1, 3).astype(np.int64)


def uv_triangles(obj: bpy.types.Object) -> np.ndarray | None:
    """UV coordinates (F, 3, 2) of the active UV layer per loop triangle, or None."""
    me = obj.data
    if not me.uv_layers:
        return None
    me.calc_loop_triangles()
    uv = np.empty(len(me.loops) * 2, np.float32)
    me.uv_layers.active.data.foreach_get("uv", uv)
    loops = np.empty(len(me.loop_triangles) * 3, np.int32)
    me.loop_triangles.foreach_get("loops", loops)
    return uv.reshape(-1, 2)[loops].reshape(-1, 3, 2)


def image_array(img: bpy.types.Image) -> np.ndarray:
    """Pixels (H, W, 4) float32 in image order (row 0 at the top)."""
    w, h = img.size
    a = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(a)
    return a.reshape(h, w, 4)[::-1].copy()


def array_image(name: str, arr: np.ndarray, colorspace: str = "Non-Color") -> bpy.types.Image:
    """A packed float image from an (H, W) or (H, W, C) array in image order.

    The colour space is set before the pixels: changing it afterwards regenerates a generated
    image and drops the pixels.
    """
    a = np.asarray(arr, np.float32)
    if a.ndim == 2:
        a = a[..., None]
    h, w, c = a.shape
    px = np.ones((h, w, 4), np.float32)
    if c == 1:
        px[..., :3] = a
    else:
        px[..., :c] = a
    img = bpy.data.images.new(name, w, h, alpha=True, float_buffer=True)
    img.colorspace_settings.name = colorspace
    img.pixels.foreach_set(px[::-1].ravel())
    img.pack()
    return img


def write_json(path: str | os.PathLike[str], data: dict[str, Any]) -> None:
    Path(path).write_text(json.dumps(data, indent=1), encoding="utf-8")


def setup_cycles_device(scene: bpy.types.Scene, device: str = "cpu") -> str:
    """The CPU, or with ``device='auto'`` the first available GPU backend."""
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    if device == "cpu":
        return "CPU"
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
    except KeyError:
        return "CPU"
    for dt in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
        try:
            prefs.compute_device_type = dt
            prefs.get_devices()
        except Exception:  # noqa: BLE001 - backend not built into this Blender
            continue
        if any(d.type == dt for d in prefs.devices):
            for d in prefs.devices:
                d.use = d.type == dt
            scene.cycles.device = "GPU"
            return dt
    return "CPU"
