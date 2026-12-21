"""ASSET-02 panels with hand-specified corner order, seams and transforms."""

import struct

from mesh_cases import source
from schema_cases import document


POINTS = [(0, 0, 0), (0, 1, 0), (-1, 0, 0), (1, 0, 0)]
ORDER = [2, 0, 1, 0, 3, 1]
# The seam is the edge 0-1. Set zero reverses U, set one preserves
# the tangent along +Y and reverses only the bitangent.
UV0 = [(1, 0), (1, 1), (0, 0), (0, 0)]
UV1 = [(0, 0), (1, 0), (0, 1), (0, 1)]
TURN = [0.6, 0, 0.8, 0, 0, 1, 0, 0, -0.8, 0, 0.6, 0, 0, 0, 0, 1]


def panel(*, authored=False, normals=True, sequential=False, uv=1, fault=None, mapped=True):
    doc = document()
    doc["nodes"] = [dict(mesh=0), dict(scale=[-2, 3, 4], children=[2, 3]),
                    dict(mesh=0, matrix=TURN), dict(scale=[1, -1, 1], children=[4]),
                    dict(mesh=0, matrix=TURN)]
    doc["scenes"] = [dict(nodes=[0, 1])]
    material = doc["materials"][0]
    if mapped:
        material["normalTexture"] = dict(index=0, texCoord=uv)
    primitive = doc["meshes"][0]["primitives"][0]
    attributes, accessors, views = {}, [], []
    primitive["attributes"] = attributes
    doc.update(accessors=accessors, bufferViews=views)
    data = bytearray()

    def stream(values, width, code="f", **extra):
        index = len(accessors)
        offset = len(data)
        for value in values:
            data.extend(struct.pack("<" + str(width) + code, *value))
        views.append(dict(buffer=0, byteOffset=offset, byteLength=len(data)-offset))
        accessors.append(dict(bufferView=index, count=len(values), type="VEC"+str(width) if width > 1 else "SCALAR",
                              componentType=5126 if code == "f" else 5123, **extra))
        return index

    # Authored UV seams already have two vertices at each shared position.
    slots = ORDER if authored or sequential else list(range(4))
    points, coords = POINTS.copy(), UV1.copy()
    if fault == "geometry":
        points[3] = (0, 2, 0)
    if fault == "crease":
        points[3] = (0, 0, 1)
    if fault == "uv":
        coords[3] = (2, 0)
    if fault == "smooth":
        coords[3] = (0, -1)
    positions = [points[i] for i in slots]
    attributes["POSITION"] = stream(positions, 3, min=list(map(min, zip(*points))), max=list(map(max, zip(*points))))
    attributes["TEXCOORD_0"] = stream([UV0[i] for i in slots], 2)
    attributes["TEXCOORD_1"] = stream([coords[i] for i in slots], 2)
    attributes["COLOR_0"] = stream([(i / 4, 0.25, 1, 1) for i in slots], 4)
    if normals:
        attributes["NORMAL"] = stream([(0, 0, 1)] * len(slots), 3)
    if authored:
        tangents = [(0.6, 0.8, 0, 1)] * 3 + [(0.6, 0.8, 0, -1)] * 3
        if fault == "inverted":
            tangents[3:] = tangents[:3]
        elif fault == "mixed-right":
            tangents[4] = tangents[0]
        elif fault in ("sign", "parallel", "length", "mixed"):
            tangents[1] = {"sign": (1, 0, 0, 0), "parallel": (0, 0, 1, 1),
                           "length": (0, 2, 0, 1), "mixed": (1, 0, 0, -1)}[fault]
        attributes["TANGENT"] = stream(tangents, 4)
    if sequential:
        del primitive["indices"]
    else:
        indices = range(6) if authored else ORDER
        primitive["indices"] = stream([(i,) for i in indices], 1, "H")
    doc["buffers"] = [dict(byteLength=len(data))]
    return doc, data


def panels():
    for ext in ("gltf", "glb"):
        for name, settings in (("authored", dict(authored=True)), ("generated-u", dict(uv=0)),
                               ("generated-v", {}), ("sequential", dict(sequential=True)),
                               ("flat", dict(normals=False, authored=True))):
            yield name, source(name + "." + ext, *panel(**settings))


def invalid():
    at = "/meshes/0/primitives/0"
    for name, code, where in (("sign", "tangent-sign", "/attributes/TANGENT/1"),
                              ("mixed", "tangent-sign", "/triangles/0"),
                              ("mixed-right", "tangent-sign", "/triangles/1"),
                              ("parallel", "tangent", "/attributes/TANGENT/1"),
                              ("length", "tangent", "/attributes/TANGENT/1"),
                              ("geometry", "degenerate-face", "/triangles/1"),
                              ("uv", "degenerate-uv", "/triangles/1")):
        yield source(name + ".glb", *panel(authored=code.startswith("tangent"), fault=name),
                     (code, at + where))
