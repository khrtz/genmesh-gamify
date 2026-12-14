"""Named default values for every stage, with where each value came from.

All lengths are metres in the working frame produced by ``gamify lowpoly``: Z up, the asset's
lowest point on z = 0, centred on its base in X/Y. Values given "per height" are multiplied by
the asset's height, so a 0.3 m prop and a 3 m figure get the same relative treatment.

Provenance: values marked "used" are the values of the production scripts this library was
extracted from, where they ran on generated characters (1.25-3.2 m tall, 9,000-14,000 triangle
budgets, 2048 px bakes). Values marked "measured" come with a recorded measurement. Values marked
"chosen" are structural choices of this library, not tuned on data.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class LowpolyConfig:
    """Settings for ``gamify lowpoly`` (clean, remesh, reduce, unwrap)."""

    target_tris: int = 10_000
    """Triangle budget of the low mesh. Measured budgets: 9,000-10,000 for a 1.8 m small
    creature, 12,000 for a 1.8 m armoured figure, 14,000 for a 1.9 m large creature."""

    height: float | None = None
    """Scale the input so its Z extent equals this many metres. ``None`` keeps the input scale
    (generators often normalise to a unit box, so a real height is usually wanted)."""

    ground: bool = True
    """Put the lowest point on z = 0 and centre X/Y on the base (chosen)."""

    base_band: float = 0.15
    """The base centre is the X/Y bounding-box centre of the lowest 15 % of the height (used:
    centres a standing figure on its feet rather than on its outstretched arms)."""

    shell_min_ratio: float = 0.02
    """Connected shells with fewer vertices than 2 % of the largest shell are dropped as
    floaters (used)."""

    weld_per_size: float = 1e-6
    """Vertices closer than this fraction of the largest extent are welded before the shell
    analysis (chosen: exporters split vertices along flat-shaded edges and UV seams)."""

    voxel_per_height: float = 0.006 / 1.8
    """Voxel size of the remesh before reduction, as a fraction of the height: 6 mm on a 1.8 m
    figure (used). The voxel pass closes cracks and self-intersections of generator output
    before QuadriFlow, which does not clean intersecting shapes itself."""

    use_quadriflow: bool = True
    """Try QuadriFlow (quad dominant, even edge lengths) first; fall back to collapse decimation
    if it fails or returns fewer than a quarter of the target (used)."""

    quadriflow_seed: int = 0
    quadriflow_max_deviation: float = 0.02
    """Shape guard: if the 99.9th percentile distance from the high surface to the QuadriFlow
    result exceeds 2 % of the height, use collapse decimation instead (chosen between two
    measurements on the demo creature at 8,000 triangles: QuadriFlow shortened the horns, max
    147 mm = 11 % of the height; decimation max 9.7 mm = 0.7 %)."""

    quadriflow_retry_below: float = 0.85
    """If QuadriFlow returns fewer than 85 % of the budget, run it once more from the voxel mesh
    with the target scaled up by the shortfall (chosen; measured on the demo creature: 6,606
    triangles on the first run for an 8,000 budget)."""
    tri_tolerance: float = 1.0
    """If the result is over the budget times this factor, a collapse decimate trims it (chosen:
    the budget is a hard limit, and ``gamify verify`` checks it without tolerance; QuadriFlow
    overshot by 1.2 % on the demo rock at 4,000)."""

    uv_angle_deg: float = 66.0
    """Smart UV project angle limit in degrees (used)."""

    uv_island_margin: float = 0.003
    """Island margin in UV units (used, together with an 8 px bake margin at 2048 px)."""


@dataclass(frozen=True)
class BakeConfig:
    """Settings for ``gamify bake`` (Cycles, selected to active)."""

    size: int = 2048
    """Square map size in pixels (used: 2048 for 1.25-3.2 m figures)."""

    samples: int = 64
    """Cycles samples for the bakes (used)."""

    cage_per_height: float = 0.012 / 1.8
    """Cage extrusion as a fraction of the height: 12 mm on a 1.8 m figure (used)."""

    ray_per_height: float = 0.03 / 1.8
    """Maximum ray distance as a fraction of the height: 30 mm on a 1.8 m figure (used)."""

    margin_px: int = 8
    """Bake margin in pixels, extend mode (used at 2048 px)."""

    device: str = "cpu"
    """``cpu`` (default) or ``auto`` (OptiX, then CUDA / HIP / oneAPI / Metal, else the CPU).
    Measured on the demo creature (390k-face high, 7.3k-triangle low, 2048 px, 64 samples):
    37 s for all maps on the CPU. On a GPU shared with other jobs the OptiX bake did not get past
    the first map in 7 minutes, so the GPU is opt-in."""

    curvature_percentile: float = 97.0
    """Curvature is normalised around its median so that the 97th percentile of the absolute
    deviation maps to 0 / 1 (used)."""

    maps: tuple[str, ...] = ("normal", "ao", "curvature", "position", "object_normal", "coverage")


@dataclass(frozen=True)
class VerifyLimits:
    """Pass / fail limits of ``gamify verify``."""

    floor_penetration_mm: float = 5.0
    """Lowest skinned vertex over every frame of every clip may go at most 5 mm below z = 0
    (used; measured: an accepted walking figure reached 2.83 mm)."""

    loop_closure_mm: float = 2.0
    """Every joint head, first frame vs last frame of a looping clip (used; measured: clips
    edited from an animation library closed at 0 mm)."""

    speed_tolerance: float = 0.10
    """Stance-foot speed of the locomotion clip vs the speed the game moves the character:
    within +-10 % (used)."""

    stance_speed_spread: float = 0.25
    """Max deviation of single-frame stance speeds from their mean, as a share of the mean
    (used)."""

    idle_foot_drift_mm: float = 1.0
    """Planted-foot drift per frame in the idle clip (used; measured: 0.013 mm/frame on an
    accepted idle)."""

    duration_tolerance_s: float = 0.02
    weight_sum_tolerance: float = 1e-3
    contact_height_m: float = 0.006
    """A foot point within 6 mm of the lowest foot height counts as in contact (used)."""

    uv_overlap_max: float = 0.001
    """Share of used UV texels covered by more than one triangle (chosen; measured on smart
    project output at a 1024 raster: 0 on the demo rock, 0.0017 % on the demo creature, so the
    allowance only absorbs rasterisation at nearly shared edges)."""

    uv_raster: int = 1024


@dataclass(frozen=True)
class RegionDefaults:
    """Defaults of the region painter when a spec does not set them."""

    soft_m: float = 0.006
    """Width of the soft edge of geometric conditions in metres (used: the cloth panel edges
    ramped over -3 mm .. +6 mm, about 2-4 texels at 2048 px on a 1.8 m figure)."""

    soft_dot: float = 0.1
    """Width of the soft edge of direction conditions, in cosine units (chosen)."""

    margin_iterations: int = 10
    """Rounds of neighbour fill into texels outside the UV islands (used, with an 8 px bake
    margin)."""


@dataclass(frozen=True)
class Defaults:
    lowpoly: LowpolyConfig = field(default_factory=LowpolyConfig)
    bake: BakeConfig = field(default_factory=BakeConfig)
    verify: VerifyLimits = field(default_factory=VerifyLimits)
    regions: RegionDefaults = field(default_factory=RegionDefaults)
