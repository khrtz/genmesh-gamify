"""Rebuild every image in docs/images from the procedural demos.

python scripts/make_figures.py [--blender PATH] [--work work/figures] [--samples 24]

Steps: make the demo creature and walkers (if missing), run the pipeline on the creature,
verify the walkers, render the creature in Blender (scripts/render_figures.py, background mode,
CPU), then lay out the figures with matplotlib. The bench chart reads docs/bench/lowpoly.json
(scripts/bench_lowpoly.py). Nothing here uses generated assets from a service.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.image as mpimg  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import FancyArrowPatch, Rectangle  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from genmesh_gamify.cli import find_blender  # noqa: E402
from genmesh_gamify.png import read_png  # noqa: E402

IMG = ROOT / "docs" / "images"
ACCENT = "#1f5fd6"
INK = "#222222"
GREY = "#8a8a8a"
LIGHT = "#e6e6e6"
plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 14,
    "axes.edgecolor": GREY,
    "axes.labelcolor": INK,
    "xtick.color": INK,
    "ytick.color": INK,
    "figure.facecolor": "white",
    "savefig.facecolor": "white",
})


def gamify(*args: str, blender: str | None) -> None:
    cmd = [sys.executable, "-m", "genmesh_gamify"] + (["--blender", blender] if blender else []) + list(args)
    subprocess.run(cmd, check=True, cwd=ROOT)


def prepare(work: Path, blender: str | None, samples: int) -> None:
    work.mkdir(parents=True, exist_ok=True)
    src = work / "creature.glb"
    if not src.exists():
        gamify("demo", "creature", str(src), blender=blender)
    if not (work / "creature" / "creature_regions.json").exists():
        gamify("run", str(src), str(work / "creature"), "--tris", "8000",
               "--spec", str(ROOT / "examples" / "regions" / "creature.json"),
               "--config", str(ROOT / "examples" / "verify" / "static.json"), blender=blender)
    for shape in ("walker", "walker-faulty"):
        glb = work / f"{shape}.glb"
        if not glb.exists():
            gamify("demo", shape, str(glb), blender=blender)
        rep = work / f"{shape}_verify.json"
        if not rep.exists():
            gamify("verify", str(glb), "--config", str(ROOT / "examples" / "verify" / "walker.json"),
                   "--report", str(rep), blender=blender)
    renders = work / "renders"
    if not (renders / "projection_disagreement.json").exists():
        exe = find_blender(blender)
        subprocess.run([exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                        str(ROOT / "scripts" / "render_figures.py"), "--", str(work / "creature"), "creature",
                        str(renders), str(samples)], check=True, stdout=subprocess.DEVNULL)


def crop(img: np.ndarray, pad: int = 12) -> np.ndarray:
    """Crop a transparent render to its content and put it on white."""
    a = img[..., 3] if img.shape[-1] == 4 else np.ones(img.shape[:2])
    ys, xs = np.nonzero(a > 0.02)
    y0, y1 = max(ys.min() - pad, 0), min(ys.max() + pad, img.shape[0])
    x0, x1 = max(xs.min() - pad, 0), min(xs.max() + pad, img.shape[1])
    c = img[y0:y1, x0:x1]
    if c.shape[-1] == 4:
        c = c[..., :3] * c[..., 3:] + (1 - c[..., 3:])
    return c


def on_white(img: np.ndarray) -> np.ndarray:
    if img.shape[-1] == 4:
        return img[..., :3] * img[..., 3:] + (1 - img[..., 3:])
    return img


def fig_hero(work: Path) -> None:
    lp = json.loads((work / "creature" / "creature_lowpoly.json").read_text())
    bk = json.loads((work / "creature" / "creature_bake.json").read_text())
    r = work / "renders"
    panels = [
        (crop(mpimg.imread(r / "hero_high.png")), "High-poly input", f"{lp['high_faces']:,} triangles, no UVs"),
        (crop(mpimg.imread(r / "hero_low_wire.png")), "gamify lowpoly", f"{lp['low_tris']:,} triangles + UVs"),
        (crop(mpimg.imread(r / "hero_low_baked.png")), "gamify bake",
         f"same mesh + {bk['size']} px maps"),
    ]
    fig = plt.figure(figsize=(12, 6.6), dpi=100)
    xs = [0.02, 0.355, 0.69]
    for (img, title, sub), x in zip(panels, xs):
        ax = fig.add_axes([x, 0.04, 0.29, 0.78])
        ax.imshow(img)
        ax.set_axis_off()
        fig.text(x + 0.145, 0.93, title, ha="center", fontsize=18, weight="bold",
                 color=ACCENT if title.startswith("gamify") else INK)
        fig.text(x + 0.145, 0.875, sub, ha="center", fontsize=14, color=INK)
    for x in (0.322, 0.657):
        fig.patches.append(FancyArrowPatch((x - 0.012, 0.45), (x + 0.022, 0.45), transform=fig.transFigure,
                                           arrowstyle="-|>", mutation_scale=26, color=GREY, lw=2.5))
    fig.savefig(IMG / "hero.png")
    plt.close(fig)


def fig_maps(work: Path) -> None:
    d = work / "creature"
    pos = np.load(d / "creature_position.npy")
    cov = np.load(d / "creature_coverage.npy")
    lo, hi = pos[cov].min(0), pos[cov].max(0)
    posn = np.clip((pos - lo) / (hi - lo), 0, 1) * cov[..., None]
    onr = np.load(d / "creature_object_normal.npy")
    onrn = (onr * 0.5 + 0.5) * cov[..., None]
    mask = read_png(d / "creature_mask0.png")
    cols = np.array([[0.10, 0.10, 0.10], [0.52, 0.52, 0.52], [0.12, 0.37, 0.84], [0.28, 0.28, 0.28]])
    m = mask[..., :4]
    regions = (1 - m.sum(-1, keepdims=True)).clip(0, 1) * 0.85 + (m[..., :, None] * cols).sum(2)
    tiles = [
        (read_png(d / "creature_normal.png"), "tangent normal", "PNG, OpenGL"),
        (read_png(d / "creature_ao.png")[..., 0], "ambient occlusion", "PNG + .npy"),
        (read_png(d / "creature_curvature.png")[..., 0], "curvature (0.5 = flat)", "PNG + .npy"),
        (posn, "position per texel", ".npy, metres"),
        (onrn, "object-space normal", ".npy"),
        (regions, "regions (from position)", "RGBA mask PNG"),
    ]
    fig, axes = plt.subplots(1, 6, figsize=(12, 2.9), dpi=100)
    for ax, (img, title, sub) in zip(axes, tiles):
        ax.imshow(img, cmap="gray" if img.ndim == 2 else None, vmin=0, vmax=1, interpolation="lanczos")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_title(title, fontsize=12, color=ACCENT if "regions" in title else INK, pad=6)
        ax.set_xlabel(sub, fontsize=11, color=GREY)
    fig.subplots_adjust(left=0.005, right=0.995, top=0.86, bottom=0.11, wspace=0.06)
    fig.savefig(IMG / "maps.png")
    plt.close(fig)


def fig_regions(work: Path) -> None:
    r = work / "renders"
    dis = json.loads((r / "projection_disagreement.json").read_text())["percent_of_area_with_a_different_label"]
    rows = [("proj", "Front image projected per face", "(earlier method)"),
            ("texel", "gamify regions: per texel", "from baked positions and normals")]
    cols = [("front", "front"), ("back", "back"), ("close", "side, close-up of the belt")]
    fig = plt.figure(figsize=(12, 8.8), dpi=100)
    W, Hh = 0.27, 0.42
    for i, (key, title, sub) in enumerate(rows):
        y = 0.52 - i * 0.475
        fig.text(0.015, y + Hh / 2 + 0.02, title, rotation=90, va="center", ha="left", fontsize=15, weight="bold",
                 color=ACCENT if key == "texel" else INK)
        fig.text(0.04, y + Hh / 2 + 0.02, sub, rotation=90, va="center", ha="left", fontsize=12, color=GREY)
        for j, (v, ctitle) in enumerate(cols):
            ax = fig.add_axes([0.075 + j * (W + 0.03), y, W, Hh])
            img = on_white(mpimg.imread(r / f"regions_{key}_{v}.png"))
            ax.imshow(img)
            ax.set_xticks([])
            ax.set_yticks([])
            for s in ax.spines.values():
                s.set_color(LIGHT)
            if i == 0:
                ax.set_title(ctitle, fontsize=14, color=INK)
    fig.text(0.5, 0.008,
             f"Same front information in both rows. Per-face projection labels {dis['all']:.1f} % of the surface "
             f"differently ({dis['back']:.1f} % of back-facing area).",
             ha="center", fontsize=12.5, color=INK)
    fig.savefig(IMG / "regions_compare.png")
    plt.close(fig)


def fig_pipeline() -> None:
    fig = plt.figure(figsize=(12, 5.4), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 12)
    ax.set_ylim(0, 5.4)
    ax.set_axis_off()
    stages = [
        ("input", "High-poly mesh", ["any image-to-3D output", ".glb .fbx .obj .ply .stl", "dense, no UVs"], False),
        ("gamify lowpoly", "Low-poly + UVs", ["weld, drop floaters", "voxel remesh", "QuadriFlow / decimate",
                                               "shape guard, smart UV"], True),
        ("gamify bake", "Baked maps", ["normal, AO, curvature", "position per texel", "object normal, coverage"], True),
        ("gamify regions", "Region masks", ["spec: position, normal,", "height, sphere, capsule,", "profile, curvature"], True),
        ("gamify verify", "Report", ["mesh, UV, maps", "clips: floor, loops,", "foot speed vs game"], True),
    ]
    x = 0.15
    w = 2.15
    for i, (tag, title, lines, ours) in enumerate(stages):
        color = ACCENT if ours else GREY
        ax.add_patch(Rectangle((x, 1.05), w, 3.0, facecolor="white", edgecolor=color, lw=2.2))
        ax.add_patch(Rectangle((x, 3.35), w, 0.7, facecolor=color, edgecolor=color, lw=2.2))
        ax.text(x + w / 2, 3.70, tag, ha="center", va="center", fontsize=14, color="white", weight="bold")
        ax.text(x + w / 2, 3.0, title, ha="center", va="center", fontsize=14.5, color=INK, weight="bold")
        for k, ln in enumerate(lines):
            ax.text(x + w / 2, 2.5 - k * 0.38, ln, ha="center", va="center", fontsize=12, color=INK)
        if i < len(stages) - 1:
            ax.add_patch(FancyArrowPatch((x + w + 0.02, 2.55), (x + w + 0.24, 2.55), arrowstyle="-|>",
                                         mutation_scale=20, color=GREY, lw=2))
        x += w + 0.26
    ax.text(2.55, 0.55, "Blender, background mode (-b)", fontsize=12, color=GREY)
    ax.plot([2.55, 7.2], [0.85, 0.85], color=GREY, lw=1.5)
    ax.text(7.4, 0.55, "plain Python + numpy", fontsize=12, color=GREY)
    ax.plot([7.3, 9.5], [0.85, 0.85], color=GREY, lw=1.5, ls=(0, (4, 3)))
    ax.text(9.62, 0.55, "Blender", fontsize=12, color=GREY)
    ax.plot([9.62, 11.95], [0.85, 0.85], color=GREY, lw=1.5)
    ax.text(0.15, 4.85, "One command per stage; every stage writes a JSON manifest next to its files.",
            fontsize=14, color=INK)
    fig.savefig(IMG / "pipeline.png")
    plt.close(fig)


def fig_report(work: Path) -> None:
    rep = json.loads((work / "walker-faulty_verify.json").read_text())
    gates = rep["gates"]

    def fmt(v: object) -> str:
        if isinstance(v, float):
            return f"{v + 0.0:.4g}"
        if isinstance(v, dict):
            short = {"stance_game_m_per_s": "stance", "game_m_per_s": "game", "max_dev": "max dev"}
            return ", ".join(f"{short.get(k, k)} {fmt(x)}" for k, x in v.items())
        if isinstance(v, list):
            return "-" if not v else ", ".join(map(str, v))
        return str(v)

    n = len(gates)
    fig = plt.figure(figsize=(12, 0.37 * n + 1.6), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    total_h = 0.37 * n + 1.6
    ax.set_xlim(0, 12)
    ax.set_ylim(0, total_h)
    ax.set_axis_off()
    ok = sum(g["ok"] for g in gates)
    ax.text(0.25, total_h - 0.5, "gamify verify  walker-faulty.glb  --config examples/verify/walker.json",
            fontsize=14, color=INK, family="DejaVu Sans Mono")
    ax.text(11.75, total_h - 0.5, f"FAIL  {ok} / {n} gates", fontsize=15, color=ACCENT, weight="bold", ha="right")
    cols = [0.25, 1.25, 5.3, 6.35, 9.4]
    y = total_h - 1.15
    for c, h in zip(cols, ["group", "gate", "result", "value", "limit"]):
        ax.text(c, y, h, fontsize=12.5, color=GREY, weight="bold", va="center")
    ax.plot([0.2, 11.8], [y - 0.2, y - 0.2], color=GREY, lw=1)
    for g in gates:
        y -= 0.37
        bad = not g["ok"]
        if bad:
            ax.add_patch(Rectangle((0.2, y - 0.17), 11.6, 0.34, facecolor="#e8eefb", edgecolor="none"))
        color = ACCENT if bad else INK
        ax.text(cols[0], y, g["group"], fontsize=12, color=GREY, va="center")
        ax.text(cols[1], y, g["name"], fontsize=12, color=color, va="center", weight="bold" if bad else "normal")
        ax.text(cols[2], y, "FAIL" if bad else "pass", fontsize=12, color=color, va="center",
                weight="bold" if bad else "normal")
        val = fmt(g["value"])
        ax.text(cols[3], y, val if len(val) < 40 else val[:37] + "...", fontsize=12, color=color, va="center")
        ax.text(cols[4], y, fmt(g["limit"]), fontsize=12, color=INK, va="center")
    fig.savefig(IMG / "verify_report.png")
    plt.close(fig)


def fig_bench() -> None:
    p = ROOT / "docs" / "bench" / "lowpoly.json"
    if not p.exists():
        print("skip bench chart: run scripts/bench_lowpoly.py first")
        return
    rows = json.loads(p.read_text())["rows"]
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.8), dpi=100)
    specs = [("high_to_low", "p95_mm", "deviation, 95th pct (mm)"), ("high_to_low", "max_mm", "deviation, max (mm)"),
             ("triangle_quality", "sliver_share", "thin triangles (< 20 deg, %)")]
    for ax, (grp, key, label) in zip(axes, specs):
        for shape, marker in (("creature", "o"), ("rock", "s")):
            for method, color, ls in (("quadriflow", GREY, "--"), ("decimate", ACCENT, "-")):
                rs = sorted((r for r in rows if r["shape"] == shape and r["requested"] == method),
                            key=lambda r: r["target_tris"])
                if not rs:
                    continue
                xs = [r["low_tris"] for r in rs]
                ys = [r[grp][key] * (100 if key == "sliver_share" else 1) for r in rs]
                ax.plot(xs, ys, ls=ls, marker=marker, color=color, lw=2, ms=7,
                        label=f"{shape}, {'QuadriFlow' if method == 'quadriflow' else 'decimate'}")
        ax.set_xscale("log")
        ax.set_yscale("log" if key != "sliver_share" else "linear")
        ax.set_xlabel("low-poly triangles", fontsize=13)
        ax.set_title(label, fontsize=14)
        ax.grid(True, which="major", color=LIGHT)
        ax.set_xticks([2000, 4000, 8000, 16000])
        ax.set_xticklabels(["2k", "4k", "8k", "16k"])
        ax.minorticks_off()
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, fontsize=12, frameon=False, loc="lower center", ncol=4)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.savefig(IMG / "bench_lowpoly.png")
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--blender")
    ap.add_argument("--work", default=str(ROOT / "work" / "figures"))
    ap.add_argument("--samples", type=int, default=24)
    a = ap.parse_args()
    work = Path(a.work).resolve()
    IMG.mkdir(parents=True, exist_ok=True)
    prepare(work, a.blender, a.samples)
    fig_hero(work)
    fig_maps(work)
    fig_regions(work)
    fig_pipeline()
    fig_report(work)
    fig_bench()
    print("figures in", IMG)


if __name__ == "__main__":
    main()
