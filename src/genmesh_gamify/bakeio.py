"""Read the output of ``gamify bake`` and write the output of ``gamify regions``.

``gamify bake`` writes ``<name>_bake.json`` next to the maps. It lists the files and the frame::

    {"name": "rock", "size": 2048, "files": {"position": "rock_position.npy", ...},
     "bbox_min": [...], "bbox_max": [...], "height": 1.2, ...}

All ``.npy`` arrays are in image order (row 0 at the top, v = 1), like the PNGs.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from .png import write_png
from .regions import Fields, RegionResult, RegionSpec, paint_regions

__all__ = ["load_bake", "load_fields", "run_regions", "write_regions"]


def load_bake(manifest: str | Path) -> tuple[dict[str, Any], Path]:
    """Read a bake manifest; accepts the ``_bake.json`` path or the directory holding one."""
    p = Path(manifest)
    if p.is_dir():
        found = sorted(p.glob("*_bake.json"))
        if len(found) != 1:
            raise FileNotFoundError(f"{p}: expected exactly one *_bake.json, found {len(found)}")
        p = found[0]
    return json.loads(p.read_text(encoding="utf-8")), p.parent


def load_fields(manifest: str | Path) -> Fields:
    """Build the region painter's inputs from a bake."""
    m, root = load_bake(manifest)
    files = m["files"]

    def arr(key: str) -> np.ndarray | None:
        return np.load(root / files[key]) if key in files else None

    pos, nrm, cov = arr("position"), arr("object_normal"), arr("coverage")
    if pos is None or nrm is None or cov is None:
        raise FileNotFoundError("the bake needs the position, object_normal and coverage maps")
    return Fields(pos, nrm, cov.astype(bool), curvature=arr("curvature"), ao=arr("ao"),
                  bbox_min=np.asarray(m["bbox_min"]) if "bbox_min" in m else None,
                  bbox_max=np.asarray(m["bbox_max"]) if "bbox_max" in m else None)


def write_regions(result: RegionResult, out_dir: str | Path, name: str, save_npy: bool = False) -> dict[str, Any]:
    """Write ``<name>_mask<i>.png`` (RGBA, four regions each) and ``<name>_regions.json``."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = []
    for i, a in enumerate(result.packed()):
        f = out / f"{name}_mask{i}.png"
        write_png(f, a)
        files.append(f.name)
    if save_npy:
        for n, a in result.masks.items():
            np.save(out / f"{name}_region_{n}.npy", a)
    info = {
        "name": name,
        "files": files,
        "channels": result.channel_map(),
        "share_of_covered_texels": {k: round(v, 5) for k, v in result.share.items()},
    }
    (out / f"{name}_regions.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    return info


def run_regions(manifest: str | Path, spec: RegionSpec, out_dir: str | Path | None = None,
                save_npy: bool = False) -> dict[str, Any]:
    """Paint the regions of ``spec`` on a bake and write the masks; returns the summary."""
    m, root = load_bake(manifest)
    result = paint_regions(spec, load_fields(manifest))
    return write_regions(result, out_dir or root, m["name"], save_npy)
