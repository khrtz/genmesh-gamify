"""Dispatch of the Blender-side commands (parsed with the same parser as the outer CLI)."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Sequence

from ..cli import build_parser
from ..defaults import BakeConfig, LowpolyConfig
from .common import log


def main(argv: Sequence[str]) -> None:
    args = build_parser().parse_args(list(argv))
    # Blender resolves some relative paths against the open .blend file: make them absolute
    for key in ("input", "out_dir", "blend", "out", "asset", "config", "bake", "report", "markdown"):
        val = getattr(args, key, None)
        if isinstance(val, str) and val:
            setattr(args, key, os.path.abspath(val))
    if args.command == "lowpoly":
        from . import lowpoly

        cfg = replace(LowpolyConfig(), target_tris=args.tris, height=args.height, ground=not args.no_ground,
                      use_quadriflow=not args.no_quadriflow, voxel_per_height=args.voxel_per_height,
                      quadriflow_seed=args.seed,
                      quadriflow_max_deviation=args.shape_guard if args.shape_guard > 0 else float("inf"))
        lowpoly.run(args.input, args.out_dir, args.name or Path(args.input).stem, cfg)
    elif args.command == "bake":
        from . import bake

        cfg = replace(BakeConfig(), size=args.size, samples=args.samples, device=args.device)
        bake.run(args.blend, args.out, args.name, cfg)
    elif args.command == "verify":
        from . import verify

        config = json.loads(Path(args.config).read_text(encoding="utf-8")) if args.config else {}
        rep = verify.run(args.asset, config, args.bake, args.tris, args.name)
        out = args.report or str(Path(args.asset).with_suffix("")) + "_verify.json"
        rep.write_json(out)
        if args.markdown:
            Path(args.markdown).write_text(rep.to_markdown(), encoding="utf-8")
        log(f"report: {out}")
    elif args.command == "demo":
        from . import demo

        if args.shape == "rock":
            demo.rock(args.out, args.seed)
        elif args.shape == "creature":
            demo.creature(args.out, args.seed)
        else:
            demo.walker(args.out, faulty=args.shape == "walker-faulty")
        log(f"DEMO_DONE {args.out}")
    else:
        raise SystemExit(f"{args.command} does not run inside Blender")
