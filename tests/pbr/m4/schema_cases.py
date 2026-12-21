"""Original ASSET-01 inputs. These writers do not use the source reader."""

import base64
from copy import deepcopy
from dataclasses import dataclass
import json
import struct
import zlib


# Hand-specified local scene and exact little-endian view and PNG fingerprints.
EXPECTED = {
    "scene": 0, "roots": [0], "nodes": [{"mesh": 0}],
    "meshes": [[{"attributes": {"POSITION": 0, "TEXCOORD_0": 1},
                 "indices": 2, "material": 0, "mode": 4}]],
    "accessors": [
        {"componentType": 5126, "type": "VEC3", "count": 3, "byteOffset": 0, "normalized": False,
         "min": [-2, -1, 1], "max": [1, 2, 1], "bytes": 36,
         "sha256": "d9d5042aed787144ac11f8a4e5b5c7c79ea946000229b75427d11e319a15d58d"},
        {"componentType": 5126, "type": "VEC2", "count": 3, "byteOffset": 0, "normalized": False,
         "bytes": 24, "sha256": "7da2f71251e5fc514c68bc487b757d82362ffd636a053643bf7619acfdb1359f"},
        {"componentType": 5123, "type": "SCALAR", "count": 3, "byteOffset": 0, "normalized": False,
         "bytes": 6, "sha256": "90c2698921ca9fd02950be353f721888760e33ab5095a21e50f1e4360b6de1a0"},
    ],
    "images": [{"mimeType": "image/png", "width": 2, "height": 2, "bytes": 86,
                "sha256": "4bdbd8f17144d6011695690e31340e3433f51ca7820ccba6d8e014a7576022ad"}],
    "textures": [{"source": 0, "sampler": 0}],
    "samplers": [{"magFilter": 9728, "wrapS": 33071, "wrapT": 10497}],
    "materials": [{"alphaMode": "MASK", "alphaCutoff": 0.5, "doubleSided": True,
                   "baseColor": [1, 0.5, 0.25, 0.75], "roughness": 0.375, "metallic": 0.125,
                   "baseColorTexture": {"index": 0, "texCoord": 0}, "emissive": [0, 0, 0]}],
}


POSITIONS = struct.pack("<9f", -2, 0, 1,  1, -1, 1,  0, 2, 1)
UV = struct.pack("<6f", 0, 1,  1, 1,  0.25, 0)
INDICES = struct.pack("<3H", 0, 1, 2)
GEOMETRY = POSITIONS + UV + INDICES


def swatch(red=255):
    """2 × 2 RGBA with distinct corners and alpha on both sides of half."""
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    rows = bytes([0, red, 0, 63, 255, 0, 255, 64, 128,
                  0, 64, 128, 255, 127, 255, 176, 0, 0])
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 0)) + chunk(b"IEND", b""))


def uri(mime, data):
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def document():
    return {
        "asset": {"version": "2.0"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1},
                                    "indices": 2, "material": 0}]}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "type": "VEC3", "count": 3,
             "min": [-2, -1, 1], "max": [1, 2, 1]},
            {"bufferView": 1, "componentType": 5126, "type": "VEC2", "count": 3},
            {"bufferView": 2, "componentType": 5123, "type": "SCALAR", "count": 3},
        ],
        "bufferViews": [
            {"buffer": 0, "byteLength": 36},
            {"buffer": 0, "byteOffset": 36, "byteLength": 24},
            {"buffer": 0, "byteOffset": 60, "byteLength": 6},
        ],
        "buffers": [{"byteLength": 66, "uri": uri("application/octet-stream", GEOMETRY)}],
        "images": [{"uri": uri("image/png", swatch())}],
        "samplers": [{"wrapS": 33071, "magFilter": 9728}],
        "textures": [{"source": 0, "sampler": 0}],
        "materials": [{"alphaMode": "MASK", "doubleSided": True, "pbrMetallicRoughness": {
            "baseColorTexture": {"index": 0}, "baseColorFactor": [1, 0.5, 0.25, 0.75],
            "roughnessFactor": 0.375, "metallicFactor": 0.125}}],
    }


def binary_document():
    doc = document()
    image = swatch()
    payload = GEOMETRY + b"\0\0" + image
    doc["buffers"] = [{"byteLength": len(payload)}]
    doc["bufferViews"].append({"buffer": 0, "byteOffset": 68, "byteLength": len(image)})
    doc["images"] = [{"bufferView": 3, "mimeType": "image/png"}]
    return doc, payload


def encode(doc):
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def chunk(kind, data):
    data += (b" " if kind == b"JSON" else b"\0") * (-len(data) % 4)
    return struct.pack("<I4s", len(data), kind) + data


def container(*chunks):
    body = b"".join(chunks)
    return struct.pack("<4sII", b"glTF", 2, len(body) + 12) + body


def glb(doc, binary=None):
    header = chunk(b"JSON", encode(doc))
    return container(header) if binary is None else container(header, chunk(b"BIN\0", binary))


@dataclass(frozen=True)
class Case:
    name: str
    data: bytes
    # Rejections pin both a stable class and an exact location in the input.
    error: tuple[str, str] | None = None
    warning: str | None = None

    def write(self, folder):
        source = folder / self.name
        with source.open("xb") as stream:
            stream.write(self.data)
        return source


def positives():
    embedded = document()
    packed, data = binary_document()
    yield Case("embedded.gltf", encode(embedded))
    yield Case("packed.glb", glb(packed, data))
    yield Case("json-only.glb", glb(embedded))
    external = document()
    external["buffers"][0]["uri"] = "data/mesh%20bytes.bin"
    external["images"][0]["uri"] = "data/corners.png"
    yield Case("relative.gltf", encode(external))
    # Storage and explicit defaults do not change the intended scene.
    explicit = document()
    del explicit["scene"]
    explicit["meshes"][0]["primitives"][0]["mode"] = 4
    explicit["materials"][0]["alphaCutoff"] = 0.5
    explicit["buffers"][0]["uri"] = uri("application/gltf-buffer", GEOMETRY)
    yield Case("defaults.gltf", encode(explicit))
    tail = chunk(b"TEST", b"extra")
    yield Case("unknown-tail.glb", container(chunk(b"JSON", encode(packed)), chunk(b"BIN\0", data), tail))
    optional = document()
    optional["extensionsUsed"] = ["VENDOR_coating"]
    optional["materials"][0]["extensions"] = {"VENDOR_coating": {"gain": 2}}
    yield Case("fallback.gltf", encode(optional), warning="VENDOR_coating")


def relative_files(folder):
    data = folder / "data"
    data.mkdir()
    (data / "mesh bytes.bin").write_bytes(GEOMETRY)
    (data / "corners.png").write_bytes(swatch())


def changed():
    """Each source is valid but must cease matching the frozen reference."""
    doc, data = binary_document()
    yield Case("changed-image.glb", glb(doc, data[:68] + swatch(254)))
    yield Case("changed-uv.glb", glb(doc, data[:52] + struct.pack("<f", 0.5) + data[56:]))
    opaque = document()
    del opaque["materials"][0]["alphaMode"]
    yield Case("opaque.gltf", encode(opaque))
    moved = document()
    moved["accessors"][0]["min"][0] = -3
    moved["buffers"][0]["uri"] = uri("application/octet-stream", struct.pack("<f", -3) + GEOMETRY[4:])
    yield Case("changed-position.gltf", encode(moved))
    factor = document()
    factor["materials"][0]["pbrMetallicRoughness"]["roughnessFactor"] = 0.5
    yield Case("changed-material.gltf", encode(factor))


def rejections():
    for ext in ("gltf", "glb"):
        doc, data = binary_document() if ext == "glb" else (document(), None)

        def reject(name, bad, code, path):
            raw = encode(bad) if ext == "gltf" else glb(bad, data)
            return Case(name + "." + ext, raw, (code, path))

        required = deepcopy(doc)
        required["extensionsUsed"] = required["extensionsRequired"] = ["VENDOR_coating"]
        required["materials"][0]["extensions"] = {"VENDOR_coating": {}}
        yield reject("required", required, "required-extension", "/extensionsRequired/0")
        for mode in ("BLEND", "GLAZE"):
            bad = deepcopy(doc)
            bad["materials"][0]["alphaMode"] = mode
            yield reject(mode.lower(), bad, "material-mode", "/materials/0/alphaMode")
        missing = deepcopy(doc)
        if ext == "glb":
            missing["buffers"].append({"byteLength": 36, "uri": "absent.bin"})
            missing["bufferViews"][0]["buffer"] = 1
            path = "/buffers/1/uri"
        else:
            missing["buffers"][0]["uri"] = "absent.bin"
            path = "/buffers/0/uri"
        yield reject("missing", missing, "missing-buffer", path)
        invalid = deepcopy(doc)
        invalid["bufferViews"][0]["byteOffset"] = 0xffffffff
        yield reject("truncated-view", invalid, "view-range", "/bufferViews/0")
        invalid = deepcopy(doc)
        invalid["textures"][0]["source"] = 1
        yield reject("bad-image-index", invalid, "reference", "/textures/0/source")
    for name, value, code in (
            ("escape", "%2E%2E/outside.bin", "resource-path"),
            ("network", "https://example.invalid/buffer.bin", "resource-path"),
            ("bad-base64", "data:application/octet-stream;base64,!!!!", "data-uri"),
            ("bad-type", uri("image/png", GEOMETRY), "data-uri"),
            ("short", uri("application/gltf-buffer", GEOMETRY[:-1]), "buffer-length")):
        doc = document()
        doc["buffers"][0]["uri"] = value
        yield Case(name + ".gltf", encode(doc), (code, "/buffers/0/uri"))
    doc = document()
    del doc["buffers"][0]["uri"]
    yield Case("no-source.gltf", encode(doc), ("missing-buffer", "/buffers/0/uri"))
    doc = document()
    doc["images"][0]["uri"] = "absent.png"
    yield Case("missing-image.gltf", encode(doc), ("missing-image", "/images/0/uri"))
    doc = document()
    doc["extensionsUsed"] = ["VENDOR_image"]
    doc["textures"] = [{"extensions": {"VENDOR_image": {"source": 0}}}]
    yield Case("no-fallback.gltf", encode(doc), ("reference", "/textures/0/source"))
    doc = document()
    doc["asset"]["version"] = "1.0"
    yield Case("old.gltf", encode(doc), ("asset-version", "/asset/version"))
    doc = document()
    doc["meshes"][0]["primitives"][0]["mode"] = 1
    yield Case("lines.gltf", encode(doc), ("topology", "/meshes/0/primitives/0/mode"))
    doc, data = binary_document()
    first, second = chunk(b"JSON", encode(doc)), chunk(b"BIN\0", data)
    raw = container(first, second)
    for name, bad, code, at in (
            ("magic", b"bad!" + raw[4:], "glb-header", "header.magic"),
            ("version", raw[:4] + struct.pack("<I", 1) + raw[8:], "glb-header", "header.version"),
            ("length", raw[:-1], "glb-header", "header.length"),
            ("order", container(second, first), "chunk-order", "chunks[0]"),
            ("duplicate", container(first, second, second), "chunk-order", "chunks[2]"),
            ("alignment", container(first, struct.pack("<I", 155) + second[4:-1]), "chunk-length", "chunks[1]"),
            ("truncated", container(first, second[:-4]), "chunk-length", "chunks[1]"),
            ("padding", raw[:-1] + b"!", "bin-padding", "/buffers/0"),
            ("extra-padding", container(first, chunk(b"BIN\0", data + bytes(4))), "buffer-length", "/buffers/0"),
            ("no-bin", container(first), "missing-buffer", "/buffers/0/uri")):
        yield Case(name + ".glb", bad, (code, at))
    doc["images"][0]["mimeType"] = "image/jpeg"
    yield Case("wrong-mime.glb", glb(doc, data), ("image-format", "/images/0"))
    del doc["images"][0]["mimeType"]
    yield Case("no-mime.glb", glb(doc, data), ("image-format", "/images/0/mimeType"))
    yield Case("json-padding.glb", container(first[:-1] + b"\0", second), ("json", "document"))
    yield Case("truncated-header.glb", raw[:8], ("glb-header", "header"))
    yield Case("chunk-tail.glb", container(first, second, b"1234"), ("chunk-length", "chunks[2]"))
    yield Case("unbound.glb", glb(document(), data), ("unbound-bin", "/buffers/0"))

    for name, path, value, code in (
            ("buffer-index", "/bufferViews/0/buffer", -1, "reference"),
            ("bad-view", "/accessors/0/bufferView", 3, "reference"),
            ("bad-accessor", "/meshes/0/primitives/0/indices", True, "reference"),
            ("bad-node", "/scenes/0/nodes/0", 1, "reference"),
            ("bad-mesh", "/nodes/0/mesh", 1, "reference"),
            ("bad-material", "/meshes/0/primitives/0/material", 2, "reference"),
            ("bad-texture", "/materials/0/pbrMetallicRoughness/baseColorTexture/index", 1, "reference"),
            ("bad-uv", "/materials/0/pbrMetallicRoughness/baseColorTexture/texCoord", 2, "reference"),
            ("bad-sampler", "/textures/0/sampler", 9, "reference"),
            ("bad-wrap", "/samplers/0/wrapT", 0, "sampler-value"),
            ("bad-cutoff", "/materials/0/alphaCutoff", -1, "material-value"),
            ("bad-sided", "/materials/0/doubleSided", 1, "material-value"),
            ("bad-emission", "/materials/0/emissiveFactor", [1, 1, 3], "material-value"),
            ("image-conflict", "/images/0/bufferView", 0, "image-source"),
            ("undeclared", "/materials/0/extensions", {"VENDOR_gloss": {}}, "extensions"),
            ("sparse", "/accessors/0/sparse", {}, "unsupported-feature"),
            ("animation", "/animations", [{}], "unsupported-feature"),
            ("skinning", "/skins", [{}], "unsupported-feature"),
            ("morph", "/meshes/0/primitives/0/targets", [{}], "unsupported-feature"),
            ("bad-material-list", "/materials/0", False, "structure"),
            ("excessive-count", "/accessors/0/count", 2**40, "limit")):
        doc = document()
        obj = doc
        *steps, key = path[1:].split("/")
        for step in steps:
            obj = obj[int(step)] if isinstance(obj, list) else obj[step]
        obj[int(key) if isinstance(obj, list) else key] = value
        yield Case(name + ".gltf", encode(doc), (code, path))
