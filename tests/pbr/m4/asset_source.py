"""Bounded source containers and encoded resources for the ASSET-01 fixtures."""

import base64
import binascii
import hashlib
import json
import math
from pathlib import Path
import re
import struct
from urllib.parse import unquote


# Reference corpus budgets, independent of the renderer and any future package limits.
LIMITS = dict(file_bytes=16 << 20, resource_bytes=64 << 20, pixels=16 << 20,
              dimension=8192, entries=65536, elements=1 << 20, json_depth=64)


class Rejection(ValueError):
    def __init__(self, code, at, message):
        super().__init__(message)
        self.code, self.at = code, at


def check(condition, code, at, message):
    if not condition:
        raise Rejection(code, at, message)


def index(value, items, at):
    check(type(value) is int and 0 <= value < len(items), "reference", at,
          f"Expected an index into {len(items)} entries")
    return value


def integer(value, at, *, minimum=0, maximum=0xffffffff):
    check(type(value) is int and value >= minimum, "structure", at, f"Expected an integer >= {minimum}")
    check(value <= maximum, "limit", at, f"Maximum is {maximum}")
    return value


def objects(doc, key, prefix=""):
    at = f"{prefix}/{key}"
    values = doc.get(key, [])
    check(isinstance(values, list) and (values or key not in doc), "structure", at,
          "Expected a nonempty array")
    for i, value in enumerate(values):
        check(isinstance(value, dict), "structure", f"{at}/{i}", "Expected an object")
    return values


def json_object(data):
    def unique(pairs):
        obj = dict(pairs)
        check(len(obj) == len(pairs), "json", "document", "Duplicate JSON field")
        return obj

    def number(text):
        value = float(text)
        check(math.isfinite(value), "json", "document", "Expected finite numbers")
        return int(value) if value.is_integer() else value

    try:
        doc = json.loads(data.decode("utf-8"), object_pairs_hook=unique,
                         parse_float=number, parse_constant=number)
    except Rejection:
        raise
    except (ValueError, RecursionError) as error:
        raise Rejection("json", "document", "Invalid UTF-8 JSON") from error
    check(isinstance(doc, dict), "json", "document", "Expected an object")
    return doc


def glb(data):
    check(len(data) >= 12, "glb-header", "header", "Truncated GLB header")
    magic, version, size = struct.unpack_from("<4sII", data)
    check(magic == b"glTF", "glb-header", "header.magic", "Expected glTF magic")
    check(version == 2, "glb-header", "header.version", "Expected GLB version 2")
    check(size == len(data), "glb-header", "header.length", "Length differs from file size")
    pos, count = 12, 0
    document = binary = None
    while pos < size:
        at = f"chunks[{count}]"
        check(count < LIMITS["entries"], "limit", at, "Too many chunks")
        check(size - pos >= 8, "chunk-length", at, "Truncated chunk header")
        length, kind = struct.unpack_from("<I4s", data, pos)
        pos += 8
        check(length % 4 == 0 and length <= size - pos, "chunk-length", at,
              "Expected an aligned chunk within the file")
        if count == 0:
            check(kind == b"JSON", "chunk-order", at, "Expected JSON first")
            text = data[pos:pos + length]
            check(text.rstrip(b" ").endswith(b"}"), "json", "document", "Expected space-padded JSON")
            document = json_object(text)
        elif kind == b"BIN\0":
            check(count == 1, "chunk-order", at, "BIN must be second")
            binary = memoryview(data)[pos:pos + length]
        else:
            # Unknown extension chunks have already passed the range checks.
            check(kind != b"JSON", "chunk-order", at, "Duplicate JSON chunk")
        count += 1
        pos += length
    check(document is not None, "chunk-order", "chunks[0]", "Missing JSON chunk")
    return document, binary


def read_file(path, limit, at, kind):
    try:
        if path.is_file():
            check(path.stat().st_size <= limit, "limit", at, f"File exceeds {limit} bytes")
            with path.open("rb") as stream:
                data = stream.read(limit + 1)
            check(len(data) <= limit, "limit", at, f"File exceeds {limit} bytes")
            return data
    except OSError:
        pass
    raise Rejection("missing-" + kind, at, f"Missing or unreadable {kind} {path.name!r}")


def read_container(source):
    data = read_file(source, LIMITS["file_bytes"], "document", "asset")
    if source.suffix.lower() == ".glb":
        return glb(data)
    check(source.suffix.lower() == ".gltf", "container", "document", "Expected .gltf or .glb")
    return json_object(data), None


def relative(root, value, at):
    message = "Expected a relative file within the asset root"
    check(not re.search(r"%(?![0-9a-fA-F]{2})", value), "resource-path", at, message)
    try:
        name = unquote(value, errors="strict")
        check(name and not re.search(r"[:\\?#\x00-\x1f]", name)
              and not Path(name).is_absolute() and ".." not in Path(name).parts,
              "resource-path", at, message)
        path = (root / name).resolve()
        check(path.is_relative_to(root), "resource-path", at, message)
        return path
    except (UnicodeError, RuntimeError, OSError) as error:
        raise Rejection("resource-path", at, message) from error


def resource(root, obj, kind, at, remaining):
    value = obj.get("uri")
    check(isinstance(value, str) and value, "missing-" + kind, at, f"Missing {kind} URI")
    if not value.startswith("data:"):
        return read_file(relative(root, value, at), remaining, at, kind), None
    mime, sep, body = value[5:].partition(";base64,")
    allowed = (("application/octet-stream", "application/gltf-buffer") if kind == "buffer"
               else ("image/png", "image/jpeg"))
    check(sep and mime in allowed and body, "data-uri", at, f"Expected base64 {kind} data")
    check(len(body) <= 4 * ((remaining + 2) // 3), "limit", at, "Resource budget exceeded")
    try:
        raw = base64.b64decode(body, validate=True)
    except (ValueError, binascii.Error) as error:
        raise Rejection("data-uri", at, "Invalid base64") from error
    check(len(raw) <= remaining, "limit", at, "Resource budget exceeded")
    return raw, mime


def buffer_views(root, doc, binary):
    remaining = LIMITS["resource_bytes"]
    buffers = []
    for i, obj in enumerate(objects(doc, "buffers")):
        at = f"/buffers/{i}"
        size = integer(obj.get("byteLength"), at + "/byteLength", minimum=1, maximum=remaining)
        if i == 0 and binary is not None and "uri" not in obj:
            check(0 <= len(binary) - size <= 3, "buffer-length", at, "BIN length differs from buffer")
            check(not any(binary[size:]), "bin-padding", at, "Expected zero BIN padding")
            raw, binary = binary[:size], None
        else:
            raw, _ = resource(root, obj, "buffer", at + "/uri", remaining)
            check(len(raw) == size, "buffer-length", at + "/uri", f"Expected exactly {size} bytes")
        remaining -= size
        buffers.append(memoryview(raw))
    check(binary is None, "unbound-bin", "/buffers/0", "BIN requires a URI-less first buffer")

    views = []
    for i, obj in enumerate(objects(doc, "bufferViews")):
        at = f"/bufferViews/{i}"
        buf = buffers[index(obj.get("buffer"), buffers, at + "/buffer")]
        offset = integer(obj.get("byteOffset", 0), at + "/byteOffset")
        size = integer(obj.get("byteLength"), at + "/byteLength", minimum=1)
        check(offset <= len(buf) and size <= len(buf) - offset, "view-range", at,
              "View must fit the declared buffer without padding")
        views.append(buf[offset:offset + size])
    return views, remaining


def fingerprint(raw):
    return {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def dimensions(data, at):
    # Check signatures and pixel budgets only. Pixel decoding belongs to ASSET-03.
    if len(data) >= 33 and data[:16] == b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR":
        return "image/png", *struct.unpack_from(">II", data, 16)
    if data[:3] == b"\xff\xd8\xff":
        pos = 2
        while pos + 4 <= len(data) and data[pos] == 0xff:
            marker, size = struct.unpack_from(">BH", data, pos + 1)
            if marker == 0xda or size < 2 or size > len(data) - pos - 2:
                break
            if marker in (0xc0, 0xc1, 0xc2) and size >= 8:
                height, width = struct.unpack_from(">HH", data, pos + 5)
                return "image/jpeg", width, height
            pos += size + 2
    raise Rejection("image-format", at, "Expected PNG or JPEG dimensions")


def images(root, doc, views, remaining):
    pixels = LIMITS["pixels"]
    result = []
    for i, obj in enumerate(objects(doc, "images")):
        at = f"/images/{i}"
        check(("uri" in obj) != ("bufferView" in obj), "image-source", at + "/bufferView",
              "Supply exactly one of uri and bufferView")
        if "uri" in obj:
            raw, mime = resource(root, obj, "image", at + "/uri", remaining)
            remaining -= len(raw)
        else:
            check("mimeType" in obj, "image-format", at + "/mimeType", "View images need a MIME type")
            raw = views[index(obj["bufferView"], views, at + "/bufferView")]
            mime = None
        actual, w, h = dimensions(raw, at)
        check(mime in (None, actual) and obj.get("mimeType", actual) == actual,
              "image-format", at, f"Declared type differs from {actual} bytes")
        check(0 < w <= LIMITS["dimension"] and 0 < h <= LIMITS["dimension"] and w * h <= pixels,
              "limit", at, "Invalid dimensions or pixel budget exceeded")
        pixels -= w * h
        result.append(dict(mimeType=actual, width=w, height=h, **fingerprint(raw)))
    return result
