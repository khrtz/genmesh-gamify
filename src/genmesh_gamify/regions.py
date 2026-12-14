"""Paint region masks per texel from baked surface positions and normals.

The bake stores, for every texel of the low mesh's UV layout, the 3D position and the normal of
the high-poly surface it came from. A region is a condition on those values (position, normal,
height, distance to a point or segment, curvature, AO). Because each texel is evaluated on its own,
region edges are curves at texel resolution instead of the low mesh's triangle edges, and the back
and the sides of the model get regions like the front does.

A spec is a plain dict (from JSON or YAML)::

    {
      "soft": 0.006,                      # default soft-edge width, metres
      "regions": [
        {"name": "moss", "where": {"all": [{"facing": {"direction": "up", "min": 0.55}},
                                           {"height": {"min": 0.35, "relative": true}}]}},
        {"name": "band", "where": {"height": {"min": 0.9, "max": 1.0}}, "mode": "over"}
      ]
    }

Conditions (each returns a weight in [0, 1]):

``height`` / ``range``
    ``{"axis": "z", "min": .., "max": .., "relative": false, "abs": false}``. ``height`` is
    ``range`` on z. ``relative`` measures in 0..1 of the covered bounding box; ``abs`` uses |coord|.
``facing``
    ``{"direction": "up"|"down"|"front"|"back"|"left"|"right"|[x, y, z], "min": .., "max": ..}``
    on the dot product of the surface normal with the direction. Front is -Y.
``sphere``
    ``{"center": [x, y, z], "radius": r}``
``capsule``
    ``{"a": [x, y, z], "b": [x, y, z], "radius": r}`` (distance to a segment, e.g. a limb or a horn)
``box``
    ``{"min": [x, y, z], "max": [x, y, z], "relative": false}``
``plane``
    ``{"point": [x, y, z], "normal": [x, y, z]}``: the side the normal points to
``profile``
    ``{"along": "z", "across": "x", "points": [[t, half_width], ...]}``: inside a panel whose
    half-width varies along an axis (a tabard, a stripe down the back)
``curvature`` / ``ao``
    ``{"min": .., "max": ..}`` on the baked maps (curvature 0.5 = flat, > 0.5 convex)

Geometric conditions accept ``"mirror": "x"`` (evaluate on |x|, describe one side only) and
``"soft"`` (edge width; metres, or cosine units for ``facing``, map units for ``curvature`` / ``ao``).
Combinators: ``{"all": [...]}``, ``{"any": [...]}``, ``{"not": {...}}``; a dict with several
condition keys is an implicit ``all``.

Regions are applied in order. With ``"mode": "over"`` (default) a region takes its share away
from the regions before it, so a belt painted after a torso region cuts through it. With
``"mode": "add"`` it does not.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from .defaults import RegionDefaults
from .maps import fill_margin

__all__ = [
    "Fields",
    "Region",
    "RegionSpec",
    "RegionResult",
    "RegionSpecError",
    "evaluate",
    "load_region_spec",
    "paint_regions",
    "smoothstep",
]

DIRECTIONS: dict[str, tuple[float, float, float]] = {
    "up": (0.0, 0.0, 1.0),
    "down": (0.0, 0.0, -1.0),
    "front": (0.0, -1.0, 0.0),
    "back": (0.0, 1.0, 0.0),
    "left": (1.0, 0.0, 0.0),   # the character's left when it faces -Y
    "right": (-1.0, 0.0, 0.0),
}
AXES = {"x": 0, "y": 1, "z": 2}
GEOMETRIC = {"height", "range", "sphere", "capsule", "box", "plane", "profile"}
MAP_CONDS = {"curvature", "ao"}
COMBINATORS = {"all", "any", "not"}
CONDITIONS = GEOMETRIC | MAP_CONDS | {"facing"}


class RegionSpecError(ValueError):
    """The region spec is malformed (unknown condition, missing key, wrong shape)."""


@dataclass
class Fields:
    """Per-texel inputs of the region painter, all with the same (H, W) leading shape.

    Arrays are in image order (row 0 is the top of the UV square, v = 1), as written by
    ``gamify bake``.
    """

    position: np.ndarray            # (H, W, 3) float32, metres
    normal: np.ndarray              # (H, W, 3) float32, unit object-space normal
    coverage: np.ndarray            # (H, W) bool, texel lies inside a UV island
    curvature: np.ndarray | None = None   # (H, W) float32, 0.5 = flat
    ao: np.ndarray | None = None          # (H, W) float32, 1 = open
    bbox_min: np.ndarray | None = None
    bbox_max: np.ndarray | None = None

    def __post_init__(self) -> None:
        self.position = np.asarray(self.position, np.float32)
        self.normal = np.asarray(self.normal, np.float32)
        self.coverage = np.asarray(self.coverage, bool)
        if self.position.shape[:2] != self.coverage.shape or self.normal.shape != self.position.shape:
            raise ValueError("position, normal and coverage must share the (H, W) shape")
        if self.bbox_min is None or self.bbox_max is None:
            pts = self.position[self.coverage] if self.coverage.any() else self.position.reshape(-1, 3)
            self.bbox_min = pts.min(0)
            self.bbox_max = pts.max(0)
        self.bbox_min = np.asarray(self.bbox_min, np.float32)
        self.bbox_max = np.asarray(self.bbox_max, np.float32)

    @property
    def shape(self) -> tuple[int, int]:
        return self.coverage.shape  # type: ignore[return-value]

    def relative(self, p: np.ndarray) -> np.ndarray:
        ext = np.maximum(self.bbox_max - self.bbox_min, 1e-9)
        return (p - self.bbox_min) / ext


@dataclass
class Region:
    name: str
    where: Mapping[str, Any]
    mode: str = "over"
    soft: float | None = None


@dataclass
class RegionSpec:
    regions: list[Region]
    soft: float = RegionDefaults.soft_m
    soft_dot: float = RegionDefaults.soft_dot
    margin_iterations: int = RegionDefaults.margin_iterations

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "RegionSpec":
        if "regions" not in d or not isinstance(d["regions"], Sequence):
            raise RegionSpecError("spec needs a 'regions' list")
        regions = []
        names: set[str] = set()
        for i, r in enumerate(d["regions"]):
            if not isinstance(r, Mapping) or "name" not in r or "where" not in r:
                raise RegionSpecError(f"region #{i} needs 'name' and 'where'")
            name = str(r["name"])
            if name in names or name == "base":
                raise RegionSpecError(f"region name {name!r} is reserved or used twice")
            names.add(name)
            mode = r.get("mode", "over")
            if mode not in ("over", "add"):
                raise RegionSpecError(f"region {name!r}: mode must be 'over' or 'add'")
            _validate(r["where"], f"region {name!r}")
            regions.append(Region(name, r["where"], mode, r.get("soft")))
        return cls(
            regions,
            float(d.get("soft", RegionDefaults.soft_m)),
            float(d.get("soft_dot", RegionDefaults.soft_dot)),
            int(d.get("margin_iterations", RegionDefaults.margin_iterations)),
        )


@dataclass
class RegionResult:
    masks: dict[str, np.ndarray]           # name -> (H, W) float32 in [0, 1]
    base: np.ndarray                       # (H, W) what no region claims
    share: dict[str, float] = field(default_factory=dict)   # of covered texels, incl. "base"

    def packed(self) -> list[np.ndarray]:
        """Regions packed four to an RGBA array, in spec order (unused channels are 0)."""
        names = list(self.masks)
        out = []
        for k in range(0, max(len(names), 1), 4):
            h, w = self.base.shape
            a = np.zeros((h, w, 4), np.float32)
            for c, n in enumerate(names[k:k + 4]):
                a[..., c] = self.masks[n]
            out.append(a)
        return out

    def channel_map(self) -> dict[str, str]:
        """Region name -> ``"<image index>.<RGBA channel>"``."""
        return {n: f"{i // 4}.{'RGBA'[i % 4]}" for i, n in enumerate(self.masks)}


def load_region_spec(path: str | Path) -> RegionSpec:
    """Read a spec from ``.json`` or ``.yaml`` / ``.yml`` (YAML needs PyYAML)."""
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore[import-untyped]
        except ImportError as e:  # pragma: no cover - depends on the environment
            raise RegionSpecError("YAML specs need PyYAML: pip install 'genmesh-gamify[yaml]'") from e
        data = yaml.safe_load(text)
    else:
        data = json.loads(text)
    return RegionSpec.from_dict(data)


def smoothstep(x: np.ndarray, e0: float, e1: float) -> np.ndarray:
    """Hermite step from 0 at ``e0`` to 1 at ``e1``; a hard step at ``e0`` when they are equal."""
    if e1 <= e0:
        return (x >= e0).astype(np.float32)
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return (t * t * (3.0 - 2.0 * t)).astype(np.float32)


def _soft(d: np.ndarray, width: float) -> np.ndarray:
    """Signed distance (positive inside) to a weight with a soft edge of ``width`` around 0."""
    return smoothstep(d, -width / 2.0, width / 2.0)


def _validate(cond: Any, where: str) -> None:
    if not isinstance(cond, Mapping) or not cond:
        raise RegionSpecError(f"{where}: a condition must be a non-empty mapping")
    for k, v in cond.items():
        if k in ("all", "any"):
            if not isinstance(v, Sequence) or isinstance(v, (str, bytes)) or not v:
                raise RegionSpecError(f"{where}: '{k}' needs a non-empty list")
            for c in v:
                _validate(c, where)
        elif k == "not":
            _validate(v, where)
        elif k in CONDITIONS:
            if not isinstance(v, Mapping):
                raise RegionSpecError(f"{where}: '{k}' needs a mapping of parameters")
            _check_params(k, v, where)
        else:
            raise RegionSpecError(f"{where}: unknown condition {k!r}")


_REQUIRED = {
    "sphere": ("center", "radius"),
    "capsule": ("a", "b", "radius"),
    "box": ("min", "max"),
    "plane": ("point", "normal"),
    "profile": ("points",),
    "facing": ("direction",),
}


def _check_params(k: str, v: Mapping[str, Any], where: str) -> None:
    for req in _REQUIRED.get(k, ()):
        if req not in v:
            raise RegionSpecError(f"{where}: '{k}' needs '{req}'")
    if k in ("height", "range", "curvature", "ao", "facing") and "min" not in v and "max" not in v:
        raise RegionSpecError(f"{where}: '{k}' needs 'min' and/or 'max'")
    if k == "range" and v.get("axis", "z") not in AXES:
        raise RegionSpecError(f"{where}: 'range' axis must be x, y or z")
    if k == "facing" and isinstance(v["direction"], str) and v["direction"] not in DIRECTIONS:
        raise RegionSpecError(f"{where}: unknown direction {v['direction']!r}")
    if "mirror" in v and v["mirror"] not in AXES:
        raise RegionSpecError(f"{where}: mirror must be x, y or z")
    if k == "profile":
        pts = np.asarray(v["points"], float)
        if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 2:
            raise RegionSpecError(f"{where}: profile points must be [[t, half_width], ...] (2 or more)")


def _vec(v: Any) -> np.ndarray:
    a = np.asarray(v, np.float32)
    if a.shape != (3,):
        raise RegionSpecError(f"expected a 3-vector, got {v!r}")
    return a


def _position(f: Fields, params: Mapping[str, Any]) -> np.ndarray:
    p = f.position
    m = params.get("mirror")
    if m:
        p = p.copy()
        i = AXES[m]
        p[..., i] = np.abs(p[..., i])
    return p


def _interval(x: np.ndarray, params: Mapping[str, Any]) -> np.ndarray:
    """Signed distance to the interval [min, max] (positive inside)."""
    d = np.full(x.shape, np.inf, np.float32)
    if "min" in params:
        d = np.minimum(d, x - float(params["min"]))
    if "max" in params:
        d = np.minimum(d, float(params["max"]) - x)
    return d


def evaluate(cond: Mapping[str, Any], f: Fields, soft: float = RegionDefaults.soft_m,
             soft_dot: float = RegionDefaults.soft_dot) -> np.ndarray:
    """Weight in [0, 1] per texel for one condition (see the module docstring)."""
    parts = []
    for k, v in cond.items():
        if k == "all":
            parts.append(np.minimum.reduce([evaluate(c, f, soft, soft_dot) for c in v]))
        elif k == "any":
            parts.append(np.maximum.reduce([evaluate(c, f, soft, soft_dot) for c in v]))
        elif k == "not":
            parts.append(1.0 - evaluate(v, f, soft, soft_dot))
        else:
            parts.append(_primitive(k, v, f, soft, soft_dot))
    w = parts[0] if len(parts) == 1 else np.minimum.reduce(parts)
    return w.astype(np.float32)


def _primitive(k: str, v: Mapping[str, Any], f: Fields, soft: float, soft_dot: float) -> np.ndarray:
    if k in ("height", "range"):
        axis = AXES["z" if k == "height" else v.get("axis", "z")]
        p = _position(f, v)
        if v.get("relative"):
            p = f.relative(p)
        x = p[..., axis]
        if v.get("abs"):
            x = np.abs(x)
        width = float(v.get("soft", soft))
        if v.get("relative"):
            width = width / max(float(f.bbox_max[axis] - f.bbox_min[axis]), 1e-9)
        return _soft(_interval(x, v), width)
    if k == "facing":
        dvec = np.asarray(DIRECTIONS[v["direction"]] if isinstance(v["direction"], str) else v["direction"], np.float32)
        dvec = dvec / max(float(np.linalg.norm(dvec)), 1e-9)
        dot = (f.normal * dvec).sum(-1)
        return _soft(_interval(dot, v), float(v.get("soft", soft_dot)))
    if k in MAP_CONDS:
        arr = f.curvature if k == "curvature" else f.ao
        if arr is None:
            raise RegionSpecError(f"condition '{k}' needs the {k} map")
        return _soft(_interval(np.asarray(arr, np.float32), v), float(v.get("soft", 0.05)))
    p = _position(f, v)
    width = float(v.get("soft", soft))
    if k == "sphere":
        d = float(v["radius"]) - np.linalg.norm(p - _vec(v["center"]), axis=-1)
    elif k == "capsule":
        a, b = _vec(v["a"]), _vec(v["b"])
        ab = b - a
        t = np.clip(((p - a) * ab).sum(-1) / max(float((ab * ab).sum()), 1e-12), 0.0, 1.0)
        d = float(v["radius"]) - np.linalg.norm(p - (a + t[..., None] * ab), axis=-1)
    elif k == "box":
        if v.get("relative"):
            p = f.relative(p)
            width = width / max(float((f.bbox_max - f.bbox_min).max()), 1e-9)
        lo, hi = _vec(v["min"]), _vec(v["max"])
        d = np.minimum(p - lo, hi - p).min(-1)
    elif k == "plane":
        n = _vec(v["normal"])
        n = n / max(float(np.linalg.norm(n)), 1e-9)
        d = ((p - _vec(v["point"])) * n).sum(-1)
    elif k == "profile":
        along, across = AXES[v.get("along", "z")], AXES[v.get("across", "x")]
        pts = np.asarray(v["points"], np.float64)
        order = np.argsort(pts[:, 0])
        t = p[..., along]
        hw = np.interp(t, pts[order, 0], pts[order, 1], left=-1.0, right=-1.0)
        d = np.minimum(hw - np.abs(p[..., across]),
                       np.minimum(t - pts[:, 0].min(), pts[:, 0].max() - t))
    else:  # pragma: no cover - guarded by _validate
        raise RegionSpecError(f"unknown condition {k!r}")
    return _soft(np.asarray(d, np.float32), width)


def paint_regions(spec: RegionSpec | Mapping[str, Any], fields: Fields) -> RegionResult:
    """Evaluate every region, resolve overlaps in order, fill the UV margin.

    Inside UV islands, weights are exactly what the conditions give (after ``over`` resolution);
    outside, each texel takes the average of its filled neighbours for ``margin_iterations``
    rounds so the masks do not bleed black at island seams after mip-mapping.
    """
    if not isinstance(spec, RegionSpec):
        spec = RegionSpec.from_dict(spec)
    masks: dict[str, np.ndarray] = {}
    for r in spec.regions:
        w = evaluate(r.where, fields, r.soft if r.soft is not None else spec.soft, spec.soft_dot)
        if r.mode == "over":
            for n in masks:
                masks[n] = masks[n] * (1.0 - w)
        masks[r.name] = w
    cov = fields.coverage
    names = list(masks)
    if names:
        stack = np.stack([masks[n] for n in names], -1)
        total = stack.sum(-1, keepdims=True)
        stack = np.where(total > 1.0, stack / np.maximum(total, 1e-9), stack)   # "add" overlaps
        stack[~cov] = 0.0
        stack = fill_margin(stack, cov, spec.margin_iterations)
        masks = {n: stack[..., i].astype(np.float32) for i, n in enumerate(names)}
        base = np.clip(1.0 - stack.sum(-1), 0.0, 1.0).astype(np.float32)
    else:
        base = np.ones(fields.shape, np.float32)
    share: dict[str, float] = {}
    if cov.any():
        for n in names:
            share[n] = float(masks[n][cov].mean())
        share["base"] = float(base[cov].mean())
    return RegionResult(masks, base, share)
