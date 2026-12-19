"""M0 Windows x64 build matrix. Run via win.ps1 to select the VS 2022 developer shell."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import shutil
import sys
from xml.etree import ElementTree

from baseline import (CORE, GENIE, HERE, ROOT, Log, digest, extract, file_id, inventory,
                      require, run_dir, utc, verify, write_json)

EXAMPLES = ["example-01-cubes", "example-18-ibl", "example-25-c99"]
# Each generator invocation gets its own immutable snapshot, even across configurations.
FULL = ("ref", "ord", "fulldbg")
AMALGAMATED = ("amg", "adbg", "minimal")
ROWS = (*FULL, "dbg", *AMALGAMATED, "direct", "directdbg", "combined", "stress")
PROJECTS = Path(".build/projects/vs2022")
BIN = Path(".build/win64_vs2022/bin")


def config(row):
    return "Debug" if row.endswith("dbg") else "Release"


def toolchain(log):
    log.call("host-info", ["pwsh", "-NoProfile", "-File", HERE / "host.ps1"], log.root)
    host = json.loads((log.logs / "host-info.log").read_text(encoding="utf-8-sig"))
    require(host["architecture"] == "x64", "not in x64 developer shell")
    cl = next(x for x in host["tools"] if x["name"].lower() == "cl.exe")
    require(tuple(map(int, cl["version"].split(".")[:2])) >= (19, 35), "MSVC 19.35+ required")
    genie = ROOT / "bx/tools/bin/windows/genie.exe"
    # GENie 1203 prints its banner and exits 1 for --version. Generation must still exit 0.
    probe = log.call("genie-version", [genie, "--version"], log.root, expected=(0, 1))
    banner = (log.logs / "genie-version.log").read_text(encoding="utf-8").strip()
    host["genie"] = {"version": banner, "banner_exit": probe["exit_code"],
                     "path": str(genie), **file_id(genie)}
    require("version 1203" in host["genie"]["version"], "GENie drift")
    host["python"] = {"version": sys.version, "path": sys.executable, **file_id(Path(sys.executable))}
    write_json(log.ev / "toolchains.json", host)


def check_tools(log):
    host = json.loads((log.ev / "toolchains.json").read_text(encoding="utf-8"))
    for item in [*host["tools"], host["python"], host["genie"]]:
        path = Path(item["path"])
        if path.suffix.lower() == ".exe" and path.name not in ("dxc.exe", "genie.exe", "python.exe"):
            require(os.path.samefile(shutil.which(path.name) or path.parent, path),
                    f"tool selection changed: {path.name}")
        require(digest(path) == item["sha256"], f"tool changed during run: {path.name}")
    require(os.path.samefile(sys.executable, host["python"]["path"]), "Python selection changed")
    require(os.environ["WindowsSDKVersion"] == host["sdk"] and os.environ["VCToolsVersion"] == host["toolset"],
            "Windows SDK or toolset changed")


def adapter_check(log, device, label):
    folder = log.root / label
    folder.mkdir()
    log.call(label + "-build", ["cl", "/nologo", "/std:c++20", "/W4", "/WX", "/MT", "/EHsc",
                               HERE / "adapter.cpp", "/Fe:adapter.exe", "d3d12.lib", "dxgi.lib",
                               "user32.lib"], folder)
    log.call(label + "-info", [folder / "adapter.exe", *device], folder)


def generate(log, row, src):
    flags = [] if row == "minimal" else ["--with-shared-lib"]
    if row in AMALGAMATED:
        flags.insert(0, "--with-amalgamated")
    if row == "combined":
        flags.insert(0, "--with-combined-examples")
    elif row != "minimal":
        flags.insert(0, "--with-examples")
    if row in FULL:
        flags.insert(0, "--with-tools")
    tool = src.parent / "bx/tools/bin/windows/genie.exe"
    require(digest(tool) == GENIE["windows"], "wrong generator in snapshot")
    log.call(row + "-genie", [tool, *flags, "vs2022"], src)
    for name in (("bgfx",) if row == "minimal" else ("bgfx", "bgfx-shared-lib")):
        path = src / PROJECTS / (name + ".vcxproj")
        xml = ElementTree.parse(path)
        # GENie leaves excluded sources visible to the IDE. Inspect the active x64 row.
        target = f"'{config(row)}|x64'"
        units = [item.attrib["Include"] for item in xml.findall(".//{*}ClCompile[@Include]")
                 if not any(child.text == "true" and target in child.get("Condition", target)
                            for child in item.findall("{*}ExcludedFromBuild"))]
        amalgamation = [p for p in units if p.endswith("\\amalgamated.cpp")]
        if row in AMALGAMATED:
            require(len(units) == len(amalgamation) == 1, "expected just the amalgamation")
        else:
            require(not amalgamation and any(s.endswith("\\bgfx.cpp") for s in units), "wrong source list")
        require("stdcpp20" in path.read_text(encoding="utf-8-sig"), "unexpected language level")
        shutil.copyfile(path, log.logs / f"{row}-{name}.vcxproj")


def build(log, row, src, jobs):
    if row == "stress":
        log.call("stress-prepare", [sys.executable, "-B", HERE / "benchmark/prepare.py", src], src)
    generate(log, row, src)
    if row in FULL or row == "combined":
        projects = ["bgfx.sln"]
    elif row == "stress":
        projects = ["example-17-drawstress.vcxproj"]
    elif row == "minimal":
        projects = ["bgfx.vcxproj", "bimg.vcxproj"]
    else:
        projects = [p + ".vcxproj" for p in ("bgfx", "bgfx-shared-lib", *EXAMPLES)]
    for idx, project in enumerate(projects):
        label = row + "-build" + (f"-{idx}" if len(projects) > 1 else "")
        log.call(label, ["msbuild", PROJECTS / project, "/m:4", "/v:minimal", "/nologo",
                         "/p:Configuration=" + config(row), "/p:Platform=x64", "/p:UseMultiToolTask=true",
                         "/p:EnforceProcessCountAcrossBuilds=true", f"/p:MultiProcMaxCount={jobs}",
                         f"/p:CL_MPCount={jobs}", "/nr:false"], src, timeout=10800)


def compile_direct(log, row, src):
    """No generator or prebuilt bgfx library supplies the implementation in this row."""
    cfg = config(row)
    where = src / BIN
    where.mkdir(parents=True)
    for lib in ("bx", "bimg"):
        name = lib + cfg + ".lib"
        ref = log.root / ("dbg" if cfg == "Debug" else "ref") / "bgfx" / BIN / name
        shutil.copyfile(ref, where / name)
        require(digest(ref) == digest(where / name), name + " copy failed")
    options = (["/MTd", "/Od", "/D_DEBUG", "/DBX_CONFIG_DEBUG=1"] if cfg == "Debug"
               else ["/MT", "/O2", "/DNDEBUG", "/DBX_CONFIG_DEBUG=0"])
    includes = ["../bx/include/compat/msvc", "3rdparty", "../bimg/include", "../bx/include",
                "3rdparty/directx-headers/include/directx", "3rdparty/khronos", "include"]
    obj = where / "amalgamated.obj"
    log.call(row + "-compile", ["cl", "/nologo", "/std:c++20", "/Zc:__cplusplus", "/Zc:preprocessor",
                                 "/GR-", "/EHs-c-", "/D_HAS_EXCEPTIONS=0", "/arch:AVX", "/bigobj",
                                 "/D_CRT_SECURE_NO_WARNINGS", "/DWIN32", "/Gy", *options,
                                 *["/I" + p for p in includes], "/c", "src/amalgamated.cpp", "/Fo" + str(obj)], src)
    log.call(row + "-lib", ["lib", "/nologo", "/out:" + str(where / f"bgfx{cfg}.lib"), obj], src)


def check_map(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    counts = {symbol: len(re.findall(r"^\s*[0-9A-Fa-f]{4}:[0-9A-Fa-f]+\s+" + symbol + r"\s",
                                     text, re.MULTILINE)) for symbol in CORE}
    require(all(n == 1 for n in counts.values()), f"expected one public definition of each core symbol: {counts}")
    return counts


def static_probe(log, row):
    src = log.root / row / "bgfx"
    cfg = config(row)
    folder = log.ev / "exports" / row
    folder.mkdir(parents=True, exist_ok=False)
    libs = [src / BIN / (name + cfg + ".lib") for name in ("bgfx", "bimg", "bx")]
    # MSVC has C11 mode. Also compile this same source as ISO C99 with GCC on Linux.
    log.call(row + "-static-link", [
        "cl", "/nologo", "/TC", "/std:c11", "/Zc:preprocessor", "/MTd" if cfg == "Debug" else "/MT",
        "/I" + str(src / "include"), "/I" + str(src.parent / "bx/include"), HERE / "static.c",
        "/Fe:static.exe", "/link", "/MAP:static.map", "/INCREMENTAL:NO", *libs,
        "user32.lib", "gdi32.lib", "psapi.lib", "ole32.lib", "shell32.lib"], folder)
    counts = check_map(folder / "static.map")
    log.call(row + "-static-run", [folder / "static.exe"], folder)
    write_json(folder / "link.json", {"definitions": counts, "libraries": {p.name: digest(p) for p in libs},
                                       "executable": file_id(folder / "static.exe")})


def archive_check(log):
    """Contrast the normal final link with forcing every pinned bx object into the image."""
    for row in ("ord", "amg"):
        libdir = log.root / row / "bgfx" / BIN
        folder = log.ev / "exports" / row
        label = "whole-" + row
        bx = libdir / "bxRelease.lib"
        log.call(label + "-symbols", ["dumpbin", "/nologo", "/symbols", bx], folder)
        dump = (log.logs / (label + "-symbols.log")).read_text(encoding="utf-8", errors="replace")
        names = Counter(re.findall(r"SECT\w+\s+notype\s+\(\)\s+External\s+\|\s+(\S*Base64(?:Writer|Reader)@bx@@\S*)",
                                   dump))
        require(names, "no Base64 functions found in dumpbin output")
        result = log.call(label + "-link", ["link", "/nologo", "/OUT:whole.exe", "/MAP:whole.map",
                          "/INCREMENTAL:NO", "static.obj", libdir / "bgfxRelease.lib", libdir / "bimgRelease.lib",
                          "/WHOLEARCHIVE:" + str(bx), "user32.lib", "gdi32.lib", "psapi.lib", "ole32.lib",
                          "shell32.lib"], folder, expected=(0, 1169) if row == "amg" else (0,))
        if result["exit_code"]:
            diagnostic = (log.logs / (label + "-link.log")).read_text(encoding="utf-8", errors="replace")
            require("LNK2005" in diagnostic and "Base64" in diagnostic, "unexpected link failure")
        else:
            check_map(folder / "whole.map")
            log.call(label + "-run", [folder / "whole.exe"], folder)
        write_json(folder / "whole.json", {"archive": file_id(bx), "functions": names,
                                           "whole_archive_link": result["exit_code"]})
        print(row, "Base64 entries", dict(Counter(names.values())), "whole archive link", result["exit_code"])


def matrix(log):
    rows = {}
    for row in ROWS:
        src = log.root / row / "bgfx"
        if not src.exists():
            continue
        files = {f.name: file_id(f) for f in sorted((src / BIN).glob("*"))
                 if f.suffix.lower() in (".lib", ".dll", ".exe")}
        logs = sorted(p for p in log.logs.glob(row + "-*.json") if not p.name.endswith("-times.json"))
        commands = [json.loads(p.read_text(encoding="utf-8")) for p in logs]
        warnings = Counter()
        for p in log.logs.glob(row + "-*.log"):
            warnings.update(re.findall(r"\bwarning (\w+\d+):", p.read_text(encoding="utf-8", errors="replace")))
        cfg = config(row)
        required = ["bgfx" + cfg + ".lib"]
        if row == "stress":
            required.append("example-17-drawstressRelease.exe")
        elif row != "minimal" and not row.startswith("direct"):
            required.append("bgfx-shared-lib" + cfg + ".dll")
            if row == "combined":
                required.append("examplesRelease.exe")
            else:
                required.extend(p + cfg + ".exe" for p in EXAMPLES)
            if row in FULL:
                required.extend(tool + cfg + ".exe" for tool in ("shaderc", "geometryc", "texturec"))
        missing = [name for name in required if name not in files]
        valid = commands and all(c.get("exit_code") == 0 for c in commands)
        linked = (log.ev / "exports" / row / "link.json").exists()
        rows[row] = {"configuration": cfg, "result": "pass" if valid and not missing and linked else "inconclusive",
                     "required_artifacts_missing": missing, "static_check": linked, "warning_counts": warnings,
                     "commands": commands, "artifacts": files}
    write_json(log.ev / "build-matrix.json", {"utc": utc(), "target": "windows-x64", "rows": rows})
    for row, item in rows.items():
        print(row, item["result"], item["required_artifacts_missing"], dict(item["warning_counts"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", help="short ID below bgfx/.build/m0")
    parser.add_argument("steps", nargs="+", help="host, row name, check-ROW, matrix, shaders, smoke or examples")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--device", nargs=2, metavar=("VENDOR", "DEVICE"), default=["10de", "2684"],
                        help="expected PCI IDs in hex for consumer runs, default 10de 2684")
    parser.add_argument("--cycles", action="store_true", help="exercise 1000 index buffers in consumer runs")
    parser.add_argument("--diagnose", action="store_true", help="compare a long churn run with reuse")
    parser.add_argument("--tag", help="optional fresh suffix for example and consumer retries")
    args = parser.parse_args()
    require(not args.tag or re.fullmatch("[a-z0-9_]{1,16}", args.tag), "bad retry tag")
    suffix = "-" + args.tag if args.tag else ""
    require(os.name == "nt" and os.environ.get("VSCMD_ARG_TGT_ARCH") == "x64", "use win.ps1")
    require(1 <= args.jobs <= 64, "invalid job count")
    for flag in ("BGFX_CONFIG", "BX_DIR", "BIMG_DIR", "CL", "_CL_", "LINK", "_LINK_"):
        require(not os.getenv(flag), f"unset ambient {flag} before building")
    facts = verify()
    log = Log(run_dir(args.run))
    if not (log.ev / "source.json").exists():
        inventory(log.ev, facts)
    if not (log.ev / "toolchains.json").exists():
        toolchain(log)
    check_tools(log)
    for step in args.steps:
        if step == "host":
            continue
        if step == "matrix":
            matrix(log)
        elif step in ("adapter", "adapter-pre", "adapter-post"):
            adapter_check(log, args.device, step)
        elif step == "archive-check":
            archive_check(log)
        elif step in ROWS:
            src = extract(log.root / step)
            if step.startswith("direct"):
                compile_direct(log, step, src)
            else:
                build(log, step, src, args.jobs)
            static_probe(log, step)
        elif step.startswith("check-") and step[6:] in ROWS:
            static_probe(log, step[6:])
        elif step in ("shaders-ref", "shaders-ord"):
            from shader_check import compile_pair
            compile_pair(log, step[8:])
        elif step.startswith("examples-") and step[9:] in ROWS:
            from examples import capture
            row = step[9:]
            for name in ("01-cubes", "25-c99", "18-ibl"):
                capture(log, row, name, config(row), tag=row + suffix, device=args.device)
        elif step.startswith("smoke-"):
            from smoke import exercise
            name = step[6:]
            row = name.split("-")[0]
            require(row in ROWS and name in (row, row + "-23"), "unknown consumer row")
            src = log.root / row / "bgfx"
            shaders = log.ev / "shader-smoke" / ("ord" if row == "ord" else "ref") / "dxil"
            exercise(log, name + suffix, src, src / BIN, shaders, config(row),
                     23 if name.endswith("-23") else 20, args.device, args.cycles, diagnose=args.diagnose)
        else:
            parser.error(f"unknown step {step}")
    check_tools(log)


if __name__ == "__main__":
    main()
