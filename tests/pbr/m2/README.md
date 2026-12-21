# M2 · Direct lighting on Apple Silicon

[Example 58](../../../examples/58-pbr-materials/materials_macos.mm) is a
standalone AppKit host. It loads a checked Metal pack from an external
working directory, initializes one bgfx device with fallback disabled and
submits ordinary and physically based draws to one linear target. All test
geometry, channel patterns, card data and shaders are original to the fork.
The sample uses the system font through Core Text and ships no font files.

## Build, test and play

From the fork root, use the pinned sibling bx and bimg checkouts and the
accepted native M0 shader compiler. The host requires Xcode command line
tools, an active desktop, the native arm64 Python toolchain and NumPy.
Only diagnostic scripts use NumPy (BSD-3-Clause) to handle large float
arrays, reduce independent error statistics and preserve linear samples.
Image buffers need several hundred MiB of system memory. There is no
additional link or runtime dependency in the library. Normal bx linking
is required. Forced loading of the whole amalgamated bx archive remains
outside the accepted configuration.

Choose an unused evidence prefix (`id`) for each set of measurements.
Use the same `package` across runs and milestones. The builder reuses
verified outputs in `Release` (default) or `Debug` and refreshes that
configuration when inputs change. Run in order and stop on any failure.

The scripts select the Apple M3 Max by default. Use the exact name of
the intended physical Apple device if replaying on another arm64 Mac.

```sh
id=direct-local01
package=Release
python3 -B -m unittest discover -s tests/pbr/m2 -v
python3 -B tests/pbr/common/test_programs.py -v
python3 -B tests/pbr/m2/run_analytical.py "$id-analytical"
python3 -B tests/pbr/m2/run_integration.py "$id-integrals"
python3 -B tests/pbr/common/dev_macos.py "$package"
python3 -B tests/pbr/m2/run_materials.py "$id-inputs" --package "$package"
python3 -B tests/pbr/m2/sample_basis.py "$id-reference"
python3 -B tests/pbr/m2/run_basis.py "$id-basis" --reference "$id-reference" --samples 32768 --layout sqrt
python3 -B tests/pbr/m2/run_direct.py "$id-direct" --package "$package" --basis "$id-basis"
python3 -B tests/pbr/m2/profiles.py "$id-lobes" --package "$package" --basis "$id-basis"
python3 -B tests/pbr/m2/run_grid.py "$id-grid" --package "$package" --basis "$id-basis"
python3 -B tests/pbr/m2/stability.py "$id-limits" --package "$package" --basis "$id-basis"
python3 -B tests/pbr/m2/run_grid.py "$id-grid" --demo
```

Each experiment writes its request, recorded commands, sources, raw
measurements and result to `.build/m2/<run>/evidence/M2/`. Build identities
are under `.build/pbr/<package>/`. A previously verified grid can be opened
directly with the last command and its own run ID. The launcher stages the
same executable, table and shaders after checking their hashes. These
development artifacts are local to the measured host.

| Key | Action |
| --- | --- |
| 1, 2, 3 | Combined, diffuse or specular radiance |
| 4, 5, 6 | Encoded normal, linear base color or metallic / authored roughness / GGX alpha |
| Arrows | Choose a grid sphere for the enlarged view |
| Space | Play or pause the light orbit |
| [ or ] | Move the light 15 degrees |
| F | Hold the light at normal incidence |
| H | Hide or show labels |
| R | Reset the view and resume the orbit |
| Q or Escape | Exit |

## Library boundary

The [opt-in C++ API](../../../include/bgfx/pbr.h) belongs to the existing
static target. Keep the context and encoder operations on the API thread.

1. Confirm the package identity, create a context, call `preflightLighting`
   before registering the verified surface shaders and reserve the
   `s_pbr*` and `u_pbr*` names. Serialize registration. At this pin a
   shader creates uniforms as it loads. A type collision can assert
   before a program exists. A private, enabled-only accessor in
   `src/bgfx.cpp` lets the opt-in unit check the registry under its
   resource lock. The Metal packer and loader validate v14 metadata,
   constant offsets, varying layout, texture dimensions and slots.
   Use `PBR_GEOMETRY=1` for mesh draws, including the grid. This checks
   the actual triangle horizon and repairs smooth normals that face
   away from the eye. Analytical swatches omit this definition because
   the triangles only carry independent sample directions.
2. Give `configureLighting` a borrowed program and verified native
   float table. Keep the program live until replacement or destruction.
   The context owns its uniform references and copies the table. Use
   `createSurface` with right-handed counterclockwise triangles, unit
   normals and top-left texture coordinates. The current model matrix
   accepts rotation, translation and positive uniform scale only.
3. Create materials between frames. Reuse immutable surface and material
   handles for draws. The base map uses hardware sRGB decoding for RGB.
   Its alpha and the data map are linear. Data G multiplies roughness
   and B multiplies metallic. The material defaults to opaque white.
   The absent-map path shares a white texel. Textures remain pinned
   until the last material is changed or released.
4. Use `prepareFloatFrame` for RGBA32F and D24S8 or `prepareFrame` for
   RGBA16F and D24S8. Bind the chosen view and matching camera on the
   host. Set one lighting snapshot and submit opaque `LitDraw` records
   through a clean encoder. End the encoder and call `finishFrame`.
   All draws into a scaled target must use the same storage scale.
   Restore physical values before display and reporting.
5. The host handles resolve, capture, presentation and exactly one
   frame advance for each displayed frame. The capture harness also
   advances empty frames until pending reads complete. Destroy the
   context and borrowed program before device shutdown. Never reuse
   a context after device loss.

## Equations and independent controls

The [scalar CPU reference](../reference/brdf.h) derives from the fork's
material equations. See [microfacet theory](https://www.pbr-book.org/4ed/Reflection_Models/Roughness_Using_Microfacet_Theory),
the [glTF metallic-roughness contract](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html#reference-material-pbrmetallicroughness)
and [sRGB](https://registry.color.org/rgb-registry/srgb). Two seeded Gauss
partitions (37191 and 193871) refine from 262,144 to 2,097,152 samples.
A second integral over incoming directions checks the slope quadrature.
CPU tests include compensated furnace and absorption checks. The M2
shader uses **single scattering** throughout, including the dielectric
diffuse budget. Its distribution denominator uses the squared length of
the normal/half-vector cross product to keep the small sine term.

The original [lookup baker](../../../tools/pbr-bake/basis.h) uses a
spherical cap change of variables from [Dupuy and Benyoub, 2023](https://arxiv.org/abs/2306.05044).
Its deterministic seed-zero Hammersley sequence uses a squared cap-height
parameter and the corresponding Jacobian. Three-point Gauss integration
of the linear segments with density 4x³ gives the cosine average in
x = sqrt(N·V). Revision 2 stores A, B, mean A and mean B as 256 × 256
RGBA32F, bottom roughness 0.06 at row zero and 1 at row 255. The native
shader interpolates four point samples at exact texel centers. Independent
reference code reads no baked data. Opposite signs, swapped channels,
linear alpha, excess energy, dropped incident cosines, coarser tables,
linear coordinates and half quantization have separate rejection checks.

The perspective grid uses 3,800 logical pixels of focal length on a
1,920 × 1,280 canvas. Its eye is at the origin and looks down −Z.
Grid centers are at −3.8 m. The card is a separate Lambert draw with
reflectance 0.18 under π lux. The camera is fixed and the light circles
the viewing axis at 36° inclination. Capture uses a regular 2 × 2
supersample resolve. The interactive window uses a single sample above
3.2 million backing pixels. The reference evaluates the shader inputs
again at each measured subsample normal with independent double math,
a camera ray from the projection and reintegrated dielectric curves.
Each sphere uses a fixed 37-pixel interior disk. Excluded silhouettes
remain visible in the full image. The comparison tests each RGB channel
and lobe separately. `grid-difference.png` shows absolute linear error
amplified by 1,000 before sRGB display. EXRs preserve unclipped values.
The numerical comparisons do not establish correctness of mesh normals
by themselves. The geometry and normal tests cover that boundary.

The grid keeps two scores. `grid-reference.csv` and the difference
images use the smooth sphere. `grid-faces.csv` uses the same samples,
lobes, masks and 2% limit, adding the actual triangle horizon before
averaging. The [CPU check](grid_reference.py) recovers a face from the
measured normal on the 96 × 48 sphere using longitude and the projected
ring chord. It never takes shader derivatives. Both triangles share the
same plane in each cell. The corner cross products in [the unit test](test_grid.py)
check that construction. A pixel whose last direct contribution is
blocked must be exactly dark even when the whole region passes.

The host applies unit exposure and the global luminance operator from
[Reinhard et al., equation 3](https://icg.gwu.edu/sites/g/files/zaxdzs6126/files/downloads/Photographic%20Tone%20Reproduction%20for%20Digital%20Images.pdf#page=3).
An out-of-gamut peak is compressed toward gray at fixed luminance.
Diagnostic modes skip the operator. The label texture is unpremultiplied,
decoded and blended in display-linear space. A single explicit sRGB
transfer writes BGRA8. The capture tests compare that result independently
on opaque pixels with labels hidden. No M4 color qualification is implied.

The narrow-floor trial changes only the single-scatter specular weight.
It has no matched lower-floor table. Measure the 0.04, 0.06 and 0.08
choices separately from quantization. At 11 lux the brightest normal
sample at 0.06 exceeds half range. The half-storage check uses 0.5 for
this **one fixture** and verifies every positive sample after reversal.
No fixed scale is safe for arbitrary lighting. The grid uses full floats.
A deliberately unscaled half run is retained as a negative control.
Neither the reference images nor the provisional floor have human approval.
