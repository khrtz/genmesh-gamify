"""End-to-end runs in Blender's background mode on the procedural demos.

GENMESH_BLENDER=/path/to/blender pytest -m blender   (about a minute on a desktop CPU)
or: pytest -m blender --blender=/path/to/blender   (with "=": a separate argument is read as a path)
"""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from genmesh_gamify.png import read_png

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.blender


def gamify(*args):
    subprocess.run([sys.executable, "-m", "genmesh_gamify", *map(str, args)], check=True, cwd=ROOT)


@pytest.fixture(scope="module")
def creature(tmp_path_factory):
    d = tmp_path_factory.mktemp("creature")
    gamify("demo", "creature", d / "creature.glb")
    gamify("run", d / "creature.glb", d / "out", "--tris", 3000, "--size", 256, "--samples", 4,
           "--spec", ROOT / "examples" / "regions" / "creature.json",
           "--config", ROOT / "examples" / "verify" / "static.json")
    return d / "out"


def test_lowpoly_budget_and_shape(creature):
    m = json.loads((creature / "creature_lowpoly.json").read_text())
    assert m["high_faces"] > 300_000
    assert 0.85 * 3000 <= m["low_tris"] <= 3000
    assert m["low_boundary_edges"] == 0 and m["low_non_manifold_edges"] == 0
    assert m["height"] == pytest.approx(1.31, abs=0.02)
    # the shape guard keeps the horns: no point of the high surface far from the low one
    assert m["deviation_high_to_low"]["max_mm"] < 0.02 * m["height"] * 1000


def test_bake_maps(creature):
    m = json.loads((creature / "creature_bake.json").read_text())
    assert m["size"] == 256
    pos = np.load(creature / m["files"]["position"])
    cov = np.load(creature / m["files"]["coverage"])
    nrm = np.load(creature / m["files"]["object_normal"])
    assert pos.shape == (256, 256, 3) and cov.dtype == bool
    assert 0.3 < cov.mean() < 0.9
    # baked positions lie inside the bounding box of the high mesh, normals are unit length
    lo, hi = np.array(m["bbox_min"]), np.array(m["bbox_max"])
    assert np.all(pos[cov] >= lo - 0.01) and np.all(pos[cov] <= hi + 0.01)
    assert np.abs(np.linalg.norm(nrm[cov], axis=-1) - 1).mean() < 0.05
    n = read_png(creature / m["files"]["normal"])
    assert n.shape == (256, 256, 3) and n[..., 2][cov].mean() > 0.8      # mostly +Z in tangent space


def test_regions_and_verify(creature):
    r = json.loads((creature / "creature_regions.json").read_text())
    share = r["share_of_covered_texels"]
    assert set(share) == {"horn", "belly", "belt", "stripe", "base"}
    assert all(share[k] > 0.005 for k in ("horn", "belly", "belt", "stripe"))
    assert read_png(creature / "creature_mask0.png").shape == (256, 256, 4)
    rep = json.loads((creature / "creature_low_verify.json").read_text())
    assert rep["passed"], rep["failed"]
    names = {g["name"] for g in rep["gates"]}
    assert {"triangle_budget", "uv_overlap", "maps_size", "closed_mesh_faces_outward"} <= names


def test_walker_gates(tmp_path):
    cfg = ROOT / "examples" / "verify" / "walker.json"
    for shape in ("walker", "walker-faulty"):
        gamify("demo", shape, tmp_path / f"{shape}.glb")
        gamify("verify", tmp_path / f"{shape}.glb", "--config", cfg, "--report", tmp_path / f"{shape}.json")
    good = json.loads((tmp_path / "walker.json").read_text())
    bad = json.loads((tmp_path / "walker-faulty.json").read_text())
    assert good["passed"], good["failed"]
    assert sorted(bad["failed"]) == ["floor_penetration_mm", "walk_speed_matches_game"]
    pen = next(g for g in bad["gates"] if g["name"] == "floor_penetration_mm")["value"]
    assert pen["walk"] == pytest.approx(12.0, abs=0.5)
    loco = next(g for g in good["gates"] if g["name"] == "walk_speed_matches_game")["value"]
    assert loco["stance_game_m_per_s"] == pytest.approx(0.6, rel=0.01)
