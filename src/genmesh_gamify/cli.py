"""Command line: ``python -m genmesh_gamify <command> ...`` (also installed as ``gamify``).

``regions`` runs in plain Python. ``lowpoly``, ``bake``, ``verify`` and ``demo`` run inside
Blender in background mode: this module finds Blender and starts it with
``blender -b --factory-startup --python <package>/blender/entry.py -- <command> ...``. The same
arguments work when you call that entry script from Blender yourself.

Blender is looked up in this order: ``--blender``, the ``GENMESH_BLENDER`` environment variable,
``blender`` on ``PATH``, then the default install folders of Windows and macOS.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
from collections import deque
from pathlib import Path
from typing import Sequence

from . import __version__
from .defaults import BakeConfig, LowpolyConfig

BLENDER_COMMANDS = {"lowpoly", "bake", "verify", "demo"}
ENTRY = Path(__file__).resolve().parent / "blender" / "entry.py"


def build_parser() -> argparse.ArgumentParser:
    lp, bk = LowpolyConfig(), BakeConfig()
    p = argparse.ArgumentParser(prog="gamify", description="Turn generated high-poly meshes into game assets.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--blender", help="path to the Blender executable (or set GENMESH_BLENDER)")
    p.add_argument("-v", "--verbose", action="store_true", help="show all of Blender's output")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("lowpoly", help="clean, remesh and reduce a high-poly mesh; unwrap UVs")
    s.add_argument("input", help=".glb/.gltf/.fbx/.obj/.ply/.stl")
    s.add_argument("out_dir")
    s.add_argument("--name", help="asset name (default: input file stem)")
    s.add_argument("--tris", type=int, default=lp.target_tris, help="triangle budget (%(default)s)")
    s.add_argument("--height", type=float, help="scale to this height in metres")
    s.add_argument("--no-ground", action="store_true", help="keep the position (no z=0 / base centring)")
    s.add_argument("--no-quadriflow", action="store_true", help="collapse decimation only")
    s.add_argument("--voxel-per-height", type=float, default=lp.voxel_per_height)
    s.add_argument("--seed", type=int, default=lp.quadriflow_seed)
    s.add_argument("--shape-guard", type=float, default=lp.quadriflow_max_deviation,
                   help="reject QuadriFlow above this deviation, as a share of the height; 0 = off (%(default)s)")

    s = sub.add_parser("bake", help="bake normal, AO, curvature, position and normal maps")
    s.add_argument("blend", help="<name>.blend written by lowpoly")
    s.add_argument("--out", help="output folder (default: next to the .blend)")
    s.add_argument("--name")
    s.add_argument("--size", type=int, default=bk.size)
    s.add_argument("--samples", type=int, default=bk.samples)
    s.add_argument("--device", choices=["auto", "cpu"], default=bk.device)

    s = sub.add_parser("regions", help="paint region masks from a bake and a spec (no Blender)")
    s.add_argument("bake", help="<name>_bake.json or its folder")
    s.add_argument("--spec", required=True, help="region spec, .json or .yaml")
    s.add_argument("--out", help="output folder (default: the bake folder)")
    s.add_argument("--npy", action="store_true", help="also save one float .npy per region")

    s = sub.add_parser("verify", help="check a game mesh, its maps and its clips; write a report")
    s.add_argument("asset", help=".glb, .blend from lowpoly, or another mesh file")
    s.add_argument("--config", help="verify config (.json)")
    s.add_argument("--bake", help="<name>_bake.json to check the maps")
    s.add_argument("--tris", type=int, help="triangle budget (overrides the config)")
    s.add_argument("--name", help="mesh object to check (default: <name>_low, else the largest)")
    s.add_argument("--report", help="report .json (default: <asset>_verify.json)")
    s.add_argument("--markdown", help="also write the report as Markdown")

    s = sub.add_parser("demo", help="make a procedural demo input")
    s.add_argument("shape", choices=["rock", "creature", "walker", "walker-faulty"])
    s.add_argument("out", help="output .glb")
    s.add_argument("--seed", type=int, default=0)

    s = sub.add_parser("run", help="lowpoly + bake + regions + verify in one go")
    s.add_argument("input")
    s.add_argument("out_dir")
    s.add_argument("--name")
    s.add_argument("--tris", type=int, default=lp.target_tris)
    s.add_argument("--height", type=float)
    s.add_argument("--size", type=int, default=bk.size)
    s.add_argument("--samples", type=int, default=bk.samples)
    s.add_argument("--device", choices=["auto", "cpu"], default=bk.device)
    s.add_argument("--spec", help="region spec (skip regions when absent)")
    s.add_argument("--config", help="verify config")

    sub.add_parser("which-blender", help="print the Blender that would be used")
    return p


def find_blender(explicit: str | None = None) -> str:
    cands = [explicit, os.environ.get("GENMESH_BLENDER"), shutil.which("blender")]
    if sys.platform == "win32":
        pf = os.environ.get("ProgramFiles", "C:/Program Files")
        cands += sorted(glob.glob(os.path.join(pf, "Blender Foundation", "Blender *", "blender.exe")), reverse=True)
    elif sys.platform == "darwin":
        cands.append("/Applications/Blender.app/Contents/MacOS/Blender")
    for c in cands:
        if c and Path(c).is_file():
            return c
    raise SystemExit("Blender not found: pass --blender PATH or set GENMESH_BLENDER")


def run_blender(argv: Sequence[str], blender: str | None = None, verbose: bool = False) -> int:
    """Run one Blender-side command; prints its ``[gamify]`` lines, the full log on failure."""
    exe = find_blender(blender)
    cmd = [exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(ENTRY), "--", *argv]
    tail: deque[str] = deque(maxlen=80)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace")
    assert proc.stdout is not None
    for line in proc.stdout:
        tail.append(line)
        if verbose or line.startswith("[gamify]"):
            print(line, end="", flush=True)
    code = proc.wait()
    if code != 0 and not verbose:
        print("".join(tail), end="", file=sys.stderr)
        print(f"blender exited with {code}", file=sys.stderr)
    return code


def _regions(bake: str, spec_path: str, out: str | None, npy: bool) -> int:
    from .bakeio import run_regions
    from .regions import load_region_spec

    info = run_regions(bake, load_region_spec(spec_path), out, npy)
    print("[gamify] REGIONS_DONE", json.dumps(info["share_of_covered_texels"]))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    if args.command == "which-blender":
        print(find_blender(args.blender))
        return 0
    if args.command == "regions":
        return _regions(args.bake, args.spec, args.out, args.npy)
    fwd = _strip_global(argv)
    if args.command in BLENDER_COMMANDS:
        return run_blender(fwd, args.blender, args.verbose)
    # run: chain the steps
    name = args.name or Path(args.input).stem
    out = Path(args.out_dir)
    steps: list[list[str]] = [
        ["lowpoly", args.input, str(out), "--name", name, "--tris", str(args.tris)]
        + (["--height", str(args.height)] if args.height else []),
        ["bake", str(out / f"{name}.blend"), "--size", str(args.size), "--samples", str(args.samples),
         "--device", args.device],
    ]
    for st in steps:
        if (code := run_blender(st, args.blender, args.verbose)) != 0:
            return code
    if args.spec:
        _regions(str(out / f"{name}_bake.json"), args.spec, None, False)
    ver = ["verify", str(out / f"{name}_low.glb"), "--bake", str(out / f"{name}_bake.json"),
           "--tris", str(args.tris), "--markdown", str(out / f"{name}_verify.md")]
    if args.config:
        ver += ["--config", args.config]
    return run_blender(ver, args.blender, args.verbose)


def _strip_global(argv: list[str]) -> list[str]:
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
            continue
        if a == "--blender":
            skip = True
            continue
        if a.startswith("--blender=") or a in ("-v", "--verbose"):
            continue
        out.append(a)
    return out


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
