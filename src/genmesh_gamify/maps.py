"""Pure numpy helpers for baked maps and UV layouts (no Blender needed)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = ["UVStats", "fill_margin", "normalize_curvature", "uv_stats"]


def _shift(a: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """Shift without wrap-around; vacated cells are 0."""
    out = np.zeros_like(a)
    h, w = a.shape[:2]
    ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
    xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
    out[yd, xd] = a[ys, xs]
    return out


def fill_margin(values: np.ndarray, coverage: np.ndarray, iterations: int = 10) -> np.ndarray:
    """Grow island values into the texels outside the islands.

    ``values`` is (H, W) or (H, W, C); texels where ``coverage`` is False are replaced, round by
    round, by the mean of their already-filled 4-neighbours. Covered texels are never changed.
    """
    v = np.asarray(values, np.float32)
    squeeze = v.ndim == 2
    if squeeze:
        v = v[..., None]
    v = v.copy()
    filled = np.asarray(coverage, bool).copy()
    v[~filled] = 0.0
    for _ in range(iterations):
        if filled.all():
            break
        acc = np.zeros_like(v)
        cnt = np.zeros(filled.shape, np.float32)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ok = _shift(filled, dy, dx)
            acc += _shift(v, dy, dx) * ok[..., None]
            cnt += ok
        new = ~filled & (cnt > 0)
        v[new] = acc[new] / cnt[new][:, None]
        filled |= new
    return v[..., 0] if squeeze else v


def normalize_curvature(raw: np.ndarray, coverage: np.ndarray, percentile: float = 97.0) -> np.ndarray:
    """Map raw curvature (Cycles pointiness) to 0..1 with the median at 0.5.

    The ``percentile`` of the absolute deviation from the median, over covered texels, maps to
    0 / 1, so the result does not depend on the mesh's absolute scale or tessellation.
    """
    raw = np.asarray(raw, np.float32)
    cov = np.asarray(coverage, bool)
    if not cov.any():
        return np.full(raw.shape, 0.5, np.float32)
    med = float(np.median(raw[cov]))
    spread = float(np.percentile(np.abs(raw[cov] - med), percentile)) + 1e-6
    return np.clip(0.5 + 0.5 * (raw - med) / spread, 0.0, 1.0).astype(np.float32)


@dataclass(frozen=True)
class UVStats:
    triangles: int
    out_of_range: int           # UV coordinates outside [0, 1] (by more than 1e-4)
    flipped: int                # triangles with negative UV winding
    degenerate: int             # triangles with ~zero UV area
    utilisation: float          # share of the UV square covered by at least one triangle
    overlap: float              # share of covered texels covered by two or more triangles


def uv_stats(uv_tris: np.ndarray, resolution: int = 1024) -> UVStats:
    """Rasterise UV triangles (N, 3, 2) and measure range, winding, use and overlap.

    A texel centre counts as inside a triangle only when it is strictly inside (all barycentric
    weights > 1e-7), so triangles sharing an edge never count as overlapping. Mirrored islands
    (negative winding) are rasterised like the others and reported in ``flipped``.
    """
    t = np.asarray(uv_tris, np.float64).reshape(-1, 3, 2)
    n = len(t)
    oor = int(((t < -1e-4) | (t > 1 + 1e-4)).any(-1).sum())
    e1 = t[:, 1] - t[:, 0]
    e2 = t[:, 2] - t[:, 0]
    area2 = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    flipped = int((area2 < 0).sum())
    degen = np.abs(area2) < 1e-14
    count = np.zeros((resolution, resolution), np.uint16)
    px = t * resolution - 0.5          # texel centres at integer coordinates
    for i in np.nonzero(~degen)[0]:
        a, b, c = px[i]
        x0 = max(int(np.floor(min(a[0], b[0], c[0]))), 0)
        x1 = min(int(np.ceil(max(a[0], b[0], c[0]))), resolution - 1)
        y0 = max(int(np.floor(min(a[1], b[1], c[1]))), 0)
        y1 = min(int(np.ceil(max(a[1], b[1], c[1]))), resolution - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        d = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        w0 = ((b[0] - xs) * (c[1] - ys) - (b[1] - ys) * (c[0] - xs)) / d
        w1 = ((c[0] - xs) * (a[1] - ys) - (c[1] - ys) * (a[0] - xs)) / d
        w2 = 1.0 - w0 - w1
        inside = (w0 > 1e-7) & (w1 > 1e-7) & (w2 > 1e-7)
        count[y0:y1 + 1, x0:x1 + 1] += inside.astype(np.uint16)
    used = count > 0
    total = int(used.sum())
    return UVStats(
        triangles=n,
        out_of_range=oor,
        flipped=flipped,
        degenerate=int(degen.sum()),
        utilisation=total / float(resolution * resolution),
        overlap=float((count > 1).sum()) / total if total else 0.0,
    )
