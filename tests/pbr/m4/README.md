# ASSET-01 · glTF and GLB source fixtures

This CPU reference defines source profile 1 for A01 and A02. Run it
before implementing or changing an offline compiler. It reads the
declared scene and encoded resources. It produces no runtime package,
decodes no mesh attributes or pixels and issues no rendering commands.
The source study used `asset-0`. The [scene loader](#load-a-prepared-scene)
uses interface 8 and accepts scene schemas 1 and 2.

## Run the checks

Run from the fork root with Python 3.10 or newer. The fixture suite
uses only the standard library and a temporary directory. The path
checks include creating a symbolic link.

```sh
python3 -B -m unittest discover -s tests/pbr/m4 -p 'test_schema*.py' -v
```

The Apple Silicon evidence runner also needs the native M2/M3 Python
environment with NumPy, the pinned sibling repositories, Xcode tools
and a completed [two-sky material study](../m3/README.md#two-sky-material-study).
Set `study` to the existing full study run ID. Keep its source archives,
bake manifest, studio and outdoor packages, reflectance and basis
reports, and the measured table. The runner reads those inputs in place.
Use a fresh evidence ID for each capture.

```sh
study=environment-local01-study
id=source-local01
python3 -B tests/pbr/m4/run_schema.py "$id" --study "$study"
python3 -B tests/pbr/m4/run_schema.py "$id" --verify
```

The [runner](run_schema.py) writes `.build/m4/<id>/evidence/M4/`.
`request.json` freezes the scope, limits, environment, Git revisions
and source inventory before evaluation. `schema-cases.json` records
the results, input hashes, observations, diagnostics, unit log hashes
and lighting receipts. `fixtures/` contains the actual inputs.
`--verify` checks the request, source archive against the checkout,
unit results and lighting records, then re-reads the fixtures and
compares the report exactly. It leaves the run intact. Preserve failed
runs and use a new ID after a source change.

## What must agree

[The generator](schema_cases.py) writes an asymmetric triangle with
three UVs, three unsigned short indices and a 2 × 2 RGBA swatch. Its
double-sided masked material uses a cutoff of 0.5, metallic factor
0.125 and roughness 0.375. The hand-specified reference pins the
declared local bounds from `[-2, -1, 1]` to `[1, 2, 1]`, the exact
geometry views and the image bytes. All inputs are original fork
fixtures with fixed values and no random seed.

- `embedded.gltf` has separate buffer and PNG data URIs. `packed.glb`
  has one BIN with geometry followed by a PNG view at byte 68. Two
  trailing padding bytes fall outside the declared 154-byte buffer.
- Seven representations must agree, including relative files, JSON-only
  GLB, explicit defaults, an aligned unknown tail chunk and an optional
  extension with a valid core fallback. Ignored optional extensions
  appear by name in `warnings`.
- Changing the image, UVs, alpha mode, position with its bounds or
  roughness must change the corresponding source record.
- Each invalid input must give a source filename, stable error code,
  location and explanation without a partial scene. Examples include
  `required-extension` at `/extensionsRequired/0`, `missing-buffer` at
  `/buffers/0/uri` and `material-mode` at `/materials/0/alphaMode`.
  A container diagnostic can instead name `header.length` or `chunks[1]`.

## Source profile 1

The [source reader](asset_schema.py) applies a subset of the
[Khronos glTF 2.0 specification](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html).
Use `inspect_asset(path, scene=None)` to obtain either `scene` and
`warnings` or one `error`. It checks references in the supported
declarations, including unused ones. Select a scene explicitly, use
the asset's default or supply one unambiguous scene. The result keeps
node references and raw transforms, mesh primitives, accessor
declarations and hashes of their entire views, material factors,
texture roles and indices, sampler choices, image dimensions and
image hashes. Source packaging,
names and extras do not enter the comparison. Equivalent geometry
with a different interleaving can have different view hashes.

Validate explicit references against the declared arrays first.
An omitted sampler shares a repeat-wrapped default with automatic
filtering. A primitive without a material gets the core defaults.
An explicit `alphaCutoff` requires an explicit `alphaMode`. Only
`MASK` retains the cutoff in the result.

| Input | Source checks |
| --- | --- |
| Containers | UTF-8 JSON with unique keys and finite numbers. GLB v2 requires aligned chunks, JSON first with space padding and an optional BIN second with up to three zero pad bytes. |
| Resources | Relative files resolved within the containing directory or base64 data URIs. Buffer types are `application/octet-stream` and `application/gltf-buffer`. Images are PNG or JPEG. A view image must specify its MIME type. |
| Geometry | Static triangles, float VEC3 positions with local bounds, optional indices, normals, tangents, UV sets 0 and 1 and vertex color 0. References and view ranges must fit. |
| Materials | Core metallic-roughness, `OPAQUE` or `MASK`, double-sided state and the five core texture roles. A referenced UV set must exist. Reject blending and unknown mode tokens. |
| Extensions | No required extensions in this profile. Reject missing core fallbacks, sparse accessors, animation, skins and morph targets. |

The [reader limits](asset_source.py) apply per input. Allow 16 MiB
for the source file, 64 MiB total for buffers and separately stored
images, 16,777,216 total declared pixels, 8,192 pixels per axis,
65,536 entries per collection or GLB chunks, 1,048,576 elements per
accessor and 64 levels of JSON nesting from the root. Image views
share the buffer byte budget. These are fixture limits.

The [lighting check](run_schema.py) verifies the revision-6 study,
material and environment versions, both baked indices and the matched
lookup bytes. Later checks cover [mesh data](MESH.md), [tangent
frames](TANGENTS.md), [material textures](TEXTURES.md) and scene loading.

## Load a prepared scene

On Apple Silicon, use the pinned siblings and Xcode tools. Run the
[offline packer](../../../tools/pbr-assetc/asset_pack.py) from the
fork root with a supported glTF or GLB and a new output directory.
Select the scene with `--scene INDEX` if needed.

```sh
python3 -B tools/pbr-assetc/asset_pack.py room.glb prepared-room
```

The tool writes `scene.bin` and a separate build record in `manifest.json`.
Use the matching compiler and runtime. Schema 1 stores little-endian
vertices, 32-bit indices, primitives, instances, materials, texture
views, mip layouts and linear RGBA32F texels. It supports static
triangles, up to 256 texture views and a 256 MiB package.

Read the whole binary into memory. On the bgfx API thread between
frames, pass its bytes to the [public API](../../../include/bgfx/pbr.h).

```cpp
namespace pbr = bgfx::pbr;
pbr::AssetRef scene{};
pbr::AssetInfo info{};
if (pbr::loadAsset(context, {data, byteCount}, scene) == pbr::ValidationStatus::Ok)
{
    if (pbr::inspectAsset(context, scene, info) == pbr::ValidationStatus::Ok)
    {
        // Use the borrowed handles, instance transforms and material records.
    }
    // Between frames, after the last draw using this scene.
    (void)pbr::destroyAsset(context, scene);
}
```

`data` is a pointer to immutable bytes and `byteCount` is their 32-bit
length. The loader copies the upload data before it returns. The host
advances frames. Each context owns up to eight scenes. Only use the
borrowed records and handles while the scene and context are live.
Bind each primitive's vertex range with its matching index range.
Indices start at zero within that vertex range. Materials refer to
texture views by index. A missing map uses `UINT32_MAX`.

### Replay on Metal

Use a fresh evidence ID and the name of the built-in GPU. The runner
reuses the normal Release tool and library. It needs an active display.

```sh
python3 -B tests/pbr/m4/run_scene.py scene-local01 --device "Apple M3 Max"
```

The [runner](run_scene.py) compares plain and painted fixtures from
both containers. The [CPU check](scene.cpp) compares the eight upload
copies with the prepared painted scene. The [Metal check](scene_macos.mm)
loads the identical GLB-derived bytes, checks the buffers, two instances
and five map bindings, and reads all six texture levels back. After
unload, the eleven resource counters must match their starting values.
Keep `.build/m4/<id>/evidence/M4/load-scene.json` with its sources,
packages and logs. This measures resource loading. Rendering the
furnished scene belongs to a later task.

## Punctual lights

The [packer](../../../tools/pbr-assetc/asset_pack.py) accepts optional
and required [KHR_lights_punctual](https://github.com/KhronosGroup/glTF/blob/main/extensions/2.0/Khronos/KHR_lights_punctual/README.md)
on the original static triangle profile. It visits the selected scene in
node order. Each reference creates a world-space instance. Directional
and spot sources emit along normalized transformed −Z. Keep intensity,
range and spot half angles independent of node scale. A spot requires
a `spot` object, with defaults 0 and π/4 radians. The profile requires
finite normal float32 values or zero for the light fields, a positive
authored range and distinct float32 cone cosines.

Scenes without lights retain their schema 1 bytes. Schema 2 appends a
required ninth section. Each 56-byte little-endian record stores a
32-bit type (directional 0, point 1, spot 2), followed by thirteen floats
for position, emission direction, linear RGB, intensity, range and the
two half angles. `inspectAsset` exposes these as `lights` and `lightCount`.
Lights use the same lifetime as the borrowed mesh records.

Compile the surface stages with `PBR_GEOMETRY=1` and `PBR_PUNCTUAL=1`.
Add `PBR_ENVIRONMENT=2` for the environment variant. Select
`LightVariant::Punctual` on both preflight and configuration. Preflight
before creating shaders. The extra draw uniform is `u_pbrLocal[24]`.
After preparing the frame, supply the complete direct list once.

```cpp
// With a configured punctual program and a live AssetInfo scene.
bgfx::pbr::Lighting frame;
frame.environment.handle = sky; // Omit for the direct-only program.
auto status = bgfx::pbr::setLighting(context, frame, scene.lights, scene.lightCount);
// Submit lit surfaces only when status is ValidationStatus::Ok.
```

The list replaces the frame's directional fields. Zero entries give
zero direct light. The host can pass its own list or a subset. Both
preparation and submission reject more than one directional source or
eight combined point and spot instances. The packer reports the node
and limit. A runtime `LightLimit` leaves the frame available for a
corrected list. The original directional programs and calls still work.

The [surface shader](../../../shaders/pbr/fs_surface.sc) multiplies
linear color by lux for a directional source and by candela divided
by squared distance in meters for local sources. An optional range
applies a squared quartic window. Spots use cubic smoothstep between
the outer and inner cosines. The material receives the projected
illuminance once. `Illuminance` reads unscaled direct RGB lux.
`LightDiagnostics` reports skipped centers, guarded samples and local
count in RGB. At zero distance the contribution is zero. Only the
inverse-square denominator uses a 1 cm floor, giving 25% of ideal
illuminance at 5 mm. Use a float target for large meter values.

### Replay LIGHT-01

On Apple Silicon with the native M2/M3 Python environment, use a new
run ID, the accepted source study ID and the active Metal device.

```sh
python3 -B tests/pbr/m4/run_lights.py lights-local01 --schema source-local01 --device "Apple M3 Max"
```

The [runner](run_lights.py) rechecks the study fixtures and lighting
receipts and uses the ordinary Release tool and library. It builds two
equivalent scenes with [original, fixed inputs](light_cases.py). The
[Metal probe](lights_macos.mm) compares each to hand-authored controls
on a perpendicular or tilted receiver. It checks the meter, direct
lobes, studio lighting, cone edges, distance guard and full list.
Both container types also exercise each overflow. Keep
`.build/m4/<id>/evidence/M4/light-units.csv`, the JSON report, raw
RGBA32F reads and source archive together. Blank targets identify
reference radiance readings used to score other rows. The diagnostic
and radiance measurements use the same surface program.
