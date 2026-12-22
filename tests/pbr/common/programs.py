"""Build and stage named Metal programs. The launcher pins the complete manifest."""

import hashlib
import json
from pathlib import Path
import re
import shutil
import struct

from dev_macos import BGFX, DEPENDENCIES, UPSTREAM, command, output, sha256, shaderc
from sample_macos import require


PINS = dict(bgfx=UPSTREAM, **DEPENDENCIES)
PROFILE = dict(schema=1, renderer="Metal", profile="metal", platform="osx", format=14, pins=PINS)
STAGES = ("vertex", "fragment")


PUNCTUAL_NAMES = ("punctual", "punctual-environment")
SURFACE_NAMES = ("surface", "linear", "swapped", "environment") + PUNCTUAL_NAMES
VECTORS = ("u_pbrPaint", "u_pbrMaterial", "u_pbrEye", "u_pbrLight", "u_pbrLux", "u_pbrSky")
SAMPLERS = ("s_pbrBase", "s_pbrData", "s_pbrBasis")
ENVIRONMENT_VECTORS = VECTORS + ("u_pbrRotation", "u_pbrSun", "u_pbrPeak")
CUBES = ("s_pbrSource", "s_pbrIrradiance", "s_pbrSpecular")
ENVIRONMENT_SAMPLERS = SAMPLERS + CUBES + ("s_pbrCompact",)


def surface_bindings(stage, bindings, source, environment, punctual=False):
    # v14 stores type, num, regIndex, regCount, texComponent, texDimension, texFormat.
    # Metal's sampler records do not encode slots. Check the emitted arguments too.
    if stage == "vertex":
        expected = {"u_modelViewProj": [4, 1, 0, 4, 0, 0, 0], "u_model": [4, 1, 64, 4, 0, 0, 0]}
        declarations = ["float4x4 u_modelViewProj;", "float4x4 u_model[1];"]
        textures = ()
    else:
        vectors = ENVIRONMENT_VECTORS if environment else VECTORS
        textures = ENVIRONMENT_SAMPLERS if environment else SAMPLERS
        offset = 64 if environment else 0
        expected = {name: [2, 1, offset+16*i, 1, 0, 0, 0] for i, name in enumerate(vectors)}
        if environment:
            expected["u_view"] = [4, 1, 0, 4, 0, 0, 0]
        expected.update({name: [0, 0, 0, 0, 0, 4 if name in CUBES else 2, 0] for name in textures})
        declarations = (["float4x4 u_view;"] if environment else []) + [f"float4 {name};" for name in vectors]
        if punctual:
            expected["u_pbrLocal"] = [2, 24, offset + 16*len(vectors), 24, 0, 0, 0]
            declarations.append("float4 u_pbrLocal[24];")
    require(bindings == expected, f"surface {stage} binding records mismatch: {bindings}")
    globals_block = "struct _Global\n{\n" + "".join(f"    {line}\n" for line in declarations) + "};"
    args = ["xlatMtlMain_in in [[stage_in]]", "constant _Global& _mtl_u [[buffer(0)]]"]
    for i, name in enumerate(textures):
        dimension = "cube" if name in CUBES else "2d"
        args.append(f"texture{dimension}<float> {name} [[texture({i})]]")
    args.extend(f"sampler {name}Sampler [[sampler({i})]]" for i, name in enumerate(textures))
    signature = f"{stage} xlatMtlMain_out xlatMtlMain(" + ", ".join(args) + ")"
    require(globals_block.encode() in source and signature.encode() in source.splitlines(),
            f"surface {stage} Metal binding declarations mismatch")


def inspect_stage(data, stage, name=None):
    magic = b"VSH" if stage == "vertex" else b"FSH"
    require(26 <= len(data) <= 0xffffffff and data[:4] == magic + b"\x0e",
            f"expected format 14 {stage}")
    incoming, outgoing = struct.unpack_from("<II", data, 4)
    bindings = {}
    fragment = 0x10 if stage == "fragment" else 0
    offset = 22
    for _ in range(int.from_bytes(data[20:22], "little")):
        require(offset < len(data), "truncated uniform")
        length = data[offset]
        offset += 1
        require(length and offset + length + 11 <= len(data), "invalid binding length")
        key = data[offset:offset+length].decode("ascii")
        offset += length
        kind, *fields = struct.unpack_from("<BHHHBBH", data, offset)
        offset += 11
        require("\0" not in key and kind & 0x10 == fragment, "invalid binding name or stage")
        if kind & 0x0f == 1:  # UniformType::End tags are not real bindings.
            continue
        require(key not in bindings, "duplicate binding")
        bindings[key] = [kind ^ fragment, *fields]
    start = offset + 4
    end = start + int.from_bytes(data[offset:start], "little")
    require(end + 4 <= len(data) and data[end] == 0 and end + 4 + 2*data[end + 1] == len(data),
            "invalid Metal payload length")
    source = data[start:end]
    require(re.search(rb"^" + stage.encode() + rb" \w+ xlatMtlMain\(", source, re.M)
            and b"\0" not in source, f"missing {stage} entry")
    if name in SURFACE_NAMES:
        require(data[12:20] == bytes(8), "unexpected raw surface bindings")
        surface_bindings(stage, bindings, source, name in ("environment", "punctual-environment"),
                         name in PUNCTUAL_NAMES)
    # v14 hashes the varying names, not their types. Compare actual MSL locations too.
    fields = re.findall(rb"^\s*(float[234]?) \w+ \[\[user\(locn(\d+)\)\]\];", source, re.M)
    layout = {loc.decode(): kind.decode() for kind, loc in fields}
    require(layout and len(layout) == len(fields) == source.count(b"[[user("),
            "unsupported Metal varying layout")
    return dict(bindings=bindings, input_hash=incoming, output_hash=outgoing, layout=layout, bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(), msl_bytes=len(source),
                msl_sha256=hashlib.sha256(source).hexdigest())


def validate_pair(vertex, fragment, name=None):
    vs = inspect_stage(vertex, "vertex", name)
    fs = inspect_stage(fragment, "fragment", name)
    require(vs["input_hash"] == 0 and vs["output_hash"]
            and vs["output_hash"] == fs["input_hash"] and vs["layout"] == fs["layout"],
            "Metal varying mismatch")
    return dict(vertex=vs, fragment=fs)


def relative(path):
    return (BGFX / path).resolve(strict=True).relative_to(BGFX)


def compile_programs(dest: Path, build_id: str, specs: dict, report: dict):
    tool = shaderc()
    compiler = dict(version=output(tool, "--version"), sha256=sha256(tool),
                    linked=output("otool", "-L", tool).splitlines()[1:])
    commit = output("git", "--no-optional-locks", "-C", BGFX, "rev-parse", "HEAD")
    for repo, pin in DEPENDENCIES.items():
        head = output("git", "--no-optional-locks", "-C", BGFX.parent / repo, "rev-parse", "HEAD")
        require(head == pin, f"unexpected {repo} checkout")
    require(specs and len({n.lower() for n in specs}) == len(specs), "missing or duplicate programs")
    folder = dest.resolve() / "metal"
    folder.mkdir(parents=True)
    entries = {}
    for name, (vertex, fragment, varying, defines) in sorted(specs.items()):
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,96}", name), "invalid program name")
        require(all(re.fullmatch(r"[A-Za-z_]\w*=[-+.\w]+", d, re.ASCII) for d in defines),
                "expected NAME=value definitions")
        varying = relative(varying)
        pair = {}
        for stage, source in zip(STAGES, (vertex, fragment)):
            source = relative(source)
            binary = folder / f"{name}.{stage}.bin"
            flags = ["-f", str(source), "--type", stage, "--platform", "osx", "-p", "metal",
                     "--varyingdef", str(varying), "--depends"]
            for include in dict.fromkeys(("src", "shaders/pbr", str(source.parent))):
                flags.extend(["-i", include])
            if defines:
                flags.extend(["--define", ";".join(defines)])
            initial = {str(p): sha256(BGFX / p) for p in (source, varying)}
            command(BGFX, folder.parent / f"{binary.name}.log", tool, *flags, "-o", binary)
            depfile = binary.with_suffix(".bin.d").rename(folder.parent / f"{binary.name}.d")
            lines = depfile.read_text().replace("\\", "").splitlines()[1:]
            deps = {relative(s.strip()) for s in lines if s.strip()}
            require(varying in deps and Path("src/bgfx_shader.sh") in deps, "missing shader dependency")
            inputs = {str(p): sha256(BGFX / p) for p in sorted(deps | {source})}
            require(initial.items() <= inputs.items(), "shader source changed")
            pair[stage] = dict(stage=stage, source=str(source), inputs=inputs, file=binary.name,
                               flags=flags, defines=list(defines), varying=str(varying),
                               varying_sha256=inputs[str(varying)])
        metadata = validate_pair(*[(folder / pair[s]["file"]).read_bytes() for s in STAGES], name=name)
        for stage in STAGES:
            pair[stage].update(metadata[stage])
        entries[name] = pair
    for pair in entries.values():
        for entry in pair.values():
            for path, digest in entry["inputs"].items():
                require(sha256(BGFX / path) == digest, f"shader dependency changed: {path}")
    require(sha256(tool) == compiler["sha256"], "compiler changed")
    pack = dict(PROFILE, build_id=build_id, commit=commit, shaderc=compiler, entries=entries)
    manifest = folder / "manifest.json"
    manifest.write_text(json.dumps(pack, indent=2, sort_keys=True) + "\n")
    report.update(programs=pack, programs_sha256=sha256(manifest))


def check_folder(folder, report):
    path = folder / "manifest.json"
    pack = report["programs"]
    require(sha256(path) == report["programs_sha256"] and json.loads(path.read_bytes()) == pack
            and all(pack.get(k) == v for k, v in PROFILE.items()), "unexpected Metal manifest")
    files = {path.name}
    for name, pair in pack["entries"].items():
        filenames = [f"{name}.{s}.bin" for s in STAGES]
        files.update(filenames)
        metadata = validate_pair(*[(folder / f).read_bytes() for f in filenames], name=name)
        for stage, filename in zip(STAGES, filenames):
            entry = pair[stage]
            require(entry["file"] == filename and entry["stage"] == stage
                    and all(entry.get(k) == v for k, v in metadata[stage].items()),
                    f"changed Metal stage {filename}")
    require({p.name for p in folder.iterdir()} == files
            and all(not p.is_symlink() for p in folder.iterdir()), "unexpected Metal runtime files")


def stage_programs(dest: Path, cwd: Path, report: dict) -> dict:
    check_folder(dest / "metal", report)
    shutil.copytree(dest / "metal", cwd / "metal")
    check_folder(cwd / "metal", report)
    return {"PBR_PROGRAMS_SHA256": report["programs_sha256"]}


def verify_programs(host_doc, report):
    require(host_doc.get("programs_sha256") == report["programs_sha256"]
            and host_doc.get("programs_loaded") == sorted(report["programs"]["entries"])
            and all(host_doc.get(k) == report["programs"][k] for k in ("commit", "build_id")),
            "sample program identity mismatch")
