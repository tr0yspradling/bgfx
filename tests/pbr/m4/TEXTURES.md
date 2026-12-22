# ASSET-03 · Material texture probes

M4-T04 adds offline texture preparation to the [mesh](MESH.md) and
[frame](TANGENTS.md) stages. The CPU tool inspects material inputs at
vertex UVs and a specified level of detail (LOD). It does not load a
runtime package, infer screen derivatives or render shadow maps.

## Run on Apple Silicon

Use the [mesh prerequisites](MESH.md#run-on-apple-silicon). Run from
the fork root with a verified source run and a fresh evidence ID.

```sh
python3 -B -m unittest discover -s tests/pbr/m4 -p 'test_texture*.py' -v
id=texture-local01
python3 -B tests/pbr/m4/run_textures.py "$id" --schema t01-mac05
python3 -B tests/pbr/m4/run_textures.py "$id" --verify
python3 -B tests/pbr/m4/mesh_input.py ".build/m4/$id/evidence/M4/fixtures/material.glb" --textures 0
```

The [runner](run_textures.py) uses the same arm64 Release objects and
executable across IDs. Keep the whole `.build/m4/<id>/evidence/M4/`
directory. It contains the original fixture bytes, source archive, tool
and codec hashes, inherited lighting receipts, request, unit logs,
`texture-cases.json` and `texture-probes.csv`. Verification checks the
frozen inputs, reruns the tool on every case and compares all observations
and the complete CSV. Use a new ID after changing the tool or test inputs.

## Inputs and preparation

The [adapter](mesh_input.py) resolves [source profile 1](README.md)
including sampler defaults, UV sets and materials. It embeds checked
relative and data URI images after the original views in a private GLB.
The tool only reads stdin. It checks and decodes every image, even an
unused one, before producing any scene output. A failed image reports
its source file, code and image index.

The source file and core JSON each have a 16 MiB limit. The combined
buffer and separate images, aligned core buffer, and sum of view sizes
are each limited to 64 MiB. Allow 8,192 pixels per axis and 16,777,216
source pixels in total. An image has at most three prepared views.
The limits on source bytes and pixels do not bound process memory to
64 MiB. Each prepared level stores four floats per texel.

The [decoder](../../../tools/pbr-assetc/image.cpp) uses the pinned bimg
sources for [LodePNG](https://github.com/bkaradzic/bimg/tree/8ac8ecf85671fb4923bf8e4ca53c1af38563298a/3rdparty/lodepng)
and [stb_image](https://github.com/bkaradzic/bimg/tree/8ac8ecf85671fb4923bf8e4ca53c1af38563298a/3rdparty/stb).
Pixels keep their stored row order, straight alpha and unsigned values
through 16 bits. Material roles determine transfer functions. Embedded
profiles, gamma and camera orientation do not change the samples.
Require the PNG end chunk at the end of the view. Check JPEG segment
lengths, nonempty scans, initial DC coverage and the final end marker.
Entropy decoding uses the bundled decoder's error handling. These
checks do not establish full bitstream conformance.

The [material stage](../../../tools/pbr-assetc/textures.cpp) shares
mip storage by image and role. UV set, wrap and filter state belong
to each binding. Apply the following rules before lighting.

- Decode base and emissive RGB once with the sRGB transfer function
  before filtering. Multiply linear base RGBA by its factor and vertex
  color. Missing vertex alpha is one. Keep emission separate.
- Read linear occlusion R, perceptual roughness G and metallic B.
  Report the indirect multiplier `1 + strength * (R - 1)`. Apply the
  roughness and metallic factors independently. The shading model
  owns the roughness floor.
- Center normal components in integer precision, then convert to signed
  floats. Scale X and Y, normalize and apply the prepared tangent frame.
  Reverse the entire result on double-sided back faces. A missing map
  leaves the normal unchanged. Count unusable sampled directions and
  fall back to the unperturbed normal.
- Opaque samples always survive. Compare combined mask alpha and
  cutoff at binary32 precision for color and depth-only evaluation.
  Equality survives. Omit back-face samples for single-sided materials.

## Sampling and checks

The [sampler](../../../tools/pbr-assetc/sampling.cpp) uses upper-left
UVs with texel centers at half-integers. It wraps individual taps using
repeat, mirrored repeat or clamp to edge independently on each axis.
LOD at or below zero uses magnification. Positive LOD uses the requested
minification filter. Support nearest and linear taps, with no mip,
nearest mip (ties round up) or linear interpolation between mips.
Clamp to the coarsest level. Automatic filtering selects linear
magnification and trilinear minification.

Halve dimensions by rounding down to at least one texel. Weight source
texels by footprint overlap, including partial areas on odd dimensions.
Average linear color and unassociated alpha separately. Average signed
normals before renormalizing each reduced texel. Treat a mean length
within one binary32 epsilon of zero as cancellation.

Inspect up to 256 vertices in instance and primitive order. The output
flags truncation and counts fallbacks among those probes. The
[independent checks](texture_checks.py) use analytical values from
[original images](texture_cases.py) and [sampler patterns](sampler_cases.py).
Each CSV row identifies a source, LOD, vertex, node, channel or decision,
reference, measurement, absolute error and tolerance. Require at most
`1e-6` component error and exact coverage, sidedness and fallback decisions.
The JSON retains the separate rejected inputs and expected failures
from swapping G and B and applying the color transfer twice.

Probe every texel of an eight-wide cutout through its four levels.
Color and shadow must keep 4/8, 2/4, 1/2 and finally 1/1 samples on
both faces. The final linear average equals 0.5. One binary decision
cannot preserve fractional coverage. No per-level alpha correction
is applied.
