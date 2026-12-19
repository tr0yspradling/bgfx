"""Build the C probe and compare public APIs with one or more named shared libraries."""

import argparse
from collections import Counter
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

from check_idl import BGFX, PINS, WINDOWS, git_bytes, verify_pins
from baseline import digest, utc, write_json


SOURCE = Path(__file__).with_name("probe.c").resolve()


def declarations():
    for repo, header in (("bx", "include/bx/platform.h"), ("bgfx", "include/bgfx/defines.h"),
                         ("bgfx", "include/bgfx/c99/bgfx.h")):
        pinned = git_bytes(repo, "show", f"{PINS[repo]}:{header}")
        if (BGFX.parent / repo / header).read_bytes() != pinned:
            raise ValueError(f"{repo}/{header} changed since the M0 pin")
    text = (BGFX / "include/bgfx/c99/bgfx.h").read_text(encoding="utf-8")
    names = re.findall(r"^BGFX_C_API [^\n(]*?\b(bgfx_\w+)\(", text, re.MULTILINE)
    table = text.split("struct bgfx_interface_vtbl\n{", 1)[1].split("};", 1)[0]
    slots = re.findall(r"\(\*(\w+)\)\(", table)
    if (len(set(slots)) != 230 or len(slots) != 230 or
            names != ["bgfx_" + s for s in slots] + ["bgfx_get_interface"]):
        raise ValueError("Unexpected declarations or vtable order in API 178")
    return names, slots


def inspect_symbols(listing, expected, windows):
    # On ELF, retain unfiltered global definitions separately. C++ template
    # instantiations and weak runtime symbols do not belong to the C API.
    if windows:
        row = r"^[ \t]*\d+[ \t]+[\da-fA-F]+[ \t]+[\da-fA-F]{8,16}[ \t]+(\S+)"
        all_names = re.findall(row, listing, re.MULTILINE)
    else:
        all_names = [line.split()[0].split("@")[0] for line in listing.splitlines() if line.strip()]
    public = Counter(s for s in all_names if s.startswith("bgfx_"))
    result = {
        "public_count": len(public),
        "missing": sorted(set(expected) - public.keys()),
        "extra": sorted(public.keys() - set(expected)),
        "duplicate": sorted(name for name, count in public.items() if count > 1),
    }
    other = sorted(name for name in all_names if not name.startswith("bgfx_"))
    result["non_api_exports"] = len(other)
    if windows:
        # Two adapter preference data exports at src/bgfx.cpp:8410-8415.
        result["platform_delta"] = other != ["AmdPowerXpressRequestHighPerformance", "NvOptimusEnablement"]
    return result, other


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory under evidence/M0/exports")
    parser.add_argument("libraries", nargs="+", metavar="label=path")
    parser.add_argument("--cc", default="cl.exe" if WINDOWS else os.getenv("CC", "cc"))
    args = parser.parse_args()
    libraries = {}
    for item in args.libraries:
        label, sep, path = item.partition("=")
        if not sep or not re.fullmatch(r"[a-zA-Z0-9_-]+", label) or label in libraries:
            parser.error(f"Invalid or duplicate library label in {item}")
        libraries[label] = Path(path).resolve(strict=True)
    verify_pins()
    names, slots = declarations()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out / "expected.txt").write_text("\n".join(names) + "\n")
    (out / "slots.inc").write_text("".join(f"CHECK_SLOT({name});\n" for name in slots))
    probe = out / ("probe.exe" if WINDOWS else "probe")
    tool = "dumpbin.exe" if WINDOWS else "nm"
    inputs = [SOURCE, BGFX / "include/bgfx/c99/bgfx.h", BGFX / "include/bgfx/defines.h",
              BGFX.parent / "bx/include/bx/platform.h", Path(shutil.which(args.cc) or args.cc),
              Path(shutil.which(tool) or tool)]
    result = {"task": "M0-T04", "test": "BASE-02", "utc": utc(), "api": 178, "pins": PINS,
              "input_sha256": {p.name: digest(p) for p in inputs}, "libraries": {}}

    def run(label, command):
        proc = subprocess.run(command, cwd=out, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors="replace")
        argv = list(map(str, command))
        display = subprocess.list2cmdline(argv) if WINDOWS else shlex.join(argv)
        (out / f"{label}.log").write_text(f"$ {display}\nexit={proc.returncode}\n{proc.stdout}",
                                         encoding="utf-8")
        proc.check_returncode()
        return proc.stdout

    includes = [BGFX / "include", BGFX.parent / "bx/include", out]
    if WINDOWS:
        # MSVC supports C11 and C17 switches. Use the C99 source as C, not C++.
        compile_args = [args.cc, "/TC", "/std:c11", "/Zc:preprocessor", "/W4", "/WX", "/showIncludes",
                        *[f"/I{p}" for p in includes], SOURCE, "/Fe:probe.exe",
                        "/link", "/MAP:probe.map"]
    else:
        run("compiler", [args.cc, "--version"])
        compile_args = [args.cc, "-std=c99", "-pedantic-errors", "-Wall", "-Wextra", "-Werror",
                        *[f"-I{p}" for p in includes], SOURCE, "-MD", "-ldl", "-Wl,-Map=probe.map",
                        "-o", "probe"]
    run("build", compile_args)
    result["probe_sha256"] = digest(probe)
    failed = False
    for label, library in libraries.items():
        row = {"filename": library.name, "sha256": digest(library), "status": "fail"}
        result["libraries"][label] = row
        command = ([tool, "/nologo", "/exports", library] if WINDOWS else
                   [tool, "-D", "--defined-only", "--format=posix", library])
        try:
            symbols, other = inspect_symbols(run(label + "-symbols", command), names, WINDOWS)
            (out / f"{label}-non-api.txt").write_text("".join(name + "\n" for name in other))
            row.update(symbols)
            row["probe"] = run(label + "-probe", [probe, library]).splitlines()
            if not any(row.get(key) for key in ("missing", "extra", "duplicate", "platform_delta")):
                row["status"] = "pass"
        except subprocess.CalledProcessError as error:
            row["error"] = f"{Path(error.cmd[0]).name} exited {error.returncode}"
        failed |= row["status"] != "pass"
        print(label, row["status"], row.get("public_count"), "public symbols")
        write_json(out / "results.json", result)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
