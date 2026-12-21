# M3 · Environment lighting on Apple Silicon

Use the [M2 prerequisites](../m2/README.md#build-test-and-play) and the
pinned M0 ordinary Release `ref` archives. The CPU tools require no
window. The scripts run natively on macOS arm64. Use normal bx linking,
the existing NumPy installation and the source layout with sibling bx
and bimg. Run commands from the fork root. Choose a fresh short ID for
each replay. Reusing a verified input ID is supported, overwriting an
experiment is disallowed.

## Original source fields and host filters

```sh
id=environment-local01
python3 -B -m unittest discover -s tests/pbr/m3 -v
python3 -B tests/pbr/m3/run_skies.py "$id-skies"
python3 -B tests/pbr/m3/run_bimg.py "$id-audit" --reference "$id-skies"
python3 -B tests/pbr/m3/run_cube.py "$id-cube" --reference "$id-skies"
python3 -B tests/pbr/m3/run_diffuse.py "$id-diffuse" --reference "$id-skies"
python3 -B tests/pbr/m3/run_specular.py "$id-specular" --reference "$id-skies"
python3 -B tests/pbr/m3/run_compact.py "$id-compact" --reference "$id-skies" --prefilter "$id-specular"
```

Under `.build/m3/<run>/evidence/M3`, each experiment retains a source
archive, parameters, tool versions, commands, raw logs, hashes and a
result. A passing audit identifies both useful and unsuitable inherited
operations. Read the per-operation rows before reusing an image path.

- `skies.json` describes the seven original analytic sources. The EXRs
  are centered, top-down linear-sRGB FLOAT. The PNGs are previews.
- `bimg-audit.csv` covers decoding, mapping, radiance scaling and KTX1
  headers. The isolated audit links the inherited filter separately.
- `seams.csv` covers the full source pyramid. A flipped face must fail.
- `diffuse.csv` compares irradiance divided by π at every output texel.
  The earlier cosine-sampling estimates are retained as controls.
- `prefilter.csv` and `prefilter.svg` describe the seven-level normalized
  GGX cube. They measure the seam sun as if no separate light had been
  declared. `peak-bias.csv` in the compact run exposes the resulting
  interpolation error. The stored-direction measurements alone cannot
  establish a valid fractional response.
- `compact.json`, `24000.svg` and `11200.svg` cover the declared seam
  and outdoor lights. The separate linear response and the filtered
  residual together represent the original specular sky. Both use
  the same exposure. The full original field still supplies diffuse.
  These checks concern incident radiance before the material response.

## Matched table and native furnace

Use a completed revision 2 [M2 basis](../m2/README.md#build-test-and-play)
with the 32,768-candidate square-root layout. The example below also
shows how to regenerate it when source or tool inputs have changed.
The shared Release slot verifies and reuses a compatible build. A run
ID names evidence only.

```sh
python3 -B tests/pbr/common/dev_macos.py Release
python3 -B tests/pbr/m2/sample_basis.py "$id-cells"
python3 -B tests/pbr/m2/run_basis.py "$id-basis" --reference "$id-cells" --samples 32768 --layout sqrt
python3 -B tests/pbr/m3/run_reflectance.py "$id-lookup" --basis "$id-basis"
python3 -B tests/pbr/m3/run_furnace.py "$id-furnace" --reference "$id-lookup" --package Release
```

The furnace uses strict Metal, the physical Apple device, fixed inputs
and RGBA32F readback. Choose the physical adapter with `--device` when
its name differs from Apple M3 Max. Set `Lighting::scattering` to
`Scattering::Compensated` to enable both direct and sky compensation.
`Lighting::uniformSky` is incoming RGB radiance. Zero plus the default
single-scattering mode preserves direct-only rendering.

`reflectance.json` records agreement with the M2 basis, the independent
quadrature and both refinement steps. `furnace.csv` reports each
channel, material, sky, scattering setting and diagnostic separately.
The three EXRs contain the measured values, reference and absolute
error in the same order as the frame list. Each 35-row block varies
normal across columns and material down rows. The dark-error scale is
0.01. Both regional RMS and individual scaled error must stay within 2%.

## Package generation and upload

The incremental [host build](build_bake_macos.py) resolves transitive
headers, fingerprints compiler and SDK inputs and verifies the ordinary
M0 libraries. It compiles only changed Release units under
`.build/osx-arm64/obj/Release/pbr-bake`. The executable and build receipt
share a name under `.build/osx-arm64/bin`. The [publisher](../../../tools/pbr-bake/pack.py)
uses Python's standard library. It snapshots the panorama in a temporary
directory, checks all KTX1 payloads, writes the runtime index, verifies
the final manifest against the data and renames the directory into place.
Give it a **new** output name. Supply the compact light's axis, sharpness
and **unscaled** RGB peak only when that component is known analytically.
The publisher and native code apply the same input scale.

From the fork root, continue the earlier sequence with the same `id`.

```sh
python3 -B tests/pbr/m3/build_bake_macos.py
python3 -B tests/pbr/m3/run_packages.py "$id-bake" --reference "$id-skies" --compact "$id-compact" --lookup "$id-lookup"
python3 -B tests/pbr/m3/run_uploads.py "$id-upload" --bakes "$id-bake" --package Release --controls
```

For one standalone bake the same source can be used directly.

```sh
ref=".build/m3/$id-skies/evidence/M3/reference"
python3 -B tools/pbr-bake/pack.py --tool .build/osx-arm64/bin/pbr-bakeRelease \
  --input "$ref/outdoor.exr" --output ".build/$id-sky" --generator "$ref/outdoor.json" \
  --license 'bgfx LICENSE' --author 'Original fork test fixtures' --units 'relative radiance' \
  --color-space linear-srgb --scale 1 --workers 8 --light .58 .38 .72 11200 614 491 294
```

Record the two printed SHA-256 values outside that directory. The first
identifies the source and semantic inputs. The second pins the index and
its texture digests. The example includes the complete reference record as
generator metadata. The seven-sky proof uses just the procedural field
parameters, so it has a different key.

For a native application use [EnvironmentFiles](../../../examples/pbr-common/environment_macos.h)
with that external identity, or provide the same six bounded byte ranges
and a SHA-256 callback. Pass a default `bgfx::pbr::EnvironmentRef` to
`replaceEnvironment` for a new slot. Use a live ref for transactional
replacement. Retain it on failure. Borrow the handles from
`inspectEnvironment` only while that generation is live. Call
`destroyEnvironment` between frames, or let context teardown retire it.
The [runtime reader](../../../src/pbr/environment.inl) and
[publisher](../../../tools/pbr-bake/pack.py) implement the schema together.

The suite's `bake-manifest.json` records the independent receipts for
each package. Each directory contains its own canonical metadata,
`environment.bin` and five textures. The second worker count bakes into
temporary storage. Both inventories must agree down to every byte. The
upload test first samples an asymmetric synthetic pattern, then compares
every texel, including the final stored level. It measures fractional
levels at face centers and edges, checks a request beyond the stored
range and compares the texture captures before and after replacement.
The optional CPU controls include partial allocation failures plus
AddressSanitizer and UndefinedBehaviorSanitizer.

## Environment rotation and frame state

Select the environment variant of the surface shader with the
`PBR_ENVIRONMENT=2` definition. Verify [the shader interface](../common/programs.py),
call `preflightEnvironmentLighting` before creating the program, then
call `configureEnvironmentLighting` with the live program. The caller
owns the program. Keep it live through context destruction or a successful
configuration change. The selected environment supplies the basis.

The [native probe](environment_probe.mm) creates all seven environments
and uses one context and one device. Give `setLighting` the selected
handle, its local-to-world XYZW quaternion and nonnegative intensity.
Keep `uniformSky` zero in this mode. A positive quarter turn around Y
moves the +Z marker to +X. The application still owns views and calls
`frame`. View directions and the directional light stay in world space.

```sh
python3 -B tests/pbr/m3/run_rotation.py "$id-rotation" --bakes "$id-bake" --package Release
python3 -B tests/pbr/common/dev_macos.py Debug
python3 -B tests/pbr/m3/run_rotation.py "$id-debug" --bakes "$id-bake" --package Debug
for file in rotation.csv pixels.bin capture-2/pixels.bin; do
  cmp ".build/m3/$id-rotation/evidence/M3/$file" ".build/m3/$id-debug/evidence/M3/$file" || exit 1
done
```

`rotation.json` records the ordered inputs, observations, rejected controls,
resource counts and all readback frame IDs. The first five frames exercise
zero-length interpolated normals. The second capture measures 658 frames,
eight materials and 272 normals. `rotation.csv` reports the largest scaled
absolute differences by sky, rotation and intensity. The raw `pixels.bin`
in each directory contains tightly packed little-endian RGBA32F in frame,
material, normal order. Source and irradiance diagnostics use the world
normal even on back faces. A zero normal has no lookup direction, returns
black and sets the red diagnostic channel.

## Full environment integral

These CPU jobs evaluate [the continuous sky](../reference/sky.h) at
each sample. The only source inputs are the authored field parameters.
The primary quadrature uses two independently seeded final partitions.
Set `--workers` to control concurrency. The light-space cross-check
evaluates every direction a second way and integrates the original
normalized prefilter about the mirror ray. Each program records raw
values. Acceptance requires the downstream comparison.

```sh
for sky in studio outdoor; do
  python3 -B tests/pbr/m3/run_integral.py "$id-$sky" --sky "$sky" || exit 1
  python3 -B tests/pbr/m3/run_incident.py "$id-light-$sky" --sky "$sky" || exit 1
done
python3 -B tests/pbr/m3/run_holdout.py "$id-held" --reference-only
for build in Release Debug; do
  label="$id-$build"
  python3 -B tests/pbr/m3/run_samples.py "$label-pixels" --bakes "$id-bake" --package "$build" || exit 1
  python3 -B tests/pbr/m3/run_differences.py "$label-compare" --swatches "$label-pixels" \
    --studio "$id-studio" --outdoor "$id-outdoor" \
    --studio-light "$id-light-studio" --outdoor-light "$id-light-outdoor" || exit 1
  python3 -B tests/pbr/m3/run_holdout.py "$label-held" --reference "$id-held" \
    --bakes "$id-bake" --package "$build" || exit 1
  python3 -B tests/pbr/m3/run_angular_frame.py "$label-camera" --bakes "$id-bake" --package "$build" || exit 1
done
```

[Fixed crops](integral_cases.py) sample the key, narrow sun, glancing
reflection, cube edge and corner, terminator, grazing surfaces and
horizon or divided window. Each 9 × 9 tile is an angular grid with
one normal per pixel and a fixed viewer. The additional
[held-out caps](holdout_cases.py) vary the viewing plane, surface and
sky rotation. They use the primary integrator and independent partitions.

In `comparison.json`, check both refinement changes and the independent
replicate under `changes`, including the incoming-coordinate check.
Inside `differences/<sky>/`, `errors.csv` contains the RGB statistics
for every declared crop and subregion. Use the following stage names
to separate sources of error.

| Stage | Compared quantities |
| --- | --- |
| `factorization` | Continuous filtered approximation against the full integral |
| `texture` | Sampled filters against continuous filters with identical CPU reflectance |
| `lookup` | Sampled reflectance against CPU reflectance with identical sampled filters |
| `original-split` | Reconstructed first approximation using both sets of measured shader inputs against the full integral |
| `runtime` | Actual shader readback against the full integral, including isolated terms |

The runtime row decides acceptance. Retain the failed approximations.
The five FLOAT EXRs use one tile per patch per term, with row and
column order in the report. `comparison.svg` shows total environment
radiance, unscaled absolute error, an 8× error view and both measured
scores. The display uses a fixed componentwise curve followed by sRGB.
The numerical comparison always precedes display mapping. A small
view perturbation and a joint quarter roll of the camera, object and
sky also have to agree within 1%. The native camera test uses a real
view rotation and an inverse projection to preserve swatch positions.

## Two-sky material study

The [interactive host](../../../examples/58-pbr-materials/environments_macos.mm)
uses the same library and geometry API as the M2 grid. The shapes,
palettes, sweep and both skies are original fixtures. Use the verified
Release package and seven-sky bake from the earlier steps. A new study
runs the shape and keyboard tests, builds the sample, checks the Metal
pack, captures the stills and saves a launchable receipt. The next
command reuses that receipt and stages its shaders, executable and skies
in a temporary directory.

```sh
python3 -B tests/pbr/m3/run_horizon.py "$id-horizon" --bakes "$id-bake" --package Release
python3 -B tests/pbr/m3/run_review.py "$id-study" --bakes "$id-bake" --package Release
python3 -B tests/pbr/m3/run_review.py "$id-study" --demo
python3 -B tests/pbr/m3/run_review.py "$id-study" --demo --outdoor
```

Use `PBR_ENVIRONMENT=2` and `PBR_GEOMETRY=1` together on the study
meshes. The latter uses the culled face normal when an interpolated
normal crosses the view horizon or leaves the face hemisphere. Direct
light needs to clear both the smooth and geometric horizons. Invalid
normals still fail. The [horizon test](run_horizon.py) covers the edge
cases independently of the full study.

| Key | Action |
| --- | --- |
| Tab or S | Switch between studio and outdoor |
| Space | Pause or resume the 15°/s turn |
| Left or right arrow | Pause and rotate 15° |
| [ or ] | Pause and rotate 1° |
| − or = | Adjust sky intensity by 0.25 in the range 0–4 |
| 1, 2 | Combined or direct lighting |
| 3, 4 | Total diffuse or total specular from both sources |
| 5 | Isolate the environment |
| 6, 7, 8 | Inspect world normals, base color or metallic / roughness / GGX alpha |
| 9, 0 | Inspect the specular prefilter or irradiance divided by π |
| F | Show face diagnostics with red invalidity, green rejection and blue correction |
| G | Toggle the three hero shapes and identical spheres |
| H | Toggle labels and the panorama |
| R | Restore the initial studio scene and resume rotation |
| Q or Escape | Exit |

The camera looks down −Z in an orthographic projection. The directional
light points toward (−0.47, 0.67, 0.575) after normalization and supplies
2.15 lux in the white-light convention. Both scenes use compensated
scattering, exposure 1, no jitter, the same tone curve and one sRGB
conversion. Each 1920 × 1280 still resolves four regular samples per
pixel. Live presentation uses the current drawable at one sample per
pixel. The loop angle advances with capped elapsed time. It can slow
under load. No frame-rate qualification is implied.

## Reproduce the visual comparison

Use the same shell variables as above. The full replay preserves
uncompressed raw movie frames (about 15 GiB), 32-bit FLOAT EXRs,
unencoded sample normals, PNGs, the encoded movies and the comparison
bundle. Allow at least 20 GiB free for the study and its measurements
after the previous stages. The native movie writer uses AVFoundation
on macOS 15. The gallery is static and works offline after extraction.

```sh
python3 -B tests/pbr/m3/run_stills.py "$id-stills" --study "$id-study"
python3 -B tests/pbr/m3/run_review_integral.py "$id-objects" --study "$id-study"
python3 -B tests/pbr/m3/run_turns.py "$id-turns" --study "$id-study"
python3 -B tests/pbr/m3/run_movies.py "$id-movies" --turns "$id-turns"
python3 -B tests/pbr/m3/run_strip_reference.py "$id-strip-ref"
python3 -B tests/pbr/m3/run_strip.py "$id-strip" --turns "$id-turns" \
  --reference "$id-strip-ref" --bakes "$id-bake" --package Release
python3 -B tests/pbr/m2/run_grid.py "$id-grid" --basis "$id-basis" --package Release
python3 -B tests/pbr/m3/review_gallery.py "$id-gallery" --study "$id-study" \
  --stills "$id-stills" --integral "$id-objects" --movies "$id-movies" \
  --strip "$id-strip" --regions "$id-Release-compare" --grid "$id-grid"
open ".build/m3/$id-gallery/evidence/M3/material-review/index.html"
```

- In the study's `material-review/`, inspect combined, direct,
  environment, diffuse and specular EXRs before display conversion.
  Alpha records coverage. The PNGs include the host presentation.
  The still test checks fully covered pixels, material controls, the
  continuous sweep, the diagnostic channels and the panorama separately.
- The [object integral](run_review_integral.py) selects 20 pixels per
  object by normal direction. Integrate each of their four samples
  against the original sky before averaging. Inspect `pixels.csv`
  and `regions.csv` for per-channel errors. This samples five objects.
  The full set of angular tests remains a separate check.
- Inspect all 1,440 frames per sky at quarter-degree spacing and the
  exact closure pose. The H.264 movies are 24 s at 60 fps. Numerical
  motion checks use the original BGRA, avoiding codec loss. The
  [strip test](run_strip.py) predicts a glossy strip pixel for 214
  angles, including the warm panel from 132° through 158°.
- The gallery requires compatible passing receipts. It retains the
  underlying numerical tables and the hashes in `manifest.json`.
  Keep `material-review.zip` immutable. The included `review.md` lists
  build, shader, sky and capture identities. Save a separate copy with
  the reviewer, date, rationale and affected frames for any decision.
  Automated checks leave approval pending.
