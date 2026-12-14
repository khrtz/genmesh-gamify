# genmesh-gamify

<p>
  <a href="README.md">日本語</a> ・ English
</p>

<p>
  <img alt="license MIT" src="https://img.shields.io/badge/license-MIT-1f5fd6?style=flat-square">
  <img alt="Blender 5.x" src="https://img.shields.io/badge/Blender-5.x-555555?style=flat-square">
  <img alt="Python 3.10-3.13" src="https://img.shields.io/badge/Python-3.10%E2%80%933.13-555555?style=flat-square">
</p>

Blender scripts that turn the high-poly meshes of image-to-3D generators (Hunyuan3D, Tripo, TRELLIS
and others) into game assets: a low-poly mesh with UVs, baked maps, region masks painted from baked
positions, and a verify report. One command per stage.

![The high-poly input, the gamify lowpoly mesh with UVs, and the same low-poly mesh with the normal and AO maps from gamify bake](docs/images/hero.png)

<sub>The input is a procedural demo shape made in Blender (`gamify demo creature`). No generator output ships with this repository.</sub>

---

## What it solves

A generator gives you a high-poly shape and nothing else: a shell of a few hundred thousand
triangles with no UVs, no usable edge flow and no material split. Everything after that is up to you.

| Needed | By hand or with the usual tools | genmesh-gamify |
| --- | --- | --- |
| Fit a triangle budget | Run Decimate or QuadriFlow by hand. Generator output has cracks and self-intersections, and even straight after a voxel remesh QuadriFlow stopped with "the mesh needs to be manifold" (the cause: edges under 0.1 mm) | Voxel remesh to a closed shell, weld the sub-0.1 mm edges QuadriFlow rejects, then QuadriFlow; if the shape breaks (horns shrink, say) it switches to Decimate on its own |
| Keep the detail | Set up a selected-to-active bake | Bakes normal, AO and curvature, plus **the original position and normal per texel** into `.npy` |
| Split materials by part | Project a concept image from the front, or paint by hand. Projection gives edges that follow triangle edges and copies the front onto the back | Write conditions on the baked position and normal (height, facing, sphere, capsule, panel width, curvature) in JSON / YAML; they are evaluated per texel, so edges are curves at texel resolution and the back follows the conditions too |
| Check the result | Look at it | Pass / fail on triangle count, manifoldness, orientation, UV overlap, map size and, for rigged assets, floor penetration, loop seams and foot sliding (planted-foot speed vs the speed the game moves the character) |

![Regions painted from the same front information. Top: per-face front projection. Bottom: per-texel gamify regions. Front, back and a close-up of the belt from the side](docs/images/regions_compare.png)

<sub>Top row: the earlier method, a front image projected along Y with one label per face. The belt (blue) follows triangle edges, the belly shows up on the back, and the stripe down the back is missing. Bottom row: the same regions painted from baked positions.</sub>

## Install

Needs Blender 5.x (checked with 5.1.2). The Blender side uses the numpy bundled with Blender; nothing
is installed into Blender.

```bash
pip install git+https://github.com/khrtz/genmesh-gamify
```

For YAML region specs: `pip install "genmesh-gamify[yaml] @ git+https://github.com/khrtz/genmesh-gamify"`.

Blender is found through `--blender PATH`, the `GENMESH_BLENDER` environment variable, `blender` on
`PATH`, then the default install folders on Windows and macOS.

```bash
gamify which-blender
```

Without pip, call the entry script from Blender with the same arguments:

```bash
blender -b --factory-startup --python src/genmesh_gamify/blender/entry.py -- lowpoly in.glb out/ --tris 8000
```

## Usage

Make a demo input and run every stage (Blender always runs in background mode, no window):

```bash
gamify demo creature work/creature.glb
gamify run work/creature.glb work/creature --tris 8000 \
    --spec examples/regions/creature.json --config examples/verify/static.json
```

What lands in `work/creature/`:

| File | Contents |
| --- | --- |
| `creature_low.glb` | low-poly mesh (triangles, UVs, smooth shading) |
| `creature.blend` | high-poly (hidden) and low-poly, for re-baking |
| `creature_normal.png` / `_ao.png` / `_curvature.png` | tangent-space normal (OpenGL convention), AO, curvature (0.5 = flat) |
| `creature_position.npy` / `_object_normal.npy` / `_coverage.npy` | position (m) and normal of the high surface per texel, inside-an-island mask |
| `creature_mask0.png` | region masks, four per RGBA image |
| `*_lowpoly.json` / `*_bake.json` / `*_regions.json` | per-stage records (counts, transform, shape error, timings, region shares) |
| `creature_verify.md` / `creature_low_verify.json` | verify report |

Or stage by stage:

```bash
gamify lowpoly in.glb out/ --name hero --tris 12000 --height 1.8
gamify bake out/hero.blend --size 2048
gamify regions out/hero_bake.json --spec regions.yaml        # no Blender needed
gamify verify out/hero_low.glb --bake out/hero_bake.json --tris 12000 --markdown out/report.md
```

![Baked maps: normal, AO, curvature, position per texel, object-space normal, regions painted from position](docs/images/maps.png)

## Region specs

Regions are conditions on the baked position and normal. The working frame is set by
`gamify lowpoly`: metres, Z up, -Y is the front, the lowest point on z = 0, the base centred on the
origin (the transform from the input is in `*_lowpoly.json`, `transform`).

```yaml
soft: 0.006                    # soft edge width, metres
regions:
  - name: horn                 # inside a capsule growing out of the head, outside the skull sphere
    where:
      capsule: {a: [0.085, 0.069, 1.107], b: [0.17, 0.109, 1.307], radius: 0.055, mirror: x}
      not: {sphere: {center: [0, 0.049, 0.997], radius: 0.168}}
  - name: belt                 # a band all the way round; later regions cut earlier ones
    where:
      height: {min: 0.41, max: 0.47}
      range: {axis: x, abs: true, max: 0.25}
  - name: stripe               # down the back: a panel whose width varies with height, back-facing
    where:
      profile: {along: z, across: x, points: [[0.49, 0.02], [0.71, 0.045], [0.91, 0.03]]}
      facing: {direction: back, min: 0.3}
```

| Condition | Arguments | Typical use |
| --- | --- | --- |
| `height` / `range` | `min` `max`, `axis`, `relative` (0..1), `abs` | bands, ground line, upper half |
| `facing` | `direction` (`up` `down` `front` `back` `left` `right` or `[x,y,z]`), `min` `max` | moss on top, back only |
| `sphere` / `capsule` / `box` / `plane` | centre and radius, segment and radius, box, plane | horns, claws, cuffs, head |
| `profile` | `along` `across` `points: [[t, half_width], ...]` | tabards, loincloths, a stripe down the back |
| `curvature` / `ao` | `min` `max` | dirt in creases, dark gaps |
| `all` / `any` / `not` | lists of conditions | combinations (several keys in one mapping mean `all`) |

Geometric conditions take `mirror: x` so one side is enough. Regions are evaluated in order;
`mode: over` (default) takes its share from the regions before it, `mode: add` does not. Texels
outside the UV islands are filled from their neighbours so the masks do not bleed black at seams
after mip-mapping. Examples are in [examples/regions](examples/regions).

## Python API

The pure-Python part (region evaluation, map and UV measures, verify numbers, reports) works
without Blender.

```python
from genmesh_gamify import Fields, load_region_spec, paint_regions
from genmesh_gamify.bakeio import load_fields, write_regions

fields = load_fields("out/hero_bake.json")          # position, normal, coverage, AO, curvature
result = paint_regions(load_region_spec("regions.yaml"), fields)
result.masks["belt"]       # (H, W) float32, 0..1
result.share               # share of each region inside the UV islands (including "base")
write_regions(result, "out", "hero")
```

| Name | What it does |
| --- | --- |
| `paint_regions(spec, fields)` / `evaluate(cond, fields)` | paint all regions / weight of one condition |
| `RegionSpec.from_dict` / `load_region_spec` | load and validate a spec (`RegionSpecError`) |
| `uv_stats(uv_tris)` | out-of-range, flipped, utilisation and overlap of a UV layout |
| `mesh_stats(v, f, weld_tol)` / `weld` | components, holes, non-manifold edges, degenerate triangles, signed volume |
| `triangle_quality(v, f)` | edge length coefficient of variation, share of thin triangles |
| `stance_velocities` / `loop_closure` / `max_frame_drift` | planted-foot speed, loop seam, foot drift |
| `Report` / `Gate` | pass / fail records, JSON and Markdown |
| `LowpolyConfig` / `BakeConfig` / `VerifyLimits` / `RegionDefaults` | named defaults (the basis of each value is in its docstring) |

## Pipeline

![Pipeline: high-poly input, gamify lowpoly, bake, regions, verify](docs/images/pipeline.png)

1. **lowpoly**: join the meshes, weld duplicate vertices, drop floating shells under 2 % of the
   largest. Scale to `--height`, put the base on z = 0. Voxel remesh at 1/300 of the height (6 mm on
   a 1.8 m figure), then QuadriFlow to a quad-dominant layout (one retry with a raised target if it
   lands under 85 % of the budget). If the 99.9th percentile distance from the high surface exceeds
   2 % of the height, drop QuadriFlow and decimate instead. Triangulate, smooth shade without split
   normals (so an outline hull stays closed), Smart UV Project.
2. **bake**: Cycles selected-to-active with a cage extruded by 1/150 of the height. Normal and AO,
   plus the Geometry node's Position and Normal baked through Emission into float arrays. The
   coverage mask is a white bake with margin 0.
3. **regions**: evaluate the spec per texel (numpy only).
4. **verify**: re-import the GLB or .blend and check it.

## Gates

| Group | Gate | Passes when |
| --- | --- | --- |
| mesh | `triangle_budget`, `non_manifold_edges`, `degenerate_triangles`, `closed_mesh_faces_outward`, `rest_pose_below_floor_mm` | within budget, 0, 0, positive volume if closed, within 5 mm |
| uv | `uv_present`, `uv_in_unit_square`, `uv_overlap` | has UVs, no vertex outside 0..1, overlap at most 0.1 % |
| maps | `maps_present`, `maps_size` | every file of the manifest exists at the expected size |
| anim | `duration_<clip>`, `required_bones`, `weights_nan` / `_zero` / `_normalised` | length within 0.02 s, bones present, weights sum to 1 within 0.001 |
| anim | `floor_penetration_mm` | the skinned body stays within 5 mm of the floor in every frame of every clip |
| anim | `idle_foot_drift_mm_per_frame` | planted feet in the idle move at most 1.0 mm per frame |
| anim | `loop_closure_<clip>_mm` | every joint within 2.0 mm between the first and the last frame |
| anim | `<clip>_stance_moves_backwards`, `_stance_steady_speed`, `_speed_matches_game` | the planted foot moves backwards, its speed varies by at most 25 %, and matches the game's movement speed within 10 % |

Animation gates run only when the config ([examples/verify/walker.json](examples/verify/walker.json))
has an `animation` block. Foot bone names, the facing direction, the game speed and the model-to-game
scale come from the config, so no bone naming convention is assumed.

![Example verify report: floor penetration and movement speed fail](docs/images/verify_report.png)

<sub>`gamify demo walker-faulty` sinks the planted feet 12 mm into the floor and shortens the stride by 20 %. Exactly those two of 21 gates fail.</sub>

## Measurements

### The demo inputs through every stage

Conditions: Blender 5.1.2, AMD Ryzen 9 5900X (12 cores), Windows 11. CPU bakes, 2048 px, 64 samples.
Inputs are the procedural shapes from `gamify demo` (seed 0), not generator output.

| | `creature` | `rock` |
| --- | --- | --- |
| High-poly triangles | 390,028 | 327,680 |
| Budget → low-poly triangles | 8,000 → 8,000 | 4,000 → 4,000 |
| Method | Decimate (QuadriFlow rejected by the shape guard: 99.9th percentile distance 119 mm over the 26 mm limit) | QuadriFlow (the 1.2 % over budget trimmed by Decimate) |
| Distance high → low: mean / 95th pct / max | 0.28 / 0.69 / 9.7 mm (1.31 m tall) | 2.3 / 6.3 / 17.3 mm (0.82 m tall) |
| Thin triangles (smallest angle < 20°) | 9.4 % | 0.25 % |
| `lowpoly` time | 22 s | 61 s |
| `bake` time (6 maps) | 29 s | 27 s |
| `regions` time (numpy, 2048², 4 / 3 regions) | 5.6 s | 4.1 s |
| `verify` | 10 / 10 pass | 10 / 10 pass |

The whole `run` took 68 s of wall-clock time for the creature, Blender start-up included.

### Low-poly method and budget

![Distance from the high surface (95th percentile and max) and share of thin triangles per budget; QuadriFlow vs Decimate, creature and rock](docs/images/bench_lowpoly.png)

<sub>[docs/bench/lowpoly.json](docs/bench/lowpoly.json) from `scripts/bench_lowpoly.py`, QuadriFlow measured with the shape guard off. Distance from high-poly vertices (up to 60,000 sampled) to the low-poly surface. Some runs overlapped another Blender job, so treat the times as rough.</sub>

- **Decimate stays closer to the shape.** Its 95th percentile distance is 2.5 to 4.3 times lower
  than QuadriFlow's at every budget (creature at 8,000: 0.69 mm vs 2.68 mm; rock at 8,000: 1.47 mm
  vs 3.85 mm).
- **QuadriFlow gives the more even mesh.** 0 to 2 % thin triangles vs 4 to 9 % for Decimate, edge
  length coefficient of variation 0.19-0.29 vs 0.28-0.35. That is what matters for shading and
  for bending.
- **QuadriFlow shortens thin protrusions.** On the creature the horns got shorter at budgets of
  2,000 to 8,000; the distance from the horn tips to the low mesh reached 147 to 178 mm (11 to 14 %
  of the height). Hence the shape guard (2 % of the height): QuadriFlow is tried first and replaced
  by Decimate only when the shape breaks. Use `--no-quadriflow` to always prefer the shape.

### Difference from per-face front projection

Comparing the region each face gets (the texel at the face's UV centroid) between the two rows of
the comparison figure, per-face front projection labels **6.8 %** of the surface area differently:
1.6 % of front-facing and 12.4 % of back-facing area (creature, 8,000 triangles, 4 regions). The
"front image" for the projection is an orthographic front render of the per-texel result, so both
start from the same front information; the difference comes from per-triangle edges and from the
front being copied onto the back.

### Records from the source project

This library generalises the pipeline of a project that brought image-generated 3D characters into
a game. Its records (November 2026, generated characters; their meshes are not included):

- Raw Hunyuan3D 2.1 output was about 308k faces. The earlier pipeline (6 mm remesh → colour split by
  front projection → silhouette-preserving decimation) gave a humanoid body of 11,818 triangles
  (budget 12,000) in 13 s.
- Budgets in use: 9,000-10,000 triangles for small creatures, 12,000 for humanoids, 14,000 for
  large creatures, 2048 px maps. The post-processing took a few minutes per character including bakes.
- The earlier colour split was a front projection: the tabard edge came out jagged, the belt
  vanished, and the back got no colour of its own. `gamify regions` was built to fix that.
- The humanoid version of the checks had 19 gates, all passing: idle foot drift 0.013 mm/frame, floor
  penetration at most 2.83 mm, loop seams 0 mm. The same check measured the run at 7.18 m/s from the
  planted-foot speed and flagged it as too fast for an armoured soldier. `gamify verify` is that
  version with bone names and the height table moved into the config.

## Design decisions and what was dropped

- **Regions from conditions on baked positions instead of a front projection.** A projection can
  only give one label per face and knows nothing about the back. With position and normal baked
  per texel, conditions are evaluated in 3D and edges land on texels. The conditions are
  declarative because the original region scripts were full of per-character constants (head
  radius, horn thickness, colour thresholds for a loincloth) and could not be reused.
- **Weld sub-0.1 mm edges before QuadriFlow.** Even straight after a voxel remesh, QuadriFlow
  stopped with "the mesh needs to be manifold and have face normals that point in a consistent
  direction". There were no non-manifold edges or vertices; Blender's check compares the end points
  of every edge with a 1e-4 tolerance, and 27 edges shorter than 0.1 mm were enough to fail it.
  Merging duplicate vertices fixed it.
- **A shape guard after QuadriFlow.** As measured above, QuadriFlow shortens thin protrusions. If the
  99.9th percentile distance from the high surface exceeds 2 % of the height, Decimate is used
  instead. 2 % sits between the two values measured on the creature (QuadriFlow 11 %, Decimate 0.7 %).
- **Triangulate with bmesh.** In background mode, the edit-mode triangulate operator called right
  after QuadriFlow returned `FINISHED` and left the quads in place. The mesh data is triangulated
  directly with bmesh.
- **No split normals.** Detail goes to the normal map and the low mesh is smooth shaded throughout,
  so an inverted-hull outline stays closed (a decision of the source project).
- **A separate coverage bake.** The bake margin copies neighbouring values, so the position bake
  cannot tell inside from outside an island. A white bake with margin 0 gives the island mask.
- **CPU bakes by default.** On a GPU shared with other jobs, an OptiX bake did not get past the
  first map in 7 minutes and was stopped. The CPU does all six in 27-29 s. `--device auto` uses the GPU.
- **Dropped: a second UV pack.** Re-packing with rotation after Smart UV Project took more than
  10 minutes in the source project, so it is not done.
- **Dropped: regions from reference-image colours, and horns by thickness.** The source scripts
  measured a cloth panel's width from pale, low-saturation pixels of a front reference image and cast
  rays through the mesh to find thin parts as horns. Both need numbers tuned to one character and one
  art style; `profile` (half-widths you write down) and `capsule` replace them.

## Out of scope

- **Rigging and animation.** Fitting a skeleton (`rig_*.py`) and per-species proxy bodies
  (`proxy.py`) in the source project are tied to one humanoid animation library's bone names and to
  per-character proportion tables, so they could not become a generic stage. Only the checks
  (`gamify verify`) were generalised, with bone names passed in the config.
- **Colour textures.** Only shape information is baked (normal, AO, curvature, position, normal);
  there is no re-bake of the generator's colour texture.
- **Joint edge loops.** No automatic retopology (QuadriFlow included) puts edge loops around
  elbows and knees. Bodies that bend need a base mesh or manual cleanup.

## Limitations and known issues

- QuadriFlow can land under the budget (creature at 8,000: 6,606 on the first run, 7,326 after the
  retry with a raised target). When the shape guard switches to Decimate, triangle sizes are uneven.
- Region coordinates are absolute in the working frame, so differently shaped assets need their own
  spec. Nothing finds landmarks (head, wrists) automatically. Specs written only with `relative`
  heights and `facing` carry over between shapes.
- Curvature is Cycles pointiness and picks up the fine noise of the high mesh (third map in the maps
  figure).
- The AO distance is not set (Blender's default, as in the source project).
- Tested only on Windows 11 with Blender 5.1.2. Linux and macOS should only differ in how Blender is
  found, but this is unverified. CI runs only the parts that do not need Blender (numpy).
- The Blender tests (`GENMESH_BLENDER=<path> pytest -m blender` or `pytest -m blender --blender=<path>`, about a minute) are meant to be run locally.

## Tests and figures

```bash
pip install -e ".[dev,figures]"
pytest                                             # numpy parts (Blender tests skip themselves)
GENMESH_BLENDER=/path/to/blender pytest -m blender # the demos through every stage (about a minute)
python scripts/make_figures.py                     # rebuild docs/images (Blender -b and matplotlib)
python scripts/bench_lowpoly.py                    # rebuild docs/bench/lowpoly.json (about 20 minutes)
```

Notes on the generator side (running Hunyuan3D on a 10 GB GPU, licences) are in
[docs/generators.md](docs/generators.md).

## License

MIT ([LICENSE](LICENSE)).

| Component | License | Use |
| --- | --- | --- |
| Blender (5.x) | GPL-3.0-or-later | called as an external program; Blender add-ons must be GPL-compatible, which MIT is |
| numpy | BSD-3-Clause | dependency |
| PyYAML (optional) | MIT | YAML region specs |
| matplotlib (figures only) | matplotlib License (PSF-based) | `scripts/make_figures.py` |
| pytest (development only) | MIT | tests |

No model weights or data ship with this repository. All figure and test inputs are procedural
shapes made in Blender. When you use generator output, follow the generator's terms. In particular,
the Hunyuan3D 2.1 Community License excludes use of outputs in the EU, the UK and South Korea
([docs/generators.md](docs/generators.md)).
