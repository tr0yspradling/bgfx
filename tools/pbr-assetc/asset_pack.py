"""Finalize checked core glTF streams into a deterministic prepared scene."""

import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys

SUITE = Path(__file__).resolve().parents[2] / "tests/pbr/m4"
sys.path.insert(0, str(SUITE))
from build_asset_macos import ENV, RECEIPT, TOOL, build, sha256
from mesh_input import core_glb
from asset_source import Rejection

VERSIONS = dict(schema=1, material=1, coordinates=1, diffuse=2, specular=2,
                basis=2, sampler=2, profile=1, compact=1, payloads=5)
STRIDES = dict(vertices=72, indices=4, primitives=56, instances=80,
               materials=172, views=24, mips=16, pixels=16)
PREFIX = struct.Struct("<10I")


def finalize(raw):
    if len(raw) < PREFIX.size:
        raise ValueError("Missing section lengths")
    selected, *lengths = PREFIX.unpack_from(raw)
    payload = memoryview(raw)[PREFIX.size:]
    # A scene with no selected light instances retains the original eight sections.
    schema = 2 if lengths[-1] else 1
    strides = STRIDES.copy()
    if schema == 2:
        strides["lights"] = 56
    else:
        lengths.pop()
    directory_end = 64 * (1 + len(strides))
    total = directory_end + len(payload)
    if sum(lengths) != len(payload) or total > 256 << 20:
        raise ValueError("Invalid section lengths")
    directory = bytearray(struct.pack("<8s14I", b"PBRASSET", schema, total, len(lengths),
                                      selected, *VERSIONS.values()))
    sections = {}
    generated = []
    start = 0
    for i, (name, stride) in enumerate(strides.items(), 1):
        length = lengths[i - 1]
        count, remainder = divmod(length, stride)
        if remainder or (i <= 5 and not count) or (name == "views" and count > 256):
            raise ValueError("Invalid section size for " + name)
        body = payload[start:start + length]
        digest = hashlib.sha256(body).digest()
        if name == "primitives":
            for mesh, ordinal, _, flags, *_ in struct.iter_unpack("<8I6f", body):
                if flags & 96:
                    generated.append(dict(mesh=mesh, primitive=ordinal, normal=bool(flags & 32),
                                          tangent=bool(flags & 64)))
        offset = directory_end + start
        directory.extend(struct.pack("<8I32s", i, 1, 1, offset, length, count, stride, 0, digest))
        sections[name] = dict(id=i, version=1, required=True, offset=offset, length=length,
                              count=count, stride=stride, sha256=digest.hex())
        start += length
    data = bytes(directory) + payload
    return data, dict(schema=schema, scene=selected, sections=sections, generated=generated,
                      lighting=VERSIONS.copy(), bytes=total, sha256=hashlib.sha256(data).hexdigest(),
                      vertex_layout="float32 position3 normal3 tangent4 uv0_2 uv1_2 color4",
                      pixels="RGBA32F linear RGB and straight alpha, linear data, signed normal XYZ")


def prepare(source: Path, scene=None, tool=TOOL):
    source_hash = sha256(source)
    core, warnings = core_glb(source, scene, pixels=True, lights=True)
    if sha256(source) != source_hash:
        raise ValueError("Source changed while preparing core glTF")
    tool_hash = sha256(tool)
    result = subprocess.run([tool, "--sections"], input=core, capture_output=True, env=ENV)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace").strip() or "Section preparation failed")
    if sha256(tool) != tool_hash:
        raise ValueError("Compiler changed while preparing sections")
    data, manifest = finalize(result.stdout)
    manifest.update(source_sha256=source_hash, core_sha256=hashlib.sha256(core).hexdigest(),
                    tool_sha256=tool_hash, warnings=warnings, options=dict(scene=scene),
                    scripts={path.name: sha256(path) for path in
                             (Path(__file__), SUITE / "mesh_input.py", SUITE / "asset_source.py",
                              SUITE / "asset_schema.py")})
    if tool == TOOL:
        receipt = json.loads(RECEIPT.read_text())
        if receipt["sha256"] != tool_hash:
            raise ValueError("Compiler differs from build receipt")
        config = receipt["config"]
        manifest.update(checkout=config["checkout"], pins=config["pins"],
                        dependencies=config["dependencies"], codecs=config["recipe"]["codecs"])
    return data, manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path, help="new output directory")
    parser.add_argument("--scene", type=int)
    args = parser.parse_args()
    try:
        build()
        data, manifest = prepare(args.source, args.scene)
        text = json.dumps(manifest, sort_keys=True, indent=2, allow_nan=False) + "\n"
        args.destination.mkdir()
        with (args.destination / "scene.bin").open("xb") as stream:
            stream.write(data)
        with (args.destination / "manifest.json").open("x", encoding="utf-8") as stream:
            stream.write(text)
    except Rejection as error:
        parser.error(f"{error.code} at {error.at}: {error}")
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
