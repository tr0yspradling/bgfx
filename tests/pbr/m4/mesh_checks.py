"""Compare native observations with hand-specified scenes and early rejection points."""

from asset_source import fingerprint
from mesh_cases import (ATTRIBUTES, INSTANCES, LOCAL, ORDER, POSITIONS, SCENE, equivalents,
                        rejections, wide_case, wide_rejections)
from mesh_input import process_mesh
from run_schema import canonical, require
from schema_cases import GEOMETRY, positives, relative_files, swatch


TOLERANCE = 1e-6
IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def reference(group):
    # These are values in source order. An unindexed list duplicates the
    # authored triangle corners and synthesizes six consecutive indices.
    if group in ("indexed", "sequential"):
        sequential = group == "sequential"
        order = ORDER if sequential else [0, 1, 2, 3]
        indices = list(range(6)) if sequential else ORDER
        attrs = {key: [stream[i] for i in order] for key, stream in ATTRIBUTES.items()}
        instances = [dict(node=r["node"], mesh=0, world=r["world"], bounds=r["bounds"],
                          positions=[r["positions"][i] for i in order], normals=[r["normal"]] * len(order))
                     for r in INSTANCES]
        local, bounds = LOCAL, SCENE
        count = len(order)
        reads = dict(indices=0 if sequential else 6, attributes=5*count)
    else:
        if group == "schema":
            attrs = dict(POSITION=POSITIONS[:3], TEXCOORD_0=[[0, 1], [1, 1], [0.25, 0]])
            count, indices = 3, [0, 1, 2]
            local = [[-2, -1, 1], [1, 2, 1]]
            reads = dict(indices=3, attributes=6)
        else:
            require(group == "wide", "Unknown reference")
            attrs = dict(POSITION=POSITIONS[:2] + [POSITIONS[2]] * 6)
            count, indices = 65537, [0, 1, 65536]
            local = LOCAL
            reads = dict(indices=3, attributes=count)
        bounds = local
        instances = [dict(node=0, mesh=0, world=IDENTITY, bounds=local, positions=attrs["POSITION"])]
    primitive = dict(material=0, attributes=attrs, indices=indices, bounds=local,
                     vertex_count=count, index_count=len(indices))
    return dict(reads=reads, scene=dict(scene=0, bounds=bounds, instances=instances,
                                      meshes=[dict(bounds=local, primitives=[primitive])]))


def difference(actual, expected):
    """Exact key, shape, index and integral coordinate checks. Tolerate only float rounding."""
    if isinstance(expected, dict):
        require(isinstance(actual, dict) and actual.keys() == expected.keys(), "Unexpected fields")
        return max((difference(actual[k], v) for k, v in expected.items()), default=0)
    if isinstance(expected, list):
        require(isinstance(actual, list) and len(actual) == len(expected), "Unexpected array length")
        return max((difference(a, b) for a, b in zip(actual, expected)), default=0)
    if isinstance(expected, float):
        require(type(actual) in (int, float), "Expected number")
        return abs(actual - expected)
    require(type(actual) is type(expected) and actual == expected, "Unexpected exact value")
    return 0


def rejection(case, actual):
    code, at = case.error
    error = actual.get("error", {})
    require(set(actual) == {"reads", "error"} and error.get("source") == case.name
            and (error.get("code"), error.get("at")) == (code, at) and bool(error.get("message")),
            "Wrong diagnostic or partial scene")
    reads = actual["reads"]
    if code in ("index-range", "restart") or at == "/accessors/5/min":
        require(reads == dict(indices=3 if case.name.startswith("wide-") else 6, attributes=0),
                "Index failure must precede all vertex reads")
    elif code in ("bounds", "nonfinite", "normal") or case.name == "bound-overflow.glb":
        require(reads["indices"] == 6 and reads["attributes"] > 0, "Expected a decoded value check")
    else:
        require(reads == dict(indices=0, attributes=0), "Layout or hierarchy failure after an element read")


def cases():
    for case in positives():
        yield "schema", case
    for case in equivalents():
        yield "sequential" if case.name.startswith("sequential") else "indexed", case
    yield "wide", wide_case(5125, 65537, 65536)
    for case in (*rejections(), *wide_rejections()):
        yield "rejected", case


def evaluate(directory):
    files = {"data/mesh bytes.bin": GEOMETRY, "data/corners.png": swatch()}
    for name, data in files.items():
        path = directory / name
        require(path.resolve() == path and path.read_bytes() == data, "Changed resource " + name)
    references = {k: reference(k) for k in ("schema", "indexed", "sequential", "wide")}
    rows, maximum = {}, 0
    counts = dict.fromkeys([*references, "rejected"], 0)
    for group, case in cases():
        path = directory / case.name
        require(case.name not in rows and path == path.resolve() and path.read_bytes() == case.data,
                "Changed, redirected or duplicate input " + case.name)
        observed = process_mesh(path)
        row = dict(feature="A06", input=fingerprint(case.data), expected=group, observed=observed,
                   diagnostic=case.error and list(case.error))
        try:
            if case.error:
                rejection(case, observed)
            else:
                expected = dict(references[group], warnings=[case.warning] if case.warning else [])
                delta = difference(observed, expected)
                row["max_abs_error"] = delta
                maximum = max(maximum, delta)
                require(delta <= TOLERANCE, "Floating-point error exceeds tolerance")
            row["result"] = "pass"
        except ValueError as exc:
            row.update(result="fail", reason=str(exc))
        rows[case.name] = row
        counts[group] += 1
    require(all(counts.values()), "Incomplete mesh coverage")
    return dict(features=["A06"], counts=counts, references=references, max_abs_error=maximum,
                relative_files={name: fingerprint(data) for name, data in files.items()}, cases=rows)


def measure(folder):
    fixtures = folder / "fixtures"
    fixtures.mkdir()
    relative_files(fixtures)
    for _, case in cases():
        case.write(fixtures)
    return evaluate(fixtures)


def verify_cases(folder, measurements):
    replay = evaluate(folder / "fixtures")
    require(canonical(replay) == canonical(measurements), "Mesh observations differ on replay")
    failed = [name for name, row in replay["cases"].items() if row["result"] != "pass"]
    require(not failed, "Unexpected mesh observations " + ", ".join(failed))
