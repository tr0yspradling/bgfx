"""LIGHT-01 source scenes and independent perpendicular receiver measurements."""

import csv
import math
import struct

from schema_cases import binary_document, document, encode, glb

KHR = "KHR_lights_punctual"
ORIGINS = ("gltf", "glb", "hand")
METER, COUNTS = 21, 22
TOLERANCE = .01


def source(ext, overflow=None):
    doc, payload = binary_document() if ext == "glb" else (document(), None)
    lights = [dict(type="directional", intensity=40),
              dict(type="point", intensity=100),
              dict(type="spot", intensity=100, spot=dict(innerConeAngle=math.acos(.8),
                                                         outerConeAngle=math.acos(.6))),
              dict(type="point", intensity=64, range=4, color=[1, .5, .25]),
              dict(type="spot", intensity=250, range=10, color=[.5, .25, 1],
                   spot=dict(innerConeAngle=.02, outerConeAngle=.05)),
              dict(type="point")]
    doc.update(extensionsUsed=[KHR], extensions={KHR: dict(lights=lights)})
    if payload:
        doc["extensionsRequired"] = [KHR]
    # Parent translation and scale move the two 100 cd children to the origin.
    doc["nodes"].append(dict(translation=[0, 0, 4], scale=[2, 3, 4], children=[3, 4]))
    doc["scenes"][0]["nodes"] = [0, 2, 1, 5, 6, 7, 8, 9, 10]
    for i in [0, 1, 2, 3, 4, 5, 5, 5, 5]:
        doc["nodes"].append(dict(extensions={KHR: dict(light=i)}))
    for i in (3, 4):
        doc["nodes"][i]["translation"] = [0, 0, -1]
    # The transformed -Z axis points toward the origin from (3,0,4).
    doc["nodes"][6].update(translation=[3, 0, 4], scale=[2, 3, 4],
                           rotation=[0, math.sqrt(.1), 0, math.sqrt(.9)])
    if overflow is not None:
        doc["scenes"][0]["nodes"].append(len(doc["nodes"]))
        doc["nodes"].append(dict(extensions={KHR: dict(light=overflow)}))
    return glb(doc, payload) if payload else encode(doc)


def cases():
    rows = []

    def add(name, first, expected, *, count=1, point=(0, 0, -1), normal=(0, 0, 1),
            mode=METER, pipeline=0, physical=None):
        if isinstance(expected, (float, int)):
            expected = (expected,)*3
        rows.append(dict(name=name, first=first, count=count, position=point, normal=normal,
                         mode=mode, pipeline=pipeline, expected=expected, physical=physical))

    for i, kind in ((1, "point"), (2, "spot")):
        for d, lux in ((1, 100), (2, 25), (4, 6.25)):
            add(f"{kind}-{d}m", i, lux, point=(0, 0, -d))
    add("sun-near", 0, 40)
    add("sun-far", 0, 40, point=(3, 0, -16))
    add("inclined", 1, 60, normal=(.8, 0, .6))
    add("geometric-back", 1, 0, point=(.8, 0, .6), normal=(-.96, 0, .28))
    add("shading-back", 1, 0, point=(.8, 0, -.6), normal=(.96, 0, .28))
    add("range-half", 3, (14.0625, 7.03125, 3.515625), point=(0, 0, -2))
    add("range-end", 3, 0, point=(0, 0, -4))
    add("range-beyond", 3, 0, point=(0, 0, -5))
    # At five meters, the 250 cd spot supplies 10 lux before the 15/16
    # taper squared, a 4/5 incidence cosine and the linear color multiplier.
    add("rotated-spot", 4, (3.515625, 1.7578125, 7.03125), point=(0, 0, 0))
    # Hold the receiver perpendicular at 2 m. Interpolate in cosine space.
    for label, z, fraction in (
            ("axis", 1, 1), ("inside", .9, 1), ("inner", .8, 1),
            ("01", .799, .99992525), ("02", .775, .95703125), ("03", .75, .84375),
            ("04", .725, .68359375), ("05", .7, .5), ("06", .675, .31640625),
            ("07", .65, .15625), ("08", .625, .04296875), ("09", .601, .00007475),
            ("outer", .6, 0), ("outside", .599, 0), ("wide", .5, 0)):
        x = math.sqrt(1-z*z)
        add("cone-" + label, 2, 25*fraction, point=(2*x, 0, -2*z), normal=(-x, 0, z))
    add("center", 1, 0, point=(0, 0, 0))
    add("center-count", 1, (1, 0, 1), point=(0, 0, 0), mode=COUNTS)
    add("guard-5mm", 1, 1e6, point=(0, 0, -.005), physical=4e6)
    add("guard-count", 1, (0, 1, 1), point=(0, 0, -.005), mode=COUNTS)
    add("guard-10mm", 1, 1e6, point=(0, 0, -.01), physical=1e6)
    add("guard-20mm", 1, 250000, point=(0, 0, -.02), physical=250000)
    add("no-direct", 0, 0, count=0)
    # The rotated spot misses this receiver. Four nodes instance a 1 cd light.
    full = tuple(244 + color*64*(255/256)**2 for color in (1, .5, .25))
    add("capacity", 0, full, count=9)
    add("capacity-count", 0, (0, 0, 8), count=9, mode=COUNTS)
    add("last-slot", 8, 1)
    # Check the actual material response in the cone, independently of the
    # meter mode. At z=0.7 the spot should give half the point response.
    for i, kind in ((1, "point"), (2, "spot")):
        add("oblique-" + kind, i, None, mode=1, point=(math.sqrt(.51), 0, -.7))
        add("edge-" + kind, i, None, mode=1, point=(.8, 0, -.6))
    for mode, name in ((1, "direct"), (2, "diffuse"), (9, "single"), (10, "multiple")):
        add(name + "-sun", 0, None, mode=mode)
        add(name + "-point", 1, None, mode=mode)
        add(name + "-spot", 2, None, mode=mode, point=(0, 0, -2))
        add(name + "-all", 0, None, mode=mode, count=9)
    add("sky-meter", 0, full, count=9, pipeline=1)
    add("sky-no-direct", 0, 0, count=0, pipeline=1)
    add("sky-direct", 0, None, count=9, mode=1, pipeline=1)
    add("sky-only", 0, None, count=0, mode=0, pipeline=1)
    add("sky-isolated", 0, None, count=9, mode=11, pipeline=1)
    add("sky-combined", 0, None, count=9, mode=0, pipeline=1)
    add("legacy-direct", 0, None, mode=1, pipeline=2)
    add("legacy-sky", 0, None, mode=11, pipeline=3)
    return rows


def encode_probes(rows):
    return b"".join(struct.pack("<4I6f", r["first"], r["count"], r["mode"], r["pipeline"],
                                *r["position"], *r["normal"]) for r in rows)


def assess(path, rows, samples):
    """Score linear measurements. Bind outgoing radiance to the legacy sun response."""
    if len(samples) != len(rows)*3 or not all(math.isfinite(x) for pixel in samples for x in pixel):
        raise ValueError("Incomplete or nonfinite measurements")
    worst = 0
    reference = {r["name"]: r["expected"] for r in rows}
    records = []
    for source_index, origin in enumerate(ORIGINS):
        measured = {r["name"]: samples[3*i+source_index] for i, r in enumerate(rows)}
        expected = reference.copy()
        for term in ("direct", "diffuse", "single", "multiple"):
            sun = measured[term + "-sun"]
            if min(sun) <= 0:
                raise ValueError("Missing sun lobe " + term)
            for label, lux in (("point", "point-1m"), ("spot", "spot-2m"), ("all", "capacity")):
                expected[term+"-"+label] = [a*b/40 for a, b in zip(sun, reference[lux], strict=True)]
        expected["direct-sun"] = measured["legacy-direct"]
        if min(measured["oblique-point"] + measured["edge-point"]) <= 0:
            raise ValueError("Missing oblique point response")
        expected["oblique-spot"] = [v/2 for v in measured["oblique-point"]]
        expected["edge-spot"] = [0, 0, 0]
        expected["sky-direct"] = measured["direct-all"]
        expected["sky-only"] = expected["sky-isolated"] = measured["legacy-sky"]
        if min(measured["legacy-sky"]) <= 0:
            raise ValueError("Missing environment")
        expected["sky-combined"] = [a+b for a, b in zip(measured["legacy-sky"], measured["direct-all"], strict=True)]
        cone = [value for key, value in measured.items() if key.startswith("cone-")]
        for channel in zip(*cone, strict=True):
            if any(b > a + 1e-5 for a, b in zip(channel, channel[1:])) or any(
                    b >= a for a, b in zip(channel[2:12], channel[3:13], strict=True)):
                raise ValueError("Nonmonotone spot transition")
        for i, r in enumerate(rows):
            name = r["name"]
            actual = measured[name]
            unit = {METER: "lux", COUNTS: "count"}.get(r["mode"], "linear-radiance")
            light = r["first"] if r["count"] == 1 else None
            cd = {1: 100, 2: 100, 3: 64, 4: 250, 8: 1}.get(light)
            center = (3, 0, 4) if light == 4 else (0, 0, 0)
            distance = math.dist(center, r["position"]) if cd else None
            cosine = -r["position"][2]/distance if light == 2 else 1 if light == 4 else None
            for channel, a in enumerate(actual):
                control = samples[3*i+2][channel]
                if not math.isclose(a, control, rel_tol=1e-5, abs_tol=1e-5):
                    raise ValueError(f"{origin} {name} differs from hand control: {a} vs {control}")
                target = expected[name]
                b = target[channel] if target is not None else None
                error = abs(a-b) if b is not None else None
                if b is not None:
                    if unit == "lux" and b:
                        worst = max(worst, error/b)
                    limit = 0 if unit == "count" else (TOLERANCE*abs(b) if unit == "lux" and b else 1e-5*max(1, abs(b)))
                    if error > limit:
                        raise ValueError(f"{origin} {name} channel {channel}: {a} vs {b}, limit {limit}")
                physical = r["physical"]
                records.append([origin, name, "RGB"[channel], r["count"], cd, distance, cosine, unit,
                                b, a, error, error/abs(b) if b else None,
                                physical, a/physical-1 if physical else None])
    with path.open("x", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["source", "receiver", "channel", "lights", "intensity_cd", "distance_m",
                         "spot_cosine", "unit", "expected", "measured", "absolute_error",
                         "relative_error", "unguarded_lux", "guard_relative_bias"])
        writer.writerows(records)
    return dict(receivers=len(rows), measurements=len(records), max_relative_lux_error=worst)
