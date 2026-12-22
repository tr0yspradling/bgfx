"""Independent ASSET-03 analytical values, deliberate bad inputs and exact replay."""

from collections import Counter
import csv
from dataclasses import dataclass
import io
import json
import math

from asset_source import LIMITS, fingerprint
from mesh_input import process_textures
from run_schema import canonical, require
from sampler_cases import sampler_cases
from schema_cases import Case, encode
from texture_cases import COLORS, NORMALS, gray_jpeg, painted, png, rgb_jpeg, triangle


CSV = "texture-probes.csv"
TOLERANCE = 1e-6


@dataclass(frozen=True)
class Trial:
    kind: str
    case: Case
    expected: tuple = ()
    lod: float = 0
    files: tuple = ()


def decode(byte):
    # The two integer ranges straddle the sRGB breakpoint between bytes 10 and 11.
    return byte / (255*12.92) if byte <= 10 else ((byte/255 + 0.055) / 1.055)**2.4


def normal(v):
    return [x / math.hypot(*v) for x in v]


def surface(base, *, rough=1, metal=1, ao=1, light=(0, 0, 0), direction=(0, 0, 1),
            world=(0, 0, 1), keep=True, both=False, fallback=False):
    return dict(base_color=list(base), roughness=rough, metallic=metal, occlusion=ao,
                emissive=list(light), normal_ts=list(direction), normal_fallback=fallback,
                front=dict(normal=list(world), color=keep, shadow=keep),
                back=dict(normal=[-v for v in world], color=keep, shadow=keep) if both else None)


def reference(*, generated=False, opaque=False, strength=0.75):
    # List the three expected samples explicitly in vertex order. UV1
    # selects texels 2,0,3, rotating the generated basis to (+Y,-X,+Z).
    for sign in (1, -1):
        for i, (rgba, tint, rgb, signed) in enumerate((
                ((10, 128, 223, 127), (0.5, 0.5, 0.1875, 1), (255, 16, 200), (-63.5, 43.5, 245)),
                ((11, 64, 32, 255), (1, 0.375, 0.375, 0.5), (10, 128, 223), (25.5, 76.5, 205)),
                ((255, 16, 200, 128), (1, 0.5, 0.75, 1), (0, 240, 96), (64.5, -79.5, 179)))):
            base = [decode(rgba[k])*tint[k] for k in range(3)] + [rgba[3]*tint[3]/255]
            light = [decode(rgb[0])/2, decode(rgb[1]), decode(rgb[2])/4]
            x, y, z = normal(signed)
            world = [-sign*y, x, z] if generated else [sign*x, y, z]
            yield surface(base, rough=rgba[1]/510, metal=rgba[2]/1020, ao=1-strength*(255-rgba[0])/255,
                          light=light, direction=[x, y, z], world=world, keep=opaque or i != 0, both=not opaque)


def cutout_trials():
    # Probe every texel center in every mip. Each step halves the strip.
    # A single surviving texel cannot express 50% binary coverage.
    levels = ((0, 0, 0, 126, 129, 255, 255, 255), (0, 63, 192, 255), (31.5, 223.5), (127.5,))
    image = png([(255, 0, 0, a) for a in levels[0]], width=8)
    material = dict(alphaMode="MASK", doubleSided=True,
                    pbrMetallicRoughness=dict(baseColorTexture=dict(index=0)))
    for lod, alphas in enumerate(levels):
        for i, a in enumerate(alphas):
            uv = ((i+0.5)/len(alphas), 0.5)
            case = triangle(f"coverage-{lod}-{i}.glb", material=material, pictures=[image], colors=None,
                            uv0=[uv]*3, reflect=False, samplers=[dict(minFilter=9984, magFilter=9728)])
            yield Trial("coverage", case, (surface([1, 0, 0, a/255], keep=a >= 127.5, both=True),), lod)


def trials():
    expected = tuple(reference())
    embedded = triangle("material.gltf")
    yield Trial("material", embedded, expected)
    yield Trial("material", triangle("material.glb"), expected)
    external = json.loads(embedded.data)
    external["images"] = [dict(uri="base%20color.png"), dict(uri="normals.png", mimeType="image/png")]
    yield Trial("material", Case("relative.gltf", encode(external)), expected,
                files=(("base color.png", png(COLORS)), ("normals.png", png(NORMALS))))
    yield Trial("material", triangle("generated.glb", tangent=False), tuple(reference(generated=True)))
    material = painted()
    material.update(doubleSided=False, alphaMode="OPAQUE")
    yield Trial("material", triangle("opaque.gltf", material=material), tuple(reference(opaque=True)))
    for strength in (0, 1):
        material = painted()
        material["occlusionTexture"] = dict(index=0) if strength else dict(index=0, strength=0)
        yield Trial("material", triangle(f"ao-{strength}.glb", material=material), tuple(reference(strength=strength)))

    # A missing normal map leaves the unperturbed normal. VEC3 supplies alpha one.
    case = triangle("defaults.glb", material={}, pictures=[], uv0=None, uv1=None,
                    colors=[(0.125, 0.25, 0.5)]*3, tangent=False)
    yield Trial("defaults", case, (surface([0.125, 0.25, 0.5, 1]),)*6)
    base = dict(pbrMetallicRoughness=dict(baseColorTexture=dict(index=0)))
    case = triangle("gray.glb", material=base, pictures=[gray_jpeg()], colors=None)
    yield Trial("jpeg", case, (surface([decode(128)]*3 + [1]),)*6)

    for progressive in (False, True):
        name = "progressive.glb" if progressive else "rgb.gltf"
        case = triangle(name, material=base, pictures=[rgb_jpeg(progressive)], colors=None)
        yield Trial("jpeg", case, (surface([decode(160), decode(96), decode(176), 1]),)*6)
    yield from cutout_trials()

    # Distance samples at and just below the combined cutoff. Transparent red
    # still contributes half of the unassociated linear color.
    for alpha in (254, 255):
        pixels = [(255, 0, 0, 0), (0, 0, 255, alpha)]
        mat = dict(alphaMode="MASK", alphaCutoff=0.25, doubleSided=True,
                   pbrMetallicRoughness=dict(baseColorTexture=dict(index=0), baseColorFactor=[1, 1, 1, 0.5]))
        case = triangle(f"cutout-{alpha}.glb", material=mat, pictures=[png(pixels)], samplers=[], colors=None)
        row = surface([0.5, 0, 0.5, alpha/1020], keep=alpha == 255, both=True)
        yield Trial("mip", case, (row,)*6, 1)

    # A single image provides both signed normals and packed data.
    pixels = [(255, 255, 255, 0), (0, 0, 255, 100), (255, 255, 0, 200), (255, 0, 255, 255)]
    mat = dict(normalTexture=dict(index=0, texCoord=1), doubleSided=True,
               pbrMetallicRoughness=dict(metallicRoughnessTexture=dict(index=0)))
    case = triangle("normal-mip.glb", material=mat, pictures=[png(pixels)], tangent=False,
                    colors=None, samplers=[dict(minFilter=9985)])
    row = surface([1]*4, rough=0.5, metal=0.75, direction=normal([1, 0, 1]), world=normal([0, 1, 1]), both=True)
    yield Trial("mip", case, (row,)*6, 1)

    opposite = png([(255, 255, 0, 255), (0, 0, 255, 0)])
    case = triangle("fallback.glb", material=dict(normalTexture=dict(index=0)), pictures=[opposite],
                    colors=None, samplers=[])
    yield Trial("mip", case, (surface([1]*4, fallback=True),)*6, 1)

    # Signed texels near zero require subtracting the midpoint before rounding.
    for bits in (8, 16):
        mid = 1 << (bits-1)
        image = png([(mid, mid-1, mid+1, 0)], width=1, bits=bits)
        case = triangle(f"small-{bits}.glb", pictures=[image], material=dict(normalTexture=dict(index=0)),
                        colors=None)
        n = normal([1, -1, 3])
        yield Trial("precision", case, tuple(surface([1]*4, direction=n, world=[sign*n[0], n[1], n[2]])
                                             for sign in (1, -1) for _ in range(3)))
    alpha = 192 * 0.75 / 255
    mat = dict(alphaMode="MASK", alphaCutoff=alpha, pbrMetallicRoughness=dict(
        baseColorTexture=dict(index=0), baseColorFactor=[1, 1, 1, 0.75]))
    case = triangle("equal.glb", material=mat, colors=None, pictures=[png([(0, 0, 0, 192)], width=1)])
    yield Trial("precision", case, (surface([0, 0, 0, alpha]),)*6)

    for case, lod, fields in sampler_cases():
        yield Trial("sampler", case, (fields,), lod)

    for name, raw in (("truncated-png", png(COLORS)[:-12]), ("truncated-jpeg", gray_jpeg()[:-2]),
                      ("trailing-png", png(COLORS) + b"extra"), ("empty-scan", gray_jpeg()[:-3] + b"\xff\xd9")):
        yield Trial("reject", triangle(name + ".glb", pictures=[png(COLORS), raw], error=("image-decode", "/images/1")))

    # Isolate each intentional fault in real source bytes. Keep all other
    # inputs fixed and compare with the very same correct material oracle.
    material = painted()
    material["pbrMetallicRoughness"]["metallicRoughnessTexture"]["index"] = 2
    material["occlusionTexture"]["index"] = 2
    swapped = png([(r, b, g, a) for r, g, b, a in COLORS])
    twice = png([tuple(round(decode(c)*65535) for c in p[:3]) + (p[3]*257,) for p in COLORS], bits=16)
    for kind, color, data in (("swapped-gb", png(COLORS), swapped), ("double-decode", twice, png(COLORS))):
        case = triangle(kind + ".glb", material=material, pictures=[color, png(NORMALS), data])
        yield Trial(kind, case, expected)


def compare(field, actual, expected):
    if isinstance(expected, dict):
        require(isinstance(actual, dict) and expected.keys() == actual.keys(), "Changed face " + field)
        for key, target in expected.items():
            yield from compare(field + "." + key, actual[key], target)
    elif isinstance(expected, list):
        suffix = {"base_color": "rgba", "emissive": "rgb"}.get(field, "xyz")
        require(isinstance(actual, list) and len(actual) == len(expected) == len(suffix), "Changed vector " + field)
        for k, component in enumerate(suffix):
            yield from compare(field + "." + component, actual[k], expected[k])
    elif expected is None or type(expected) is bool:
        require(actual is expected, "Incorrect mask, culling or normal fallback " + field)
        value = "culled" if expected is None else int(expected)
        yield dict(field=field, expected=value, actual=value, error=0, tolerance=0)
    else:
        require(type(actual) in (int, float) and math.isfinite(actual), "Invalid component " + field)
        yield dict(field=field, expected=expected, actual=actual, error=abs(expected-actual), tolerance=TOLERANCE)


def score(trial, scene):
    probes = scene["probes"]
    require(scene["lod"] == trial.lod and scene["max_pixels"] == LIMITS["pixels"]
            and scene["max_probes"] == 256 and scene["truncated"] is False, "Wrong probe limits or LOD")
    require(len(probes) == (3 if trial.kind in ("sampler", "coverage") else 6), "Incomplete probe set")
    require(scene["normal_fallbacks"] == sum(p["normal_fallback"] for p in probes), "Wrong fallback count")
    rows = []
    for i, target in enumerate(trial.expected):
        probe = probes[i]
        node, vertex = divmod(i, 3)
        require([probe[key] for key in ("node", "vertex", "mesh", "primitive", "material")]
                == [node, vertex, 0, 0, 0], "Changed probe identity")
        for field, value in target.items():
            for r in compare(field, probe[field], value):
                rows.append(dict(source=trial.case.name, kind=trial.kind, lod=trial.lod,
                                 node=node, vertex=vertex, **r))
    return rows


def accept(rows):
    require(rows and all(row["error"] <= row["tolerance"] for row in rows), "Texture probe exceeds tolerance")


def check_control(kind, rows):
    failures = [row for row in rows if row["error"] > row["tolerance"]]
    try:
        accept(rows)
    except ValueError:
        pass
    else:
        raise ValueError("Incorrect texture passed " + kind)
    if kind == "swapped-gb":
        require(Counter(r["field"] for r in failures) == {"roughness": 6, "metallic": 6}, "Missed G/B swap")
    else:
        # Only non-endpoint RGB channels change. All alpha, data and normals must still pass.
        expected = {"base_color.r": 4, "base_color.g": 6, "base_color.b": 6,
                    "emissive.r": 2, "emissive.g": 6, "emissive.b": 6}
        require(Counter(r["field"] for r in failures) == expected, "Missed double color decode")
    return failures


def evaluate(fixtures):
    records, rows, controls, counts = {}, [], {}, Counter()
    cutout = [dict(lod=i, texels=0, color=0, shadow=0) for i in range(4)]
    for trial in trials():
        case, kind = trial.case, trial.kind
        files = {}
        for name, data in ((case.name, case.data), *trial.files):
            path = fixtures / name
            require(path == path.resolve() and path.read_bytes() == data, "Changed input " + name)
            files[name] = fingerprint(data)
        result = process_textures(fixtures / case.name, lod=trial.lod)
        records[case.name] = dict(inputs=files, kind=kind, lod=trial.lod, observed=result)
        counts[kind] += 1
        if case.error:
            error = result.get("error", {})
            require("scene" not in result and (error.get("code"), error.get("at")) == case.error
                    and error.get("source") == case.name, "Wrong diagnostic " + case.name)
            continue
        require("scene" in result and not result["warnings"], "Unexpected failure or warning " + case.name)
        samples = score(trial, result["scene"])
        if kind == "coverage":
            face = result["scene"]["probes"][0]["front"]
            level = cutout[trial.lod]
            level["texels"] += 1
            level["color"] += face["color"]
            level["shadow"] += face["shadow"]
        if kind in ("swapped-gb", "double-decode"):
            controls[kind] = check_control(kind, samples)
        else:
            accept(samples)
            rows.extend(samples)
    for level in cutout:
        width = 8 >> level["lod"]
        require(level["texels"] == width and level["shadow"] == level["color"] == max(1, width//2),
                "Incorrect cutout coverage")
        level["coverage"] = level["color"]/width
    require(counts == dict(material=7, defaults=1, jpeg=3, mip=4, sampler=54, reject=4, precision=3, coverage=15,
                           **{"swapped-gb": 1, "double-decode": 1}), "Incomplete texture cases")
    for equivalent in ("relative.gltf", "material.glb"):
        require(records["material.gltf"]["observed"] == records[equivalent]["observed"], "Container mismatch")
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    data = stream.getvalue().encode()
    return dict(cases=records, counts=dict(counts), controls=controls, cutout=cutout, csv=fingerprint(data),
                samples=len(rows), max_abs_error=max(row["error"] for row in rows)), data


def measure(folder):
    fixtures = folder / "fixtures"
    fixtures.mkdir()
    for trial in trials():
        trial.case.write(fixtures)
        for name, data in trial.files:
            with (fixtures / name).open("xb") as stream:
                stream.write(data)
    record, data = evaluate(fixtures)
    with (folder / CSV).open("xb") as stream:
        stream.write(data)
    return record


def verify_cases(folder, measurements):
    replay, data = evaluate(folder / "fixtures")
    require(canonical(replay) == canonical(measurements), "Changed texture observations")
    path = folder / CSV
    require(path == path.resolve() and path.read_bytes() == data, "Changed texture probes CSV")
