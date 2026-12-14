"""Measurements behind the verify gates, on plain arrays (no Blender needed).

The Blender side of ``gamify verify`` only extracts arrays (vertices, triangles, bone positions
per frame) and calls these functions, so every number in a report can be reproduced and tested
without Blender.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = [
    "MeshStats",
    "loop_closure",
    "max_frame_drift",
    "mesh_stats",
    "stance_velocities",
    "surface_deviation_summary",
    "triangle_quality",
    "weld",
]


@dataclass(frozen=True)
class MeshStats:
    vertices: int
    triangles: int
    components: int
    boundary_edges: int         # edges used by one triangle (holes)
    non_manifold_edges: int     # edges used by three or more triangles
    degenerate_triangles: int   # area below 1e-12 m^2
    signed_volume: float        # > 0 for a closed mesh with outward normals
    min_z: float


def weld(vertices: np.ndarray, triangles: np.ndarray, tol: float) -> tuple[np.ndarray, np.ndarray]:
    """Merge vertices that share a position (quantised to ``tol``) and remap the triangles.

    File formats split vertices along UV seams and flat-shaded edges; topology must be counted
    on positions, or every seam looks like a hole.
    """
    v = np.asarray(vertices, np.float64).reshape(-1, 3)
    f = np.asarray(triangles, np.int64).reshape(-1, 3)
    if tol <= 0 or len(v) == 0:
        return v, f
    _, first, inverse = np.unique(np.round(v / tol).astype(np.int64), axis=0, return_index=True,
                                  return_inverse=True)
    return v[first], inverse.reshape(-1)[f]


def mesh_stats(vertices: np.ndarray, triangles: np.ndarray, weld_tol: float = 0.0) -> MeshStats:
    """Topology and orientation numbers of a triangle mesh (welded first if ``weld_tol`` > 0)."""
    v, f = weld(vertices, triangles, weld_tol)
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    e.sort(1)
    _, counts = np.unique(e, axis=0, return_counts=True) if len(e) else (None, np.zeros(0, int))
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    cr = np.cross(b - a, c - a)
    area = 0.5 * np.linalg.norm(cr, axis=1)
    vol = float((a * np.cross(b, c)).sum() / 6.0)
    return MeshStats(
        vertices=len(v),
        triangles=len(f),
        components=_components(len(v), e),
        boundary_edges=int((counts == 1).sum()),
        non_manifold_edges=int((counts > 2).sum()),
        degenerate_triangles=int((area < 1e-12).sum()),
        signed_volume=vol,
        min_z=float(v[:, 2].min()) if len(v) else 0.0,
    )


def _components(n: int, edges: np.ndarray) -> int:
    """Connected components among vertices that belong to at least one edge (union-find)."""
    parent = np.arange(n)

    def find(x: int) -> int:
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:
            parent[x], x = root, parent[x]
        return root

    for a, b in np.unique(edges, axis=0) if len(edges) else []:
        ra, rb = find(int(a)), find(int(b))
        if ra != rb:
            parent[ra] = rb
    used = np.unique(edges) if len(edges) else np.zeros(0, int)
    return len({find(int(i)) for i in used})


def surface_deviation_summary(distances: np.ndarray, height: float) -> dict[str, float]:
    """Mean / 95th percentile / max of point-to-surface distances, in mm and in % of height."""
    d = np.abs(np.asarray(distances, np.float64))
    if d.size == 0:
        return {"mean_mm": 0.0, "p95_mm": 0.0, "max_mm": 0.0, "p95_pct_height": 0.0}
    p95 = float(np.percentile(d, 95))
    return {
        "mean_mm": round(float(d.mean()) * 1000, 3),
        "p95_mm": round(p95 * 1000, 3),
        "max_mm": round(float(d.max()) * 1000, 3),
        "p95_pct_height": round(100 * p95 / max(height, 1e-9), 4),
    }


def loop_closure(first: np.ndarray, last: np.ndarray) -> float:
    """Largest distance between matching points of the first and the last frame (metres)."""
    a = np.asarray(first, np.float64).reshape(-1, 3)
    b = np.asarray(last, np.float64).reshape(-1, 3)
    return float(np.linalg.norm(a - b, axis=1).max()) if len(a) else 0.0


def max_frame_drift(track: np.ndarray) -> float:
    """Largest frame-to-frame movement of any point; ``track`` is (frames, points, 3)."""
    t = np.asarray(track, np.float64)
    if t.shape[0] < 2:
        return 0.0
    return float(np.linalg.norm(np.diff(t, axis=0), axis=-1).max())


def stance_velocities(times: np.ndarray, heights: np.ndarray, along: np.ndarray,
                      contact_height: float, ground: float | None = None) -> np.ndarray:
    """Velocities of a foot along the backwards axis between consecutive contact frames.

    ``times`` (F,), ``heights`` (F,) lowest point of the foot, ``along`` (F,) the foot's
    coordinate on the axis pointing backwards (for a character facing -Y that is +Y). A frame is
    in contact when its height is within ``contact_height`` of ``ground`` (default: the lowest
    height in the clip). With the root held in place, a planted foot must move backwards at the
    speed the game moves the character.
    """
    t = np.asarray(times, np.float64)
    h = np.asarray(heights, np.float64)
    y = np.asarray(along, np.float64)
    g = float(h.min()) if ground is None else ground
    c = h < g + contact_height
    pair = c[:-1] & c[1:]
    dt = np.diff(t)
    return (np.diff(y) / np.where(dt == 0, np.inf, dt))[pair]


def triangle_quality(vertices: np.ndarray, triangles: np.ndarray, sliver_deg: float = 20.0) -> dict[str, float]:
    """Evenness of a triangulation: spread of edge lengths and share of thin triangles.

    ``edge_length_cv`` is the coefficient of variation (std / mean) of all edge lengths;
    ``sliver_share`` the share of triangles whose smallest angle is under ``sliver_deg`` degrees.
    Thin, uneven triangles shade and deform worse than an even layout.
    """
    v = np.asarray(vertices, np.float64).reshape(-1, 3)
    f = np.asarray(triangles, np.int64).reshape(-1, 3)
    if len(f) == 0:
        return {"edge_length_cv": 0.0, "sliver_share": 0.0, "min_angle_p5_deg": 0.0}
    p = v[f]
    e = np.stack([p[:, 1] - p[:, 0], p[:, 2] - p[:, 1], p[:, 0] - p[:, 2]], 1)
    length = np.linalg.norm(e, axis=-1)
    angles = []
    for i in range(3):
        a, b = -e[:, (i + 2) % 3], e[:, i]
        cos = (a * b).sum(-1) / np.maximum(np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1), 1e-30)
        angles.append(np.degrees(np.arccos(np.clip(cos, -1, 1))))
    min_angle = np.min(angles, axis=0)
    return {
        "edge_length_cv": round(float(length.std() / max(length.mean(), 1e-30)), 4),
        "sliver_share": round(float((min_angle < sliver_deg).mean()), 4),
        "min_angle_p5_deg": round(float(np.percentile(min_angle, 5)), 2),
    }
