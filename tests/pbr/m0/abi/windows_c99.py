"""Cross-compile the public C99 callers in WSL, then link and run them on Windows x64."""

import argparse
import json
import os
from pathlib import Path
import shutil

from check_exports import SOURCE, declarations, verify_pins
from baseline import HERE, PINS, ROOT, Log, digest, file_id, require, run_dir, utc, write_json
from windows import BIN, check_map


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", help="New M0 run ID")
    parser.add_argument("windows", help="Completed Windows build ID")
    parser.add_argument("linux", help="Completed Linux build ID with private Clang 20")
    parser.add_argument("--distro", default="Ubuntu")
    args = parser.parse_args()
    require(os.name == "nt", "run from a VS 2022 x64 developer shell")
    verify_pins()
    _, slots = declarations()
    win = run_dir(args.windows)
    host = read(win / "evidence/M0/logs/host-info.log")
    rows = read(win / "evidence/M0/build-matrix.json")["rows"]
    linux = read(run_dir(args.linux) / "evidence/M0/toolchains.json")
    tools = linux["tools"]
    clang = tools["clang"]
    require(linux["source"] == PINS and "clang version 20." in clang["version"],
            "expected verified M0 Linux Clang 20")
    require(host["architecture"] == "x64" and os.environ["VSCMD_ARG_TGT_ARCH"] == "x64"
            and host["sdk"] == os.environ["WindowsSDKVersion"]
            and host["toolset"] == os.environ["VCToolsVersion"], "mismatched SDK or toolset")
    native = {}
    for name in ("link.exe", "dumpbin.exe"):
        record = next(t for t in host["tools"] if t["name"] == name)
        require(digest(shutil.which(name)) == record["sha256"], "changed native tool " + name)
        native[name] = record

    log = Log(run_dir(args.output))
    out = log.ev / "exports/windows-c99"
    out.mkdir(parents=True, exist_ok=False)
    (out / "slots.inc").write_text("".join(f"CHECK_SLOT({s});\n" for s in slots))
    wsl = ["wsl.exe", "-d", args.distro, "--"]

    def run(label, command, expected=0):
        log.call(label, command, out, expected=(expected,))
        return (log.logs / (label + ".log")).read_text(encoding="utf-8", errors="replace")

    def mount(label, path):
        return run(label, [*wsl, "wslpath", "-u", path.as_posix()]).strip()

    root = mount("workspace", ROOT)
    msvc = mount("msvc", Path(os.environ["VCToolsInstallDir"]) / "include")
    sdk = mount("sdk", Path(os.environ["WindowsSdkDir"]) / "include" / host["sdk"])
    runtime = linux["build_environment"]["LD_LIBRARY_PATH"]
    identities = {clang["path"]: clang["sha256"]}
    identities.update({p: v["sha256"] for p, v in tools["clang_runtime"].items()})

    def verify_clang(label):
        listing = run("toolchain-" + label, [*wsl, "sha256sum", *identities])
        require({line[66:]: line[:64] for line in listing.splitlines()} == identities,
                "Clang or a loaded runtime changed")

    verify_clang("before")
    compiler = [*wsl, "env", "-i", "PATH=/usr/bin:/bin", "LC_ALL=C",
                "LD_LIBRARY_PATH=" + runtime, clang["path"]]
    resource = run("resource", [*compiler, "--print-resource-dir"]).strip()
    flags = [*compiler, "--target=x86_64-pc-windows-msvc", "-std=c99", "-pedantic-errors",
             "-Wall", "-Wextra", "-Werror", "-fms-extensions", "-fno-ms-compatibility",
             "-Werror=microsoft", "-Werror=language-extension-token", "-nostdinc"]
    for inc in (resource + "/include", msvc, sdk + "/ucrt", sdk + "/shared", sdk + "/um"):
        flags.extend(["-isystem", inc])
    flags.extend(["-I" + root + "/bgfx/include", "-I" + root + "/bx/include", "-I."])
    macros = run("macros", [*flags, "-dM", "-E", "-x", "c", "/dev/null"]).splitlines()
    for item in ("__STDC_VERSION__ 199901L", "__STRICT_ANSI__ 1", "_WIN64 1"):
        require("#define " + item in macros, "missing macro " + item)
    # The SDK uses Microsoft syntax. Reject ordinary uses in caller code.
    for test, body, diagnostic in (
            ("c99", "int a[2] = {[1]=1}; return a[1]-1;", ""),
            ("c11", "return _Generic(0, int:0);", "-Wc11-extensions"),
            ("extension", "__int64 n=0; return (int)n;", "-Wlanguage-extension-token")):
        name = test + ".c"
        (out / name).write_text("int main(void) { " + body + " }\n")
        text = run(test, [*flags, "-fsyntax-only", name], int(bool(diagnostic)))
        require(diagnostic in text, "unexpected control diagnostic")
    for stem, path, crt in (("probe", SOURCE, "static"), ("release", HERE / "static.c", "static"),
                            ("debug", HERE / "static.c", "static_dbg")):
        source = root + "/" + path.relative_to(ROOT).as_posix()
        includes = run(stem + "-compile", [*flags, "-fms-runtime-lib=" + crt, "-H",
                                          "-c", source, "-o", stem + ".obj"])
        for h in ("bgfx/include/bgfx/c99/bgfx.h", "bx/include/bx/platform.h"):
            require(root + "/" + h in includes, "unexpected include provenance")
        run(stem + "-directives", ["dumpbin.exe", "/nologo", "/directives", stem + ".obj"])
    verify_clang("after")

    result = {"utc": utc(), "target": "x86_64-pc-windows-msvc", "source": PINS,
              "compiler": clang, "native_tools": native, "sdk": host["sdk"], "toolset": host["toolset"],
              "callers": {p.name: digest(p) for p in [SOURCE, HERE / "static.c", *out.glob("*.obj")]},
              "rows": {}}
    link = ["link.exe", "/nologo", "/subsystem:console", "/machine:x64", "/incremental:no"]
    run("probe-link", [*link, "/out:probe.exe", "/map:probe.map", "probe.obj", "kernel32.lib"])
    imports = run("probe-imports", ["dumpbin.exe", "/nologo", "/dependents", "probe.exe"])
    require("bgfx" not in imports.lower(), "unexpected static dependency on bgfx")
    result["probe"] = file_id(out / "probe.exe")
    for label, row in rows.items():
        cfg = row["configuration"]
        directory = win / label / "bgfx" / BIN
        libraries = [directory / (name + cfg + ".lib") for name in ("bgfx", "bimg", "bx")]
        dll = directory / ("bgfx-shared-lib" + cfg + ".dll")
        inputs = libraries + ([dll] if dll.name in row["artifacts"] else [])
        artifacts = {p.name: file_id(p) for p in inputs}
        require(all(val == row["artifacts"][name] for name, val in artifacts.items()),
                "changed input in " + label)
        exe = label + ".exe"
        run(label + "-link", [*link, "/out:" + exe, "/map:" + label + ".map",
                              cfg.lower() + ".obj", *libraries, "kernel32.lib", "user32.lib",
                              "gdi32.lib", "psapi.lib", "ole32.lib", "shell32.lib"])
        counts = check_map(out / (label + ".map"))
        static = run(label + "-static", [out / exe])
        require("C ABI OK:" in static and "Direct3D 12" in static, "static probe failed")
        data = {"config": cfg, "inputs": artifacts, "static": "pass", "definitions": counts,
                "executable": file_id(out / exe)}
        if dll in inputs:
            shared = run(label + "-shared", [out / "probe.exe", dll])
            require("slots=230 " in shared and "accepted=178 rejected=177,179" in shared
                    and "compiled_renderer=Direct3D 12" in shared, "shared probe failed")
            data["shared"] = "pass"
        result["rows"][label] = data
        write_json(out / "results.json", result)


if __name__ == "__main__":
    main()
