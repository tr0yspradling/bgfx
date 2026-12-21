"""Independent ASSET-02 frame and tilted-normal oracle for the two joined triangles."""

import csv
import io
import math

from asset_source import fingerprint
from mesh_input import process_tangents
from run_schema import canonical, require
from tangent_cases import invalid, panel, panels, source


TILT = (2, 3, 6)  # length 7
LIMIT = 1.0
EPSILON = 1e-6
CSV = "tangent-errors.csv"


def prepare(path):
    return process_tangents(path, probe=TILT)


def scaled(v, a):
    return [a*x for x in v]


def combine(u, a, v, b):
    return [a*x + b*y for x, y in zip(u, v, strict=True)]


def dot(u, v):
    return sum(x*y for x, y in zip(u, v, strict=True))


def cross(a, b):
    return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]


def unit(v):
    return scaled(v, 1 / math.hypot(*v))


def angle(u, v):
    # atan2 remains sensitive to errors below the precision of acos(dot).
    return math.degrees(math.atan2(math.hypot(*cross(u, v)), dot(u, v)))


def reference(kind, node, side):
    # X and Y are the mapped panel edges. At nodes 2 and 4, the first
    # edge maps to (-6,0,16)/5 and the second to (0,+/-3,0).
    if node == 0:
        x, y, n = [1, 0, 0], [0, 1, 0], [0, 0, 1]
        sx, sy = 1, 1
    else:
        x, y, n = unit([-3, 0, 8]), [0, 1 if node == 2 else -1, 0], unit([8, 0, 3])
        sx, sy = 2 * math.sqrt(73) / 5, 3
    if kind == "authored":
        # The authored tangent is a 3:4 diagonal. Its perpendicular in
        # these orthonormal patch axes has coefficients (-4 sy, 3 sx).
        t = unit(combine(x, 3*sx, y, 4*sy))
        b = scaled(unit(combine(x, -4*sy, y, 3*sx)), side)
    elif kind == "generated-u":
        t, b = scaled(x, side), y
    else:
        t, b = y, scaled(x, -side)
    return t, b, n


def score(kind, scene):
    """Score all corners using the measured frame and independently oriented patch axes."""
    mesh, = scene["meshes"]
    p, = mesh["primitives"]
    require(p.get("double_sided") is True and p["vertex_count"] == 6 and
            sorted(p["indices"]) == list(range(6)), "Missing double-sided split panel")
    require([item["node"] for item in scene["instances"]] == [0, 2, 4], "Incomplete instance coverage")
    rows = []
    for item in scene["instances"]:
        node = item["node"]
        parity = -1 if node == 2 else 1
        require(item["front_face"] == ("cw" if parity < 0 else "ccw"), "Incorrect world winding")
        for face, side in enumerate((1, -1)):
            corners = p["indices"][3*face:3*face+3]
            a, b, c = (item["positions"][i] for i in corners)
            geometric = unit(cross(combine(b, 1, a, -1), combine(c, 1, a, -1)))
            rt, rb, rn = reference(kind, node, side)
            require(dot(geometric, rn) * parity > 1-EPSILON, "Index order changed or reflection applied twice")
            expected = scaled(combine(combine(rt, 2, rb, 3), 1, rn, 6), 1/7)
            for corner, i in enumerate(corners):
                frame, n = item["frames"][i], item["normals"][i]
                t, bit = frame["tangent"], frame["bitangent"]
                local = p["attributes"]["TANGENT"][i][3]
                sign = frame["sign"]
                ortho = max(abs(dot(t, n)), abs(dot(t, bit)), abs(dot(bit, n)))
                require(ortho <= EPSILON and all(abs(math.hypot(*v)-1) <= EPSILON for v in (t, bit, n)),
                        "Frame is not orthonormal")
                require(sign == parity*local and abs(dot(cross(n, t), bit)-sign) <= EPSILON,
                        "Inconsistent handedness")
                for facing, direction in (("front", 1), ("back", -1)):
                    actual = frame[facing]
                    require(abs(math.hypot(*actual)-1) <= EPSILON, "Invalid tilted normal")
                    degrees = angle(actual, scaled(expected, direction))
                    rows.append(dict(node=node, winding=item["front_face"], patch="left" if side > 0 else "right",
                                     corner=corner, facing=facing, local_sign=local, world_sign=sign,
                                     expected_sign=parity*side, max_abs_dot=ortho, error_degrees=degrees))
    return rows


def accept(rows):
    require(len(rows) == 36, "Missing corner or face measurements")
    require(all(row["world_sign"] == row["expected_sign"] for row in rows), "Incorrect handedness")
    require(all(0 <= row["error_degrees"] <= LIMIT for row in rows), "Tilted normal error exceeds 1 degree")


def cases():
    yield from panels()
    yield "inverted", source("inverted.glb", *panel(authored=True, fault="inverted"))
    for case in invalid():
        yield "reject", case


def evaluate(fixtures):
    records, rows, control = {}, [], []
    for kind, case in cases():
        path = fixtures / case.name
        require(path == path.resolve() and path.read_bytes() == case.data, "Changed input " + case.name)
        result = prepare(path)
        records[case.name] = dict(input=fingerprint(case.data), observed=result, kind=kind)
        if case.error:
            error = result.get("error", {})
            require("scene" not in result and (error.get("code"), error.get("at")) == case.error,
                    "Incorrect diagnostic " + case.name)
        elif kind == "inverted":
            control = score("authored", result["scene"])
            for row in control:
                inverted = row["patch"] == "right"
                require((row["world_sign"] != row["expected_sign"]) == inverted
                        and (row["error_degrees"] > LIMIT) == inverted, "Inverted sign escaped detection")
            try:
                accept(control)
            except ValueError:
                pass
            else:
                raise ValueError("Inverted sign passed the normal gate")
        else:
            samples = score(kind, result["scene"])
            accept(samples)
            rows.extend(dict(source=case.name, kind=kind, **r) for r in samples)
    require(len(rows) == 360 and len(control) == 36, "Incomplete tangent matrix")
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    data = stream.getvalue().encode()
    return dict(cases=records, tilt=list(TILT), samples=len(rows), csv=fingerprint(data),
                max_error_degrees=max(r["error_degrees"] for r in rows),
                max_abs_dot=max(r["max_abs_dot"] for r in rows), inverted=control), data


def measure(folder):
    fixtures = folder / "fixtures"
    fixtures.mkdir()
    for _, case in cases():
        case.write(fixtures)
    record, data = evaluate(fixtures)
    with (folder / CSV).open("xb") as stream:
        stream.write(data)
    return record


def verify_cases(folder, measurements):
    replay, data = evaluate(folder / "fixtures")
    require(canonical(replay) == canonical(measurements), "Changed tangent observations")
    path = folder / CSV
    require(path == path.resolve() and path.read_bytes() == data, "Changed tangent errors CSV")
