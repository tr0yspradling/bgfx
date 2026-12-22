# ASSET-02 · Static triangle meshes and instances

M4-T02 checks A06 on the CPU. The [source adapter](mesh_input.py)
accepts the [ASSET-01 subset](README.md). The [C++ mesh stage](../../../tools/pbr-assetc/mesh.cpp)
validates and decodes local geometry. The [scene pass](../../../tools/pbr-assetc/scene.cpp)
retains a transform and a conservative world bound per instance.
Use the [tangent stage](TANGENTS.md) to prepare local frames and
inspect instance winding. The [texture stage](TEXTURES.md) adds pixel
decoding and material probes. Inspection emits diagnostic JSON.
Prepared packages and rendering are separate tasks.

## Run on Apple Silicon

From the fork root, use Xcode's native arm64 compiler, Python 3.10+
and the Python environment used for M2 and M3. Keep the pinned sibling
repositories and the verified ASSET-01 run with its lighting inputs.

```sh
python3 -B -m unittest discover -s tests/pbr/m4 -p 'test_schema*.py' -v
python3 -B -m unittest discover -s tests/pbr/m4 -p 'test_mesh*.py' -v

schema=t01-mac05
id=mesh-local01
python3 -B tests/pbr/m4/run_mesh.py "$id" --schema "$schema"
python3 -B tests/pbr/m4/run_mesh.py "$id" --verify
python3 -B tests/pbr/m4/mesh_input.py ".build/m4/$id/evidence/M4/fixtures/u16.glb" --scene 0
```

Substitute the local source run for `schema` and choose a fresh `id` for
each capture. The source-only test pattern remains independent of the
Mac toolchain. Full discovery also runs the native suite. The [builder](build_asset_macos.py)
checks the compiler, SDK, pins, headers, object hashes and executable
under a writer lock. It shares `.build/osx-arm64/obj/Release/pbr-assetc/`
and `.build/osx-arm64/bin/pbr-assetcRelease` across run IDs.

The [runner](run_mesh.py) replays the selected schema report in a
separate process and retains its digest and lighting receipts. It freezes
the test and tool inputs, records cases and read counts, then checks a
second decode and the complete unit log. Keep the entire
`.build/m4/<id>/evidence/M4/` directory, including `request.json`,
`sources.zip`, `fixtures/`, unit logs and `mesh-cases.json`.
Verification reads those files and requires the matching native tool.
It leaves the archived run untouched.

## Geometry and read order

The adapter checks the original containers, buffers, views, material
references and scene selection. It joins validated buffers at four-byte
boundaries in a private GLB, preserving all view numbers, lengths, relative
offsets and alignment. It passes only core declarations, effective material
indices and local bytes to the native process. Use the adapter for source
files. The internal `--mesh` stage expects that prechecked input on stdin.

1. Validate node references, parentage, local transforms, depth and world
   matrices. Validate every primitive and accessor layout, including
   unused accessor ranges. Check both component alignments and vertex
   alignment. Shared vertex views need an explicit stride. Index views
   use tightly packed unsigned bytes, shorts or 32-bit integers.
2. After proving the offset and element width fit, require
   `count - 1 <= (viewBytes - offset - width) / stride`. This avoids
   overflow and permits the last element to end at the final view byte.
3. Check every stored index against its primitive's vertex count and
   reject the width's reserved restart value. Synthesize consecutive
   indices for unindexed triangle lists. No vertex stream is decoded
   until all primitives pass this step.
4. Decode finite attributes. Compare declared extrema with observed
   stored values before normalization. Round floating-point declarations
   to binary32. Join primitive boxes in mesh space and transform all
   eight corners per instance. Publish the scene only on success.

`reads` counts encoded index and attribute **elements**. File loading,
hashing, view copies and generated indices do not enter these counters.
A rejected input returns a filename, code, location and explanation.
Inspection shows up to eight vertices and twelve indices per primitive,
with world positions and available normals from each instance's first
primitive. The processor retains the complete local streams.

## Independent expectations

The [fixture writer](mesh_cases.py) uses four points and the two triangles
`(2,0,1)` and `(2,1,3)`. The unindexed forms repeat those six corners.
The 44-byte records have a nonzero prefix, gaps filled with nonfinite
bit patterns, two normalized UV sets and RGBA bytes. The last record
ends immediately after the color. A second layout uses stride 252.
A separate fixture addresses vertex 65,536 with a 32-bit index.

The first instance maps a point to `(6+4z, -2+2x, 11+3y)`. The second
maps it to `(22+8z, -8+6x-8y, 8+12x+9y)`. Their shared local box runs
from `[-2,-1,1]` to `[2,2,3]`.

| Instance | Minimum | Maximum | Transformed +X normal |
| --- | --- | --- | --- |
| Node 1 | `[10,-6,8]` | `[18,2,17]` | `[0,1,0]` |
| Node 3 | `[30,-36,-25]` | `[46,12,50]` | `[0,9,8] / sqrt(145)` |

The [checks](mesh_checks.py) require exact integral observations,
topology and diagnostics. Fractional normalized attributes and normals
have a maximum absolute error of `1e-6`. The replay must reproduce every
observation. A poisoned position behind a bad final index distinguishes
early rejection from a failed attempt to decode the vertices.
