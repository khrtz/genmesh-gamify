"""genmesh-gamify: turn generated high-poly meshes into game assets.

The pure-Python part (region painting, map helpers, mesh and animation measurements, reports)
is importable anywhere. The Blender stages live in :mod:`genmesh_gamify.blender` and run through
the ``gamify`` command line.
"""

from .checks import MeshStats, loop_closure, max_frame_drift, mesh_stats, stance_velocities, triangle_quality, weld
from .defaults import BakeConfig, Defaults, LowpolyConfig, RegionDefaults, VerifyLimits
from .maps import UVStats, fill_margin, normalize_curvature, uv_stats
from .regions import (
    Fields,
    Region,
    RegionResult,
    RegionSpec,
    RegionSpecError,
    evaluate,
    load_region_spec,
    paint_regions,
)
from .report import Gate, Report

__version__ = "0.1.0"

__all__ = [
    "BakeConfig",
    "Defaults",
    "Fields",
    "Gate",
    "LowpolyConfig",
    "MeshStats",
    "Region",
    "RegionDefaults",
    "RegionResult",
    "RegionSpec",
    "RegionSpecError",
    "Report",
    "UVStats",
    "VerifyLimits",
    "evaluate",
    "fill_margin",
    "load_region_spec",
    "loop_closure",
    "max_frame_drift",
    "mesh_stats",
    "normalize_curvature",
    "paint_regions",
    "stance_velocities",
    "triangle_quality",
    "uv_stats",
    "weld",
    "__version__",
]
