"""Hand-derived ASSET-02 geometry. The writers use no decoder or matrix library."""

from copy import deepcopy
import struct

from schema_cases import Case, binary_document, encode, glb, uri


POSITIONS = [[-2, 0, 1], [1, -1, 1], [0, 2, 1], [2, 1, 3]]
ORDER = [2, 0, 1, 2, 1, 3]
LOCAL = [[-2, -1, 1], [2, 2, 3]]
SCENE = [[10, -36, -25], [46, 12, 50]]
# Root TRS sends (x,y,z) to (10+4z, -4+2x, 5+3y).
# Child 1 first adds (1,2,-1). Nodes 2 and 3 together send a point
# to (3x-4y-2, 4x+3y+1, 2z+3) before the root. The extrema of this
# last box are not all occupied by vertices. Check all three axes.
INSTANCES = [
    dict(node=1, mesh=0, world=[0, 2, 0, 0, 0, 0, 3, 0, 4, 0, 0, 0, 6, -2, 11, 1],
         positions=[[10, -6, 11], [10, 0, 8], [10, -2, 17], [18, 2, 14]],
         bounds=[[10, -6, 8], [18, 2, 17]], normal=[0, 1, 0]),
    dict(node=3, mesh=0, world=[0, 6, 12, 0, 0, -8, 9, 0, 8, 0, 0, 0, 22, -8, 8, 1],
         positions=[[30, -20, -16], [30, 6, 11], [30, -24, 26], [46, -4, 41]],
         bounds=[[30, -36, -25], [46, 12, 50]], normal=[0, 9 / 145**0.5, 8 / 145**0.5]),
]
# Original vertex order, independent of the chosen index width.
ATTRIBUTES = {
    "POSITION": POSITIONS, "NORMAL": [[1, 0, 0]] * 4,
    "TEXCOORD_0": [[0, 1], [1, 1], [1/3, 0], [2/3, 1/3]],
    "TEXCOORD_1": [[1, 0], [0, 1], [2/3, 1/3], [1, 1]],
    "COLOR_0": [[1, 0, 0, 1], [0, 1, 0, 1], [0, 0, 1, 1/3], [1, 1, 1, 2/3]],
}
WIDTHS = {5121: "B", 5123: "H", 5125: "I"}


def hierarchy():
    return [
        dict(children=[1, 2], scale=[2, 3, 4], rotation=[0.5, 0.5, 0.5, 0.5], translation=[10, -4, 5]),
        dict(mesh=0, translation=[1, 2, -1]),
        dict(children=[3], matrix=[3, 4, 0, 0, -4, 3, 0, 0, 0, 0, 2, 0, -5, -3, 1, 1]),
        dict(mesh=0, translation=[1, 0, 1]),
        dict(mesh=0, translation=[-100, 0, 0]),
    ]


def mesh(index_type=5123, *, stride=44):
    vertices = range(4) if index_type else ORDER
    uv0 = [(0, 65535), (65535, 65535), (21845, 0), (43690, 21845)]
    uv1 = [(255, 0), (0, 255), (170, 85), (255, 255)]
    colors = [(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 85), (255, 255, 255, 170)]
    # The gap and record prefix contain poison, and the last record has no trailing gap.
    records = [struct.pack("<I6f2H2B2x4B", 0x7fc00000, *POSITIONS[i], 1, 0, 0,
                           *uv0[i], *uv1[i], *colors[i]) for i in vertices]
    raw = bytearray(b"HEAD" + (b"\xff" * (stride - 40)).join(records))
    views = [dict(buffer=0, byteOffset=4, byteLength=len(raw)-4, byteStride=stride, target=34962)]

    def attribute(offset, kind, component=5126, **extra):
        return dict(bufferView=0, byteOffset=offset, componentType=component,
                    type=kind, count=len(vertices), **extra)

    accessors = [
        attribute(4, "VEC3", min=LOCAL[0][:], max=LOCAL[1][:]),
        attribute(16, "VEC3"),
        attribute(28, "VEC2", 5123, normalized=True, min=[0, 0], max=[65535, 65535]),
        attribute(32, "VEC2", 5121, normalized=True),
        attribute(36, "VEC4", 5121, normalized=True),
    ]
    primitive = dict(attributes=dict(POSITION=0, NORMAL=1, TEXCOORD_0=2, TEXCOORD_1=3, COLOR_0=4))
    if index_type:
        payload = b"SKIP" + struct.pack("<6" + WIDTHS[index_type], *ORDER)
        views.append(dict(buffer=0, byteOffset=len(raw), byteLength=len(payload), target=34963))
        raw.extend(payload)
        primitive["indices"] = 5
        accessors.append(dict(bufferView=1, byteOffset=4, type="SCALAR", componentType=index_type,
                              min=[0], max=[3], count=6))
    return dict(asset={"version": "2.0"}, scene=0, scenes=[dict(nodes=[0]), dict(nodes=[4])],
                nodes=hierarchy(), meshes=[dict(primitives=[primitive])], accessors=accessors,
                bufferViews=views, buffers=[dict(byteLength=len(raw))]), raw


def source(name, doc, raw, error=None):
    if name.endswith(".glb"):
        return Case(name, glb(doc, bytes(raw)), error)
    doc = deepcopy(doc)
    doc["buffers"][0]["uri"] = uri("application/octet-stream", raw)
    return Case(name, encode(doc), error)


def equivalents():
    for ext in ("gltf", "glb"):
        for label, kind in (("u8", 5121), ("u16", 5123), ("u32", 5125), ("sequential", None)):
            yield source(f"{label}.{ext}", *mesh(kind))
    yield source("max-stride.glb", *mesh(stride=252))


def rejections():
    # Keep a complete backing buffer even on short views. Validating only the
    # file size or only the start of the last element must fail these cases.
    for label, array, i, changes, code, at in (
        ("offset-overflow", "accessors", 0, dict(byteOffset=2**64-4), "limit", "/accessors/0/byteOffset"),
        ("count-overflow", "accessors", 0, dict(count=2**62+1), "limit", "/accessors/0/count"),
        ("view-overflow", "bufferViews", 0, dict(byteOffset=0xfffffffc), "view-range", "/bufferViews/0"),
        ("stride-overflow", "bufferViews", 0, dict(byteStride=2**32+44), "limit", "/bufferViews/0/byteStride"),
        ("stride-short", "bufferViews", 0, dict(byteStride=8), "stride", "/bufferViews/0/byteStride"),
        ("stride-align", "bufferViews", 0, dict(byteStride=42), "stride", "/bufferViews/0/byteStride"),
        ("index-stride", "bufferViews", 1, dict(byteStride=4), "stride", "/bufferViews/1/byteStride"),
        ("index-target", "bufferViews", 1, dict(target=34962), "view-use", "/bufferViews/1"),
        ("bad-target", "bufferViews", 0, dict(target=22), "view-use", "/bufferViews/0/target"),
        ("attribute-align", "accessors", 3, dict(byteOffset=33), "alignment", "/accessors/3/byteOffset"),
        ("absolute-align", "bufferViews", 0, dict(byteOffset=3), "alignment", "/accessors/0/byteOffset"),
        ("index-align", "accessors", 5, dict(byteOffset=3), "alignment", "/accessors/5/byteOffset"),
        ("truncated-position", "bufferViews", 0, dict(byteLength=147), "accessor-range", "/accessors/0"),
        ("truncated-last", "bufferViews", 0, dict(byteLength=171), "accessor-range", "/accessors/4"),
        ("truncated-index", "bufferViews", 1, dict(byteLength=15), "accessor-range", "/accessors/5"),
        ("vertex-count", "accessors", 1, dict(count=3), "attribute-count", "/accessors/1/count"),
        ("index-count", "accessors", 5, dict(count=5), "triangle-count", "/meshes/0/primitives/0"),
        ("float-index", "accessors", 5, dict(componentType=5126), "index-type", "/accessors/5"),
        ("signed-index", "accessors", 5, dict(componentType=5122), "index-type", "/accessors/5"),
        ("normalized-index", "accessors", 5, dict(normalized=True), "index-type", "/accessors/5"),
        ("normalized-float", "accessors", 0, dict(normalized=True), "attribute-type", "/accessors/0"),
        ("unscaled-uv", "accessors", 2, dict(normalized=False), "attribute-type", "/accessors/2"),
        ("short-normal", "accessors", 1, dict(type="VEC2"), "attribute-type", "/accessors/1"),
        ("stale-min", "accessors", 0, dict(min=[-3, -1, 1]), "bounds", "/accessors/0/min"),
        ("stale-max", "accessors", 0, dict(max=[2, 2, 2]), "bounds", "/accessors/0/max"),
        ("stale-uv", "accessors", 2, dict(max=[1, 1]), "bounds", "/accessors/2/max"),
        ("stale-index", "accessors", 5, dict(min=[1]), "bounds", "/accessors/5/min"),
        ("zero-scale", "nodes", 1, dict(scale=[0, 1, 1]), "singular", "/nodes/1"),
        ("nonunit-normal", "accessors", 1, dict(byteOffset=4), "normal", "/accessors/1/0"),
        ("bad-quaternion", "nodes", 0, dict(rotation=[0, 0, 0, 2]), "rotation", "/nodes/0/rotation"),
        ("float-overflow", "nodes", 0, dict(translation=[1e100, 0, 0]), "transform", "/nodes/0"),
        ("world-overflow", "nodes", 0, dict(scale=[1e38, 1, 1]), "transform", "/nodes/2"),
        ("multi-parent", "nodes", 1, dict(children=[3]), "parent", "/nodes/2/children/0"),
        ("child-root", "scenes", 1, dict(nodes=[1]), "parent", "/scenes/1/nodes/0"),
    ):
        doc, raw = mesh()
        doc[array][i].update(changes)
        yield source(label + ".glb", doc, raw, (code, at))

    doc, raw = mesh()
    del doc["bufferViews"][0]["byteStride"]
    yield source("shared-without-stride.gltf", doc, raw, ("stride", "/bufferViews/0/byteStride"))
    doc, raw = mesh()
    del doc["meshes"][0]["primitives"][0]["indices"]
    yield source("unindexed-remainder.gltf", doc, raw, ("triangle-count", "/meshes/0/primitives/0"))
    for kind, fmt in WIDTHS.items():
        for label, value, code in (("past-end", 4, "index-range"), ("restart", 2**(8*struct.calcsize(fmt))-1, "restart")):
            doc, raw = mesh(kind)
            struct.pack_into("<" + fmt, raw, len(raw)-struct.calcsize(fmt), value)
            # Bad data in a referenced vertex must never be fetched first.
            struct.pack_into("<f", raw, 8, float("nan"))
            yield source(f"{label}-{fmt}.gltf", doc, raw, (code, "/accessors/5/5"))
    for label, offset, value, at in (("position", 8, float("nan"), "/accessors/0/0"),
                                     ("normal", 20, float("inf"), "/accessors/1/0")):
        doc, raw = mesh()
        struct.pack_into("<f", raw, offset, value)
        yield source("nonfinite-" + label + ".glb", doc, raw, ("nonfinite", at))
    doc, raw = mesh()
    doc["nodes"].extend([dict(children=[6]), dict(children=[5])])
    yield source("disconnected-cycle.gltf", doc, raw, ("cycle", "/nodes/5"))
    doc, raw = mesh()
    doc["nodes"][0]["scale"][0] = 1e-24
    doc["nodes"][1]["scale"] = [1e-24, 1, 1]
    yield source("scale-underflow.glb", doc, raw, ("singular", "/nodes/1"))
    doc, raw = mesh()
    doc["nodes"][0] = {}
    yield source("empty.gltf", doc, raw, ("empty-scene", "/scenes/0"))
    doc, raw = mesh()
    doc["nodes"][0] = dict(mesh=0, scale=[2e38, 1, 1])
    yield source("bound-overflow.glb", doc, raw, ("transform", "/nodes/0"))
    doc, raw = mesh()
    del doc["meshes"][0]["primitives"][0]["attributes"]["TEXCOORD_0"]
    yield source("uv-gap.glb", doc, raw, ("missing-uv", "/meshes/0/primitives/0/attributes"))
    doc, raw = mesh()
    doc["accessors"].append(dict(doc["accessors"][0], count=77))
    yield source("unused-truncated.gltf", doc, raw, ("accessor-range", "/accessors/6"))
    for label, changes in (("normalized", dict(normalized=True)), ("uint", dict(componentType=5125))):
        doc, raw = mesh()
        doc["accessors"].append(dict(doc["accessors"][0], **changes))
        yield source("unused-" + label + ".glb", doc, raw, ("accessor-type", "/accessors/6"))
    doc, raw = binary_document()
    doc["bufferViews"][3]["byteStride"] = 4
    yield source("strided-image.glb", doc, raw, ("stride", "/bufferViews/3/byteStride"))
    doc, raw = mesh()
    doc["meshes"][0]["primitives"][0]["indices"] = 0
    yield source("mixed-use.gltf", doc, raw, ("index-type", "/accessors/0"))
    for label, k, value, code in (("projective", 3, 1, "matrix"), ("shear", 0, 4, "matrix"),
                                  ("singular", 10, 0, "singular")):
        doc, raw = mesh()
        doc["nodes"][2]["matrix"][k] = value
        yield source(label + ".glb", doc, raw, (code, "/nodes/2"))


def wide_case(kind, count, last, error=None):
    """Reach a real vertex above 65535, and reserve restart even when in range."""
    fmt = WIDTHS[kind]
    raw = (struct.pack("<6f", -2, 0, 1, 1, -1, 1) + struct.pack("<3f", 0, 2, 1) * (count - 3)
           + struct.pack("<3f", 2, 1, 3) + struct.pack("<3" + fmt, 0, 1, last))
    doc = dict(asset={"version": "2.0"}, scenes=[dict(nodes=[0])], nodes=[dict(mesh=0)],
               meshes=[dict(primitives=[dict(attributes=dict(POSITION=0), indices=1)])],
               buffers=[dict(byteLength=len(raw))],
               bufferViews=[dict(buffer=0, byteLength=12*count),
                            dict(buffer=0, byteOffset=12*count, byteLength=3*struct.calcsize(fmt))],
               accessors=[dict(bufferView=0, componentType=5126, type="VEC3", count=count,
                               min=LOCAL[0], max=LOCAL[1]),
                          dict(bufferView=1, componentType=kind, type="SCALAR", count=3)])
    return source(f"wide-{fmt}-{count}.glb", doc, raw, (error, "/accessors/1/2") if error else None)


def wide_rejections():
    yield wide_case(5121, 256, 255, "restart")
    yield wide_case(5123, 65536, 65535, "restart")
    yield wide_case(5125, 65536, 65536, "index-range")
