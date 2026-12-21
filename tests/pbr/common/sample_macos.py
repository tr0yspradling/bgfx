"""Compile package-only Metal samples and check noninteractive host reports."""

import json
from pathlib import Path
import re
import shlex

from dev_macos import BGFX, audit, command, libraries, link_args, listing, package_lock, sha256, verify_package


EXPECTED = {"PBR_EXPECT_BUILD": "build_id", "PBR_EXPECT_COMMIT": "commit",
            "PBR_EXPECT_COMPATIBILITY": "compatibility"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def dependencies(depfile, source, package, manifest):
    # -MT sample fixes the target even when the output path contains spaces.
    rule = depfile.read_text().replace("\\\n", " ")
    require(rule.startswith("sample:"), "missing sample dependency rule")
    files = {Path(name.replace("$$", "$")).resolve(strict=True)
             for name in shlex.split(rule[len("sample:"):])}
    include = package / "include"
    require({source, include / "bgfx/bgfx.h", include / "bgfx/pbr.h"} <= files,
            "missing package headers or sample source")
    result = {}
    for path in sorted(files):
        digest = sha256(path)
        if path.is_relative_to(include):
            require(manifest["sha256"].get(str(path.relative_to(package))) == digest,
                    f"unexpected package header {path}")
        else:
            for repo in ("bgfx", "bx", "bimg"):
                root = BGFX.parent / repo
                require(not any(path.is_relative_to(root / sub) for sub in ("include", "src")),
                        f"checkout header outside package: {path}")
        result[str(path)] = digest
    return result


@package_lock()
def build_sample(folder: Path, package: Path, source: Path, report: dict, defines: dict = None) -> Path:
    folder, package, source = folder.resolve(), package.resolve(), source.resolve(strict=True)
    manifest = verify_package(package)
    mode = manifest["inputs"]["mode"]
    names = libraries(mode)
    config = (["-O0", "-g", "-D_DEBUG", "-DBX_CONFIG_DEBUG=1"] if mode == "Debug"
              else ["-O2", "-DNDEBUG", "-DBX_CONFIG_DEBUG=0"])
    identity = {key: manifest[key] for key in EXPECTED.values()}
    macros = {name: identity[key] for name, key in EXPECTED.items()}
    for name, value in (defines or {}).items():
        require(isinstance(name, str) and re.fullmatch("[A-Za-z_][A-Za-z_0-9]*", name)
                and name not in macros and isinstance(value, str) and "\0" not in value,
                f"invalid or reserved sample definition {name}")
        macros[name] = value
    flags = [f"-D{k}={json.dumps(v, ensure_ascii=False)}" for k, v in macros.items()]
    folder.mkdir(parents=True, exist_ok=True)
    obj, depfile = folder / "sample.o", folder / "sample.d"
    command(folder, folder / "compile.log", "xcrun", "clang++", "-arch", "arm64",
            *config, "-std=c++20", "-fobjc-arc",
            "-Wall", "-Wextra", "-Werror", "-fno-exceptions", "-fno-rtti",
            "-I", package / "include", *flags, "-MMD", "-MF", depfile, "-MT", "sample",
            "-c", source, "-o", obj)
    inputs = dependencies(depfile, source, package, manifest)
    libs = [package / name for name in names]
    command(folder, folder / "link.log", *link_args(obj, libs, folder))
    members = listing(folder / "members.txt", "ar", "-t", libs[0])
    symbols = listing(folder / "symbols.txt", "nm", "-U", libs[0])
    result = audit(libs[0], members, symbols, (folder / "link.map").read_text(errors="replace"),
                   amalgamated=False, enabled=True)
    probe = folder / "probe"
    report.setdefault("source_sha256", {}).update(inputs)
    report.update(package=identity, probe_sha256=sha256(probe), link_audit=result,
                  library_sha256={name: manifest["sha256"][name] for name in names})
    return probe


def validate_host(doc: dict, report: dict):
    """Check host evidence after shutdown. Per-scene draw and capture checks are separate."""
    require(isinstance(doc, dict), "invalid host report")
    for key in EXPECTED.values():
        require(isinstance(doc.get(key), str) and doc[key] and doc[key] == report["package"][key],
                f"runtime package mismatch: {key}")
    supported = doc.get("supported")
    require(isinstance(supported, list) and all(isinstance(s, str) for s in supported)
            and len(set(supported)) == len(supported) and "Metal" in supported
            and "Direct3D 12" not in supported and doc.get("fallback") is False
            and doc.get("requested") == doc.get("actual") == "Metal", "unexpected renderer")
    require(doc.get("success") is True and doc.get("device_healthy") is True,
            "sample failed or lost the Metal device")
    for key, value in (("init_count", 1), ("shutdown_count", 1), ("vendor", 0x106b),
                       ("flags", 0), ("color_space", 5)):  # SwapChain default ColorSpace::Count
        require(type(doc.get(key)) is int and doc[key] == value, f"unexpected {key}")
    require(doc.get("device") == report["hardware"]["model"]
            and type(doc.get("family")) is int and doc["family"] >= 1004
            and type(doc.get("registry")) is int and doc["registry"] > 0, "wrong Apple adapter")
    if "inventory" in report:
        require(doc["registry"] == report["inventory"]["default"]["registry_id"],
                "wrong Metal registry ID")
    ids = doc.get("frame_ids")
    require(isinstance(ids, list) and ids and all(type(i) is int and 0 <= i < 2**32 for i in ids)
            and all(b == a + 1 for a, b in zip(ids, ids[1:])), "invalid host frame sequence")
    caps = doc.get("caps")
    require(isinstance(caps, dict) and caps.get("origin_bottom") is False
            and caps.get("homogeneous") is False, "unexpected Metal conventions")
    for key in ("supported", "max_views", "max_texture", "max_samplers",
                "rgba16f", "rgba32f", "d24s8", "format"):
        require(type(caps.get(key)) is int and caps[key] >= int(key != "rgba32f"),
                f"invalid capability: {key}")
    require(caps["max_views"] > 50 and caps["format"] == 80  # MTLPixelFormatBGRA8Unorm
            and caps["rgba16f"] & 0x1001 == 0x1001 and caps["d24s8"] & 0x1000,
            "missing required views, surface or attachment support")
