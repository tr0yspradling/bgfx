"""Build the three FRAME-01 Metal variants with the verified M0 host tool."""

import hashlib
import json
from pathlib import Path
import re
import struct
import zipfile

from build_macos import DEPENDENCIES, OUTPUT, command
from package_id import UPSTREAM
from renderer_macos import FIXTURE, require
from run import BGFX, output, sha256


SOURCES = FIXTURE.parent / "shaders"
VARYING = SOURCES / "varying.def.sc"
INCLUDE = Path("src/bgfx_shader.sh")
VARIANTS = {
    "vertex": ("vertex", "clip-uv"),
    "textured": ("fragment", "linear-texture"),
    "present": ("fragment", "luminance-srgb"),
}


def compiler(archive, digest, report):
    require(sha256(archive) == digest, "M0 ZIP digest mismatch")
    with zipfile.ZipFile(archive) as z:
        prior = json.loads(z.read("evidence/M0/shader-smoke/manifest.json"))
    tool = archive.parent / "ord/bgfx" / OUTPUT / "shadercRelease"
    require(prior["source_pins"] == dict(bgfx=UPSTREAM, **DEPENDENCIES)
            and prior["row"] == "ord" and prior["profile"] == "metal"
            and sha256(tool) == prior["compiler"]["sha256"]
            and sha256(INCLUDE) == prior["inputs"][str(INCLUDE)]["sha256"],
            "M0 compiler, pins or shader include mismatch")
    version = output(tool, "--version")
    require(version == prior["version"] and "1.19.178" in version, "unexpected shaderc version")
    report["shaderc"] = dict(path=str(tool), version=version, pins=prior["source_pins"],
                             linked=output("otool", "-L", tool).splitlines()[1:],
                             archive=str(archive), archive_sha256=digest, **prior["compiler"])
    return tool


def inspect_metal(data, role):
    """The pinned writer stores length-prefixed MSL after its uniform table."""
    stage, _ = VARIANTS[role]
    magic = {"vertex": b"VSH", "fragment": b"FSH"}[stage]
    require(len(data) >= 26 and data[:4] == magic + b"\x0e", f"expected {stage} format 14")
    incoming, outgoing = struct.unpack_from("<II", data, 4)
    offset = 22
    for _ in range(int.from_bytes(data[20:22], "little")):
        require(offset < len(data), "truncated uniform")
        offset += 12 + data[offset]
    start = offset + 4
    end = start + int.from_bytes(data[offset:start], "little")
    require(end + 4 <= len(data) and data[end] == 0
            and end + 4 + 2 * data[end + 1] == len(data), "invalid Metal payload length")
    source = data[start:end]
    require(re.search(rb"^" + stage.encode() + rb" \w+ xlatMtlMain\(", source, re.M)
            and b"\0" not in source, f"missing Metal {stage} entry")
    # The v14 hashes cover names. Also check the actual pinned Metal layout.
    name = b"_entryPointOutput_v_sampleUV" if stage == "vertex" else b"v_sampleUV"
    require(b"float2 " + name + b" [[user(locn0)]];" in source, "wrong Metal UV interface")
    if stage == "fragment":
        sampler = b"s_linearInput" if role == "textured" else b"s_linearHDR"
        require(sampler + b" [[texture(0)]]" in source and sampler + b"Sampler [[sampler(0)]]" in source,
                f"wrong Metal texture or sampler for {role}")
    return dict(input_hash=incoming, output_hash=outgoing, bytes=len(data),
                msl_bytes=len(source), msl_sha256=hashlib.sha256(source).hexdigest())


def compile_pack(tool, evidence, build, report):
    folder = evidence / "metal"
    folder.mkdir()
    varying = sha256(VARYING)
    entries = {}
    for role, (stage, variant) in VARIANTS.items():
        source = SOURCES / (role + ".sc")
        binary = folder / (role + ".bin")
        inputs = {str(f): sha256(f) for f in (source, VARYING, INCLUDE)}
        command(BGFX, evidence / (role + ".log"), tool, "-f", source, "-o", binary,
                "--type", stage, "--platform", "osx", "-p", "metal", "-i", "src",
                "--varyingdef", VARYING, "--depends")
        depfile = folder / (binary.name + ".d")
        deps = {Path(s.strip()) for s in depfile.read_text().replace("\\", "").splitlines()[1:] if s.strip()}
        depfile.rename(evidence / depfile.name)
        require(deps == {VARYING, INCLUDE} and sha256(VARYING) == varying
                and all(sha256(f) == h for f, h in inputs.items()), f"{role} inputs changed")
        report["source_sha256"].update(inputs)
        entries[role] = dict(file=binary.name, stage=stage, variant=variant, defines=[],
                             source=str(source), inputs=inputs, varying_sha256=varying,
                             sha256=sha256(binary), **inspect_metal(binary.read_bytes(), role))
    interface = entries["vertex"]["output_hash"]
    require(interface and entries["vertex"]["input_hash"] == 0
            and interface == entries["textured"]["input_hash"] == entries["present"]["input_hash"],
            "shader varying mismatch")
    require(len({e["sha256"] for e in entries.values()}) == 3, "identical shader variants")
    require(sha256(tool) == report["shaderc"]["sha256"], "shaderc changed during compilation")
    pack = dict(schema=1, renderer="Metal", profile="metal", platform="osx", format=14,
                build_id=build["build_id"], shaderc_sha256=sha256(tool), varying=str(VARYING),
                varying_sha256=varying, entries=entries)
    manifest = folder / "manifest.json"
    manifest.write_text(json.dumps(pack, indent=2) + "\n")
    report.update(shader_pack=pack, manifest_sha256=sha256(manifest))
    return folder
