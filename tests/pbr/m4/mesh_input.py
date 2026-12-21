"""Adapt ASSET-01 source records to the native static mesh stage without reopening any file."""

import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys

import asset_schema as schema
from asset_source import LIMITS, Rejection, buffer_views, check, images, integer, objects, read_container
from build_asset_macos import TOOL, build
from experiment import read_json, require


NATIVE_LIMITS = dict(depth=64, entries=LIMITS["entries"], elements=LIMITS["elements"],
                     vertices=1 << 20, indices=3 << 20, resource_bytes=LIMITS["resource_bytes"],
                     file_bytes=LIMITS["file_bytes"], sample_vertices=8, sample_indices=12)


def check_tree(nodes, scenes):
    # cgltf rejects these while resolving references. Keep the exact offending
    # edge so even this early failure has a source-level diagnostic.
    parents = set()
    for i, node in enumerate(nodes):
        for j, child in enumerate(node.get("children", [])):
            check(child not in parents, "parent", f"/nodes/{i}/children/{j}", "Child already has a parent")
            parents.add(child)
        for field in ("translation", "rotation", "scale", "matrix"):
            check(all(abs(value) < 2**128 for value in node.get(field, [])), "transform",
                  f"/nodes/{i}", "Transform exceeds single precision")
    for i, scene in enumerate(scenes):
        for j, root in enumerate(scene["nodes"]):
            check(root not in parents, "parent", f"/scenes/{i}/nodes/{j}", "Scene root has a parent")


def core_buffer(doc, views):
    # Join buffers at four-byte boundaries. Keep source view indices and all
    # relative offsets, including absolute misalignment. Never fill a short
    # source view with GLB padding or bytes from a neighbouring view.
    bases, size, layouts = [], 0, []
    for buffer in doc.get("buffers", []):
        base = (size + 3) & ~3
        size = base + buffer["byteLength"]
        check(size <= LIMITS["resource_bytes"], "limit", "/buffers", "Combined buffer exceeds budget")
        bases.append(base)
    data = bytearray(size)
    for i, (view, raw) in enumerate(zip(doc.get("bufferViews", []), views)):
        at = f"/bufferViews/{i}"
        start = bases[view["buffer"]] + view.get("byteOffset", 0)
        layout = dict(buffer=0, byteOffset=start, byteLength=len(raw))
        if "byteStride" in view:
            layout["byteStride"] = integer(view["byteStride"], at + "/byteStride", minimum=4, maximum=252)
        if "target" in view:
            check(view["target"] in (34962, 34963), "view-use", at + "/target", "Unknown view target")
            layout["target"] = view["target"]
        layouts.append(layout)
        data[start:start + len(raw)] = raw
    return data, layouts


def core_glb(source, scene, *, tangents=False):
    """Use the checked core fallback only. No encoded URI or extension reaches cgltf."""
    root = source.parent.resolve()
    doc, binary = read_container(source)
    warnings = schema.declarations(doc)
    views, remaining = buffer_views(root, doc, binary)
    check(sum(map(len, views)) <= LIMITS["resource_bytes"], "limit", "/bufferViews",
          "Total view bytes exceed the processing budget")
    data = schema.accessors(doc, views)
    pictures = images(root, doc, views, remaining)
    _, textures = schema.texture_inputs(doc, pictures)
    materials = [schema.material(obj, f"/materials/{i}", textures)
                 for i, obj in enumerate(objects(doc, "materials"))]
    meshes = schema.meshes(doc, data, materials)
    schema.resolve_defaults(materials, (p for mesh in meshes for p in mesh), "material",
                            schema.material({}, "/materials", textures))
    selected, _, nodes = schema.scene_description(doc, meshes, scene)
    scenes = [dict(nodes=s["nodes"]) for s in doc["scenes"]]
    check_tree(nodes, scenes)

    image_views = {item["bufferView"] for item in doc.get("images", []) if "bufferView" in item}
    for view in sorted(image_views):
        check("byteStride" not in doc["bufferViews"][view], "stride",
              f"/bufferViews/{view}/byteStride", "An image view cannot have a vertex stride")
    accessors = []
    for i, (obj, row) in enumerate(zip(doc.get("accessors", []), data)):
        view = obj["bufferView"]
        check(view not in image_views, "view-use", f"/bufferViews/{view}", "Image and geometry share a view")
        accessor = {k: v for k, v in row.items() if k not in ("sha256", "bytes", "byteStride")}
        accessor["bufferView"] = view
        for key in ("min", "max"):
            values = accessor.get(key, [])
            if row["componentType"] == 5126:
                valid = all(abs(v) < 2**128 for v in values)
            else:
                valid = all(type(v) is int and -(2**31) <= v < 2**32 for v in values)
            check(valid, "bounds", f"/accessors/{i}/{key}", "Invalid stored component bound")
        accessors.append(accessor)

    payload, layouts = core_buffer(doc, views)
    core = dict(asset=dict(version="2.0"), scene=selected, scenes=scenes, nodes=nodes,
                meshes=[dict(primitives=m) for m in meshes], materials=[{} for _ in materials],
                accessors=accessors, bufferViews=layouts, buffers=[dict(byteLength=len(payload))])
    if tangents:
        # Retain only the sidedness and normal-map UV selection. A single
        # placeholder texture marks a checked binding without importing pixels.
        for dest, material in zip(core["materials"], materials, strict=True):
            dest["doubleSided"] = material["doubleSided"]
            if "normalTexture" in material:
                core["textures"] = [{}]
                dest["normalTexture"] = dict(index=0, texCoord=material["normalTexture"]["texCoord"])
    header = json.dumps(core, separators=(",", ":"), allow_nan=False).encode()
    check(len(header) <= LIMITS["file_bytes"], "limit", "document", "Core JSON exceeds budget")
    header += b" " * (-len(header) % 4)
    payload += b"\0" * (-len(payload) % 4)
    size = 28 + len(header) + len(payload)
    return (struct.pack("<4sIII4s", b"glTF", 2, size, len(header), b"JSON") + header
            + struct.pack("<I4s", len(payload), b"BIN\0") + payload), warnings


def process_mesh(source, *, scene=None, tool=TOOL):
    """Return decoded local streams and checked instances, or one located error."""
    return _process(source, scene, tool, None)


def process_tangents(source, *, scene=None, tool=TOOL, probe=(0, 0, 1)):
    """Prepare frames and inspect a tangent-space direction on shared instances."""
    return _process(source, scene, tool, probe)


def _process(source, scene, tool, probe):
    source = Path(source)
    try:
        data, warnings = core_glb(source, scene, tangents=probe is not None)
    except Rejection as exc:
        return dict(error=dict(source=source.name, code=exc.code, at=exc.at, message=str(exc)),
                    reads=dict(indices=0, attributes=0))
    command = ["--mesh"] if probe is None else ["--tangents", *map(str, probe)]
    proc = subprocess.run([tool, *command], input=data, capture_output=True, timeout=30)
    require(proc.returncode in (0, 1) and not proc.stderr, f"Mesh tool failed: {proc.returncode} {proc.stderr!r}")
    result = read_json(proc.stdout)
    require(result.pop("limits") == NATIVE_LIMITS, "Unexpected mesh limits")
    key = "error" if proc.returncode else "scene"
    require(set(result) == {"reads", key}, "Unexpected or partial mesh result")
    if proc.returncode:
        result["error"]["source"] = source.name
    else:
        result["warnings"] = warnings
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--scene", type=int)
    parser.add_argument("--tangents", nargs=3, type=float, metavar=("X", "Y", "Z"),
                        help="Prepare frames and probe this tangent-space direction")
    args = parser.parse_args()
    build()
    record = _process(args.source, args.scene, TOOL, args.tangents)
    print(json.dumps(record, indent=2, allow_nan=False))
    sys.exit(int("error" in record))
