# ASSET-02 · Tangent frames and winding

M4-T03 extends the [static mesh stage](MESH.md) in the same CPU tool.
Pass a tangent-space direction to inspect prepared frames. Omitting
`--tangents` keeps the original mesh inspection unchanged.

## Run on Apple Silicon

Use the [mesh prerequisites](MESH.md#run-on-apple-silicon) in the fork
root. Supply a verified source run and a fresh evidence ID.

```sh
python3 -B -m unittest discover -s tests/pbr/m4 -p 'test_tangent*.py' -v
id=tangent-local01
python3 -B tests/pbr/m4/run_tangents.py "$id" --schema t01-mac05
python3 -B tests/pbr/m4/run_tangents.py "$id" --verify
python3 -B tests/pbr/m4/mesh_input.py ".build/m4/$id/evidence/M4/fixtures/generated-v.glb" --tangents 2 3 6
```

Keep the entire `.build/m4/<id>/evidence/M4/` directory. The
[runner](run_tangents.py) records the tool, dependency revisions,
lighting receipts, source archive, fixture bytes, diagnostics, measured
frames and unit results in or alongside `tangent-cases.json`. The
`tangent-errors.csv` file contains one measurement per successful panel
corner, instance and face orientation. The deliberate sign inversion
is recorded separately in the JSON. Verification needs the same source
files and tool. It repeats the native observations and compares the
complete CSV byte for byte.

## Offline preparation

The [adapter](mesh_input.py) retains each material's sidedness and
chosen normal texture coordinate set after source validation. It uses
a placeholder binding in the private GLB. No pixels are decoded.
The [frame pass](../../../tools/pbr-assetc/tangents.cpp) checks every
triangle after the mesh stage validates all streams and indices.

* Reject zero-area geometry. If normals are absent, discard supplied
  tangents and split shared vertices at changes in flat face normal.
* Keep authored tangents with squared length within `1e-4` of one,
  absolute normal dot product at most `1e-4` and a uniform sign of +1
  or −1 per triangle. Preserve the original four components. Reject
  mixed signs within one triangle because [glTF §3.7.2.1](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html#meshes)
  leaves that tangent space undefined.
* For a normal-mapped primitive missing tangents, check each selected
  UV triangle for finite, nonzero orientation stable in binary32.
  Normalize a working copy of the normals. Use the bundled
  [meshoptimizer generator](../../../3rdparty/meshoptimizer/src/meshoptimizer.h)
  with `meshopt_TangentCompatible | meshopt_TangentZeroFallback`.
  Reject unusable output, including a zero fallback.
* Group corners by source index and all generated components. Copy
  every stream through the same remap, preserving triangle order.
  The complete scene can have at most 1,048,576 prepared vertices.
  A primitive without a normal map needs no generated tangents.

The sign of the composed world determinant selects CCW or CW front
faces. Local triangle indices stay shared. Transform the normal by
inverse transpose, project the transformed tangent onto the normal
plane and multiply its local sign by the determinant sign. The
bitangent is this signed cross product of normal and tangent.

The diagnostic samples up to eight vertices of the first primitive
per instance. If a projected tangent retains at most 32 times binary64
epsilon of its transformed length, report `world-tangent` at the node
before emitting any scene data. The tool maps the normalized probe
through the world frame.
For a double-sided material it also reports the fully reversed back
direction. This checks CPU orientation before texture sampling or
rasterization.

## Independent expectations

The [panels](tangent_cases.py) meet on a vertical edge. UV set zero
reverses the X tangent. Set one holds the tangent along Y and flips
only the sign. The authored case uses a distinct 3:4 diagonal.
The [reference](tangent_checks.py) uses the following transformed
panel axes. Normalize each column independently.

| Node | X | Y | Normal | Winding |
| --- | --- | --- | --- | --- |
| 0 | (1,0,0) | (0,1,0) | (0,0,1) | CCW |
| 2 | (−6,0,16)/5 | (0,3,0) | (8,0,3) | CW |
| 4 | (−6,0,16)/5 | (0,−3,0) | (8,0,3) | CCW |

For the authored diagonal, scale 3 and 4 by the original column
lengths before combining the unit axes. Rotate this direction by a
quarter turn in the panel to get its perpendicular, then reverse
that perpendicular on the right patch. Test the signed direction
`(2,3,6)/7` on both sides of every triangle. Require unit length
and orthogonality within `1e-6`, correct signs and winding, and
at most 1° of angular error for **each** sample. Inverting all
three authored signs on the right changes its expected direction
by `2 asin(3/7)`, about 50.75°. Both the sign and angular gates
must detect that error while the left patch stays within bounds.
