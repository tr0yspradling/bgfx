"""Hand-computed first-vertex ASSET-03 samples, shared by tests and evidence."""

from texture_cases import UV0, UV1, png, triangle


RED, GREEN, BLUE, WHITE = (255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), (255,)*4
SQUARE = png([RED, GREEN, BLUE, WHITE])
STRIP = png([RED, GREEN, BLUE, WHITE], width=4)
NEAREST, LINEAR = 9728, 9729
REPEAT, CLAMP, MIRROR = 10497, 33071, 33648


def sample(name, uv, sampler, lod, rgb, picture=SQUARE):
    material = dict(pbrMetallicRoughness=dict(baseColorTexture=dict(index=0)))
    case = triangle("sampler-" + name + ".glb", material=material, pictures=[picture],
                    samplers=[] if sampler is None else [sampler], colors=None,
                    uv0=(uv, *UV0[1:]), reflect=False)
    return case, lod, {"base_color": [*rgb, 1]}


def sampler_cases():
    # Top-left red, top-right green, bottom-left blue. At (3/8, 3/8)
    # the four bilinear weights in row order are 9, 3, 3, 1 over 16.
    for name, sampler, lod, rgb in (
        ("point", dict(magFilter=NEAREST, minFilter=LINEAR), -1, (1, 0, 0)),
        ("linear", dict(magFilter=LINEAR, minFilter=NEAREST), 0, (10/16, 1/4, 1/4)),
        ("implicit", None, 0, (10/16, 1/4, 1/4)),
    ):
        yield sample("mag-" + name, (3/8, 3/8), sampler, lod, rgb)

    # The strip becomes yellow/2 and pale blue at level 1 and gray at
    # level 2. U=5/16 is 3/4 along the first interval at level 0 and
    # 1/8 along it at level 1. Fractional LOD blends these linear colors.
    for name, mode, lod, rgb in (
        ("point", NEAREST, 1.25, (0, 1, 0)),
        ("linear", LINEAR, 1.25, (1/4, 3/4, 0)),
        ("point-before", 9984, 0.49, (0, 1, 0)),
        ("point-tie", 9984, 0.5, (1/2, 1/2, 0)),
        ("linear-nearest", 9985, 1.25, (1/2, 1/2, 1/8)),
        ("point-blend", 9986, 0.25, (1/8, 7/8, 0)),
        ("linear-blend", 9987, 0.25, (5/16, 11/16, 1/32)),
        ("point-blend-next", 9986, 1.25, (1/2, 1/2, 1/8)),
        ("linear-blend-next", 9987, 1.25, (1/2, 1/2, 7/32)),
        ("implicit", None, 1.25, (1/2, 1/2, 7/32)),
        ("omitted", None, 0.25, (5/16, 11/16, 1/32)),
        ("last", 9987, 5, (1/2, 1/2, 1/2)),
    ):
        sampler = None if name == "implicit" else dict(magFilter=NEAREST)
        if mode is not None:
            sampler["minFilter"] = mode
        yield sample("min-" + name, (5/16, 1/2), sampler, lod, rgb, STRIP)

    # Hold the other axis at its first texel center with a different
    # wrap mode. Entries give the weight of green (S) or blue (T).
    for axis in ("S", "T"):
        for name, mode, weights in (
            ("repeat", REPEAT, (0, 1/2, 1/2, 1, 3/4, 1/4)),
            ("clamp", CLAMP, (0, 0, 1, 1, 0, 1)),
            ("mirror", MIRROR, (1, 0, 1, 0, 0, 1)),
        ):
            other = REPEAT if mode == CLAMP else CLAMP
            sampler = dict(magFilter=LINEAR, wrapS=other, wrapT=other)
            sampler["wrap" + axis] = mode
            coords = (-3/4, 0, 1, 7/4, -1/8, 9/8)
            for index, (coord, w) in enumerate(zip(coords, weights, strict=True)):
                uv = (coord, 1/4) if axis == "S" else (1/4, coord)
                rgb = (1-w, w, 0) if axis == "S" else (1-w, 0, w)
                yield sample(f"{axis}-{name}-{index}", uv, sampler, 0, rgb)
    yield sample("default-wrap", (1, 0), None, 0, (1/2, 1/2, 1/2))

    # A five-wide row reduces to two footprints of 2.5 texels each.
    # Both include half of the green center. The right footprint is blue otherwise.
    odd = png([RED, RED, GREEN, BLUE, BLUE], width=5)
    yield sample("odd", (3/4, 1/2), dict(minFilter=9984), 1, (0, 1/5, 4/5), odd)

    # The same image and color role must still honor distinct UV sets and filters.
    material = dict(pbrMetallicRoughness=dict(baseColorTexture=dict(index=0)),
                    emissiveTexture=dict(index=1, texCoord=1), emissiveFactor=[1, 1, 1])
    case = triangle("sampler-shared.gltf", material=material, pictures=[SQUARE], colors=None,
                    uv0=((3/8, 3/8), *UV0[1:]), uv1=((3/4, 1/2), *UV1[1:]), reflect=False,
                    samplers=[dict(magFilter=NEAREST), dict(magFilter=LINEAR)],
                    textures=[dict(source=0, sampler=i) for i in (0, 1)])
    yield case, 0, {"base_color": [1, 0, 0, 1], "emissive": [1/2, 1, 1/2]}
