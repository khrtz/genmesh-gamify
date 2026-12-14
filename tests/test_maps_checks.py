import numpy as np
import pytest

from genmesh_gamify import (
    Report,
    fill_margin,
    loop_closure,
    max_frame_drift,
    mesh_stats,
    normalize_curvature,
    stance_velocities,
    uv_stats,
)
from genmesh_gamify.png import read_png, write_png


def cube():
    v = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    t = []
    for a, b, c, d in quads:
        t += [(a, b, c), (a, c, d)]
    return v, np.array(t)


def test_mesh_stats_closed_cube():
    v, t = cube()
    s = mesh_stats(v, t)
    assert (s.triangles, s.components, s.boundary_edges, s.non_manifold_edges) == (12, 1, 0, 0)
    assert s.signed_volume == pytest.approx(1.0)
    flipped = mesh_stats(v, t[:, ::-1])
    assert flipped.signed_volume == pytest.approx(-1.0)


def test_mesh_stats_holes_fins_and_parts():
    v, t = cube()
    open_box = mesh_stats(v, t[:-2])
    assert open_box.boundary_edges == 4
    fin = np.vstack([t, [[0, 1, 2]]])          # a third triangle on the edge 0-1 (and 0-2)
    assert mesh_stats(v, fin).non_manifold_edges >= 1
    two = mesh_stats(np.vstack([v, v + 5]), np.vstack([t, t + 8]))
    assert two.components == 2
    degen = mesh_stats(np.vstack([v, [[0, 0, 0]]]), np.vstack([t, [[0, 8, 1]]]))
    assert degen.degenerate_triangles == 1


def test_uv_stats_overlap_and_range():
    a = np.array([[[0.1, 0.1], [0.4, 0.1], [0.1, 0.4]],
                  [[0.4, 0.1], [0.4, 0.4], [0.1, 0.4]]])       # a square from two triangles
    s = uv_stats(a, 256)
    assert s.overlap == 0 and s.out_of_range == 0 and s.flipped == 0
    assert s.utilisation == pytest.approx(0.09, rel=0.05)
    dup = uv_stats(np.concatenate([a, a]), 256)
    assert dup.overlap > 0.95
    mirrored = a.copy()
    mirrored[..., 0] = 1.0 - mirrored[..., 0]
    m = uv_stats(mirrored, 256)
    assert m.flipped == 2 and m.overlap == 0
    out = a + 0.8
    assert uv_stats(out, 64).out_of_range == 5     # corners, not triangles


def test_fill_margin_keeps_covered_texels():
    v = np.zeros((5, 5), np.float32)
    cov = np.zeros((5, 5), bool)
    v[2, 2], cov[2, 2] = 7.0, True
    f = fill_margin(v, cov, 2)                  # grows by one texel (Manhattan) per round
    assert f[2, 2] == 7 and f[2, 4] == 7 and f[1, 1] == 7 and f[0, 0] == 0
    assert fill_margin(v, cov, 4)[0, 0] == 7
    w = np.zeros((3, 3), np.float32)
    c = np.zeros((3, 3), bool)
    w[0, 0], c[0, 0] = 1.0, True
    w[0, 2], c[0, 2] = 3.0, True
    assert fill_margin(w, c, 1)[0, 1] == 2.0      # mean of the filled neighbours


def test_normalize_curvature_median_and_clip():
    raw = np.linspace(0.3, 0.7, 101, dtype=np.float32).reshape(1, -1)
    cov = np.ones_like(raw, bool)
    n = normalize_curvature(raw, cov, 97)
    assert n[0, 50] == pytest.approx(0.5, abs=1e-3)
    assert n.min() >= 0 and n.max() <= 1
    assert normalize_curvature(raw, np.zeros_like(cov)).mean() == 0.5


def test_loop_closure_and_drift():
    a = np.zeros((3, 3))
    b = a.copy()
    b[1, 2] = 0.002
    assert loop_closure(a, b) == pytest.approx(0.002)
    track = np.stack([a, b, b])
    assert max_frame_drift(track) == pytest.approx(0.002)


def test_stance_velocities_constant_speed():
    fps = 30
    t = np.arange(31) / fps
    u = (t / 1.0) % 1.0
    stance = u < 0.5
    y = np.where(stance, -0.15 + 0.3 * u / 0.5, 0.15 - 0.3 * (u - 0.5) / 0.5)
    z = np.where(stance, 0.0, 0.05)
    v = stance_velocities(t, z, y, contact_height=0.006)
    assert len(v) == 14
    np.testing.assert_allclose(v, 0.6, rtol=1e-6)


def test_png_round_trip(tmp_path):
    rng = np.random.default_rng(0)
    for c in (1, 3, 4):
        img = rng.random((17, 23, c)).astype(np.float32)
        for bits in (8, 16):
            p = tmp_path / f"x{c}{bits}.png"
            write_png(p, img, bits)
            back = read_png(p)
            tol = 1 / 255 if bits == 8 else 1 / 65535
            np.testing.assert_allclose(back, img, atol=tol)


def test_report_round_trip(tmp_path):
    r = Report("asset.glb")
    r.gate("triangle_budget", True, 900, 1000)
    r.gate("floor_penetration_mm", False, {"walk": 12.0}, "<= 5.0", "anim")
    r.info["mesh"] = {"triangles": np.int64(900)}
    assert not r.passed and r.failed == ["floor_penetration_mm"]
    p = tmp_path / "r.json"
    r.write_json(p)
    back = Report.read_json(p)
    assert back.failed == r.failed and back.info["mesh"]["triangles"] == 900
    md = r.to_markdown()
    assert "| anim | floor_penetration_mm | FAIL |" in md and "1 / 2 gates" in md


def test_weld_joins_split_vertices():
    from genmesh_gamify import weld

    v, t = cube()
    # split: every triangle gets its own three vertices, as an exporter does for flat shading
    vs = v[t].reshape(-1, 3)
    ts = np.arange(len(vs)).reshape(-1, 3)
    assert mesh_stats(vs, ts).components == 12
    s = mesh_stats(vs, ts, weld_tol=1e-6)
    assert (s.vertices, s.components, s.boundary_edges) == (8, 1, 0)
    wv, wt = weld(vs, ts, 1e-6)
    assert len(wv) == 8 and wt.max() == 7


def test_triangle_quality():
    from genmesh_gamify import triangle_quality

    eq = np.array([[0, 0, 0], [1, 0, 0], [0.5, np.sqrt(3) / 2, 0]])
    q = triangle_quality(eq, [[0, 1, 2]])
    assert q["edge_length_cv"] == pytest.approx(0, abs=1e-9) and q["sliver_share"] == 0
    assert q["min_angle_p5_deg"] == pytest.approx(60)
    thin = np.array([[0, 0, 0], [1, 0, 0], [0.5, 0.05, 0]])
    assert triangle_quality(thin, [[0, 1, 2]])["sliver_share"] == 1
