# ASSET-01 · glTF and GLB source fixtures

This CPU reference defines source profile 1 for A01 and A02. Run it
before implementing or changing an offline compiler. It reads the
declared scene and encoded resources. It produces no runtime package,
decodes no mesh attributes or pixels and issues no rendering commands.
The reviewed library compatibility string still ends in `asset-0`.

## Run the checks

Run from the fork root with Python 3.10 or newer. The fixture suite
uses only the standard library and a temporary directory. The path
checks include creating a symbolic link.

```sh
python3 -B -m unittest discover -s tests/pbr/m4 -v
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
lookup bytes. Later checks cover element strides, recomputed bounds,
world transforms, texture decoding, prepared package compatibility
and upload rollback.
