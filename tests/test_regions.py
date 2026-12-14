import json

import numpy as np
import pytest

from genmesh_gamify import Fields, RegionSpec, RegionSpecError, evaluate, load_region_spec, paint_regions
from genmesh_gamify.regions import smoothstep


def grid_fields(n: int = 64) -> Fields:
    """A unit-height column of texels: x in [-0.5, 0.5] across, z in [0, 1] down the image."""
    xs = np.linspace(-0.5, 0.5, n, dtype=np.float32)
    zs = np.linspace(1.0, 0.0, n, dtype=np.float32)          # row 0 at the top
    X, Z = np.meshgrid(xs, zs)
    pos = np.stack([X, np.zeros_like(X), Z], -1)
    nrm = np.zeros_like(pos)
    nrm[..., 1] = -1.0                                        # all facing the front (-Y)
    nrm[:, n // 2:, 1] = 1.0                                  # right half of the image faces back
    cov = np.ones((n, n), bool)
    return Fields(pos, nrm, cov)


def test_smoothstep_ends_and_hard_step():
    x = np.array([-1.0, 0.0, 0.5, 1.0, 2.0])
    s = smoothstep(x, 0.0, 1.0)
    assert s[0] == 0 and s[1] == 0 and s[3] == 1 and s[4] == 1
    assert s[2] == pytest.approx(0.5)
    assert smoothstep(x, 0.5, 0.5).tolist() == [0, 0, 1, 1, 1]


def test_height_band_is_soft_and_centred():
    f = grid_fields()
    w = evaluate({"height": {"min": 0.4, "max": 0.6, "soft": 0.0}}, f)
    z = f.position[..., 2]
    assert np.all(w[(z > 0.41) & (z < 0.59)] == 1)
    assert np.all(w[(z < 0.39) | (z > 0.61)] == 0)
    soft = evaluate({"height": {"min": 0.4, "max": 0.6, "soft": 0.1}}, f)
    edge = soft[np.abs(z - 0.4) < 0.01]
    assert np.all((edge > 0.2) & (edge < 0.8))


def test_relative_height_uses_covered_bbox():
    f = grid_fields()
    f.position[..., 2] = f.position[..., 2] * 2.0 + 1.0       # z in [1, 3]
    f = Fields(f.position, f.normal, f.coverage)
    w = evaluate({"height": {"max": 0.25, "relative": True, "soft": 0}}, f)
    z = f.position[..., 2]
    assert np.all(w[z < 1.45] == 1) and np.all(w[z > 1.55] == 0)


def test_facing_and_not():
    f = grid_fields()
    front = evaluate({"facing": {"direction": "front", "min": 0.5}}, f)
    back = evaluate({"not": {"facing": {"direction": "front", "min": 0.5}}}, f)
    assert front[:, :32].min() == 1 and front[:, 32:].max() == 0
    np.testing.assert_allclose(front + back, 1.0)


def test_capsule_mirror_paints_both_sides():
    f = grid_fields()
    cond = {"capsule": {"a": [0.3, 0, 0.2], "b": [0.3, 0, 0.8], "radius": 0.05, "mirror": "x", "soft": 0}}
    w = evaluate(cond, f)
    x, z = f.position[..., 0], f.position[..., 2]
    inside = (np.abs(np.abs(x) - 0.3) < 0.04) & (z > 0.25) & (z < 0.75)
    assert w[inside].min() == 1
    assert w[np.abs(x) < 0.2].max() == 0
    assert w[x < 0].sum() == pytest.approx(w[x > 0].sum(), rel=0.1)


def test_profile_panel():
    f = grid_fields()
    cond = {"profile": {"along": "z", "across": "x", "points": [[0.2, 0.1], [0.8, 0.3]], "soft": 0}}
    w = evaluate(cond, f)
    x, z = f.position[..., 0], f.position[..., 2]
    assert w[(z > 0.21) & (z < 0.79) & (np.abs(x) < 0.09)].min() == 1
    assert w[(z < 0.19) | (z > 0.81)].max() == 0
    # the panel widens upwards
    assert w[np.abs(z - 0.7) < 0.02].sum() > w[np.abs(z - 0.3) < 0.02].sum()


def test_sphere_box_plane_any_all():
    f = grid_fields()
    s = evaluate({"sphere": {"center": [0, 0, 0.5], "radius": 0.2, "soft": 0}}, f)
    b = evaluate({"box": {"min": [-0.1, -1, 0.4], "max": [0.1, 1, 0.6], "soft": 0}}, f)
    p = evaluate({"plane": {"point": [0, 0, 0.5], "normal": [0, 0, 1], "soft": 0}}, f)
    both = evaluate({"all": [{"sphere": {"center": [0, 0, 0.5], "radius": 0.2, "soft": 0}},
                             {"plane": {"point": [0, 0, 0.5], "normal": [0, 0, 1], "soft": 0}}]}, f)
    either = evaluate({"any": [{"sphere": {"center": [0, 0, 0.5], "radius": 0.2, "soft": 0}},
                               {"box": {"min": [-0.1, -1, 0.4], "max": [0.1, 1, 0.6], "soft": 0}}]}, f)
    np.testing.assert_allclose(both, np.minimum(s, p))
    np.testing.assert_allclose(either, np.maximum(s, b))
    # implicit all: several keys in one mapping
    implicit = evaluate({"sphere": {"center": [0, 0, 0.5], "radius": 0.2, "soft": 0},
                         "plane": {"point": [0, 0, 0.5], "normal": [0, 0, 1], "soft": 0}}, f)
    np.testing.assert_allclose(implicit, both)


def test_curvature_and_ao_need_maps():
    f = grid_fields()
    with pytest.raises(RegionSpecError):
        evaluate({"curvature": {"max": 0.4}}, f)
    f.curvature = np.full(f.shape, 0.3, np.float32)
    assert evaluate({"curvature": {"max": 0.4}}, f).min() == 1


def test_over_mode_cuts_earlier_regions_and_shares_sum_to_one():
    f = grid_fields()
    spec = {
        "soft": 0.0,
        "regions": [
            {"name": "torso", "where": {"height": {"min": 0.2, "max": 0.9}}},
            {"name": "belt", "where": {"height": {"min": 0.45, "max": 0.55}}},
        ],
    }
    r = paint_regions(spec, f)
    z = f.position[..., 2]
    band = (z > 0.46) & (z < 0.54)
    assert r.masks["belt"][band].min() == 1 and r.masks["torso"][band].max() == 0
    total = sum(r.share.values())
    assert total == pytest.approx(1.0, abs=1e-5)
    assert r.share["belt"] == pytest.approx(0.1, abs=0.03)


def test_add_mode_normalises_overlaps():
    f = grid_fields()
    spec = {"soft": 0.0, "regions": [
        {"name": "a", "where": {"height": {"max": 1.0}}},
        {"name": "b", "where": {"height": {"max": 1.0}}, "mode": "add"},
    ]}
    r = paint_regions(spec, f)
    np.testing.assert_allclose(r.masks["a"] + r.masks["b"], 1.0, atol=1e-6)


def test_margin_is_filled_from_islands():
    f = grid_fields()
    cov = f.coverage.copy()
    cov[:, 40:] = False
    f = Fields(f.position, f.normal, cov)
    r = paint_regions({"soft": 0, "regions": [{"name": "all", "where": {"height": {"max": 2}}}],
                       "margin_iterations": 4}, f)
    assert r.masks["all"][:, 40:44].min() == 1      # filled 4 texels into the margin
    assert r.masks["all"][:, 50:].max() == 0


def test_packed_channels():
    f = grid_fields(8)
    spec = {"regions": [{"name": f"r{i}", "where": {"height": {"max": 2}}, "mode": "add"} for i in range(5)]}
    r = paint_regions(spec, f)
    packed = r.packed()
    assert len(packed) == 2 and packed[0].shape == (8, 8, 4)
    assert r.channel_map()["r4"] == "1.R"


@pytest.mark.parametrize("bad", [
    {},
    {"regions": [{"name": "x"}]},
    {"regions": [{"name": "x", "where": {"teleport": {}}}]},
    {"regions": [{"name": "x", "where": {"sphere": {"radius": 1}}}]},
    {"regions": [{"name": "x", "where": {"facing": {"direction": "sideways", "min": 0}}}]},
    {"regions": [{"name": "base", "where": {"height": {"min": 0}}}]},
    {"regions": [{"name": "x", "where": {"height": {"min": 0}}, "mode": "multiply"}]},
    {"regions": [{"name": "x", "where": {"profile": {"points": [[0, 1]]}}}]},
    {"regions": [{"name": "x", "where": {"all": []}}]},
])
def test_spec_validation(bad):
    with pytest.raises(RegionSpecError):
        RegionSpec.from_dict(bad)


def test_load_json_and_yaml(tmp_path):
    spec = {"regions": [{"name": "top", "where": {"facing": {"direction": "up", "min": 0.5}}}]}
    pj = tmp_path / "s.json"
    pj.write_text(json.dumps(spec))
    assert load_region_spec(pj).regions[0].name == "top"
    yaml = pytest.importorskip("yaml")
    py = tmp_path / "s.yaml"
    py.write_text(yaml.safe_dump(spec))
    assert load_region_spec(py).regions[0].where == spec["regions"][0]["where"]


def test_example_specs_parse():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "examples" / "regions"
    files = sorted(root.glob("*.json")) + sorted(root.glob("*.yaml"))
    assert files, "examples/regions is empty"
    for p in files:
        if p.suffix == ".yaml":
            pytest.importorskip("yaml")
        load_region_spec(p)
