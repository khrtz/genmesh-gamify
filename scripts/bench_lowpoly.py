"""Measure gamify lowpoly on the procedural demos: triangle budget vs surface deviation and time,
QuadriFlow (shape guard off) vs collapse decimation. Writes docs/bench/lowpoly.json.

python scripts/bench_lowpoly.py [--blender PATH] [--work work/bench]
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUDGETS = [2000, 4000, 8000, 16000]
SHAPES = ["creature", "rock"]


def gamify(*args: str, blender: str | None) -> None:
    cmd = [sys.executable, "-m", "genmesh_gamify"] + (["--blender", blender] if blender else []) + list(args)
    subprocess.run(cmd, check=True, cwd=ROOT)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--blender")
    ap.add_argument("--work", default=str(ROOT / "work" / "bench"))
    a = ap.parse_args()
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    rows = []
    for shape in SHAPES:
        src = work / f"{shape}.glb"
        if not src.exists():
            gamify("demo", shape, str(src), blender=a.blender)
        for method in ("quadriflow", "decimate"):
            for tris in BUDGETS:
                out = work / f"{shape}_{method}_{tris}"
                args = ["lowpoly", str(src), str(out), "--name", shape, "--tris", str(tris)]
                args += ["--shape-guard", "0"] if method == "quadriflow" else ["--no-quadriflow"]
                gamify(*args, blender=a.blender)
                m = json.loads((out / f"{shape}_lowpoly.json").read_text())
                rows.append({"shape": shape, "requested": method, "method": m["method"], "target_tris": tris,
                             "low_tris": m["low_tris"], "high_faces": m["high_faces"], "height_m": m["height"],
                             "high_to_low": m["deviation_high_to_low"], "low_to_high": m["deviation_low_to_high"],
                             "triangle_quality": m["low_triangle_quality"],
                             "seconds_remesh": m["seconds"]["remesh"], "seconds_total": m["seconds"]["total"]})
    meta = {"blender": m["blender"], "machine": platform.processor() or platform.machine(),
            "conditions": "procedural demo inputs (gamify demo rock / creature, seed 0); deviation sampled on "
                          "up to 60,000 vertices; times are wall-clock inside Blender, CPU only"}
    dst = ROOT / "docs" / "bench" / "lowpoly.json"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps({"meta": meta, "rows": rows}, indent=1), encoding="utf-8")
    print("wrote", dst)


if __name__ == "__main__":
    main()
