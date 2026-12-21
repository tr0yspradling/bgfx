"""Recheck the C99 ABI, global constructors and generated interfaces against M0."""

import argparse
import json
from pathlib import Path
import platform
import re
import shutil
import sys

from build_macos import BGFX, MODES, OUTPUT, ROUTES, command, sha256
from check_macos import listing
from renderer_macos import require
from stock_macos import MATRIX_SHA256

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "m0/abi"))
import check_idl as idl
from check_exports import declarations, inspect_symbols


def verify_exports(names, stock, candidate):
    require(sorted(stock) == sorted(candidate), "shared exports differ from M0")
    symbols = "\n".join(name.removeprefix("_") for name in candidate)
    result, _ = inspect_symbols(symbols, names, False)
    require(result["public_count"] == len(names) and not any(
        result[key] for key in ("missing", "extra", "duplicate")) and "4bgfx3pbr" not in symbols,
        f"unexpected C ABI {result}")
    return result


def check_initializers(stock, candidate):
    def names(text):
        return sorted(re.findall(r"\b__GLOBAL__sub_I_\S+", text))
    require(names(candidate) == names(stock), "unexpected global initializer")
    return names(candidate)


def compare(run, dest):
    stock = BGFX / ".build/m0/mac01"
    matrix = stock / "evidence/M0/build-matrix.json"
    require(sha256(matrix) == MATRIX_SHA256, "M0 manifest changed")
    rows = json.loads(matrix.read_bytes())["rows"]
    root = run / "source/bgfx"
    names, slots = declarations()
    (dest/"slots.inc").write_text("".join(f"CHECK_SLOT({name});\n" for name in slots))
    probe = dest / "c99"
    command(root, dest/"build.log", "xcrun", "clang", "-arch", "arm64", "-std=c99",
            "-Wall", "-Wextra", "-Werror", "-pedantic-errors", "-Iinclude", "-I../bx/include",
            f"-I{dest}", "tests/pbr/m0/abi/probe.c", "-o", probe)
    result = {}
    for route in ROUTES:
        for mode, baseline in zip(MODES, {"ordinary": ("dbg", "ref"), "generated": ("adbg", "amg"),
                                         "direct": ("adbg", "direct")}[route]):
            def original(filename):
                lib = stock / baseline / "bgfx" / OUTPUT / filename
                info = rows[baseline]["artifacts"][filename]
                require(info["arch"] == "arm64" and info["sha256"] == sha256(lib), "M0 archive mismatch")
                return lib

            static = f"libbgfx{mode}.a"
            shared = f"libbgfx-shared-lib{mode}.dylib"
            prefix = f"stock-{route}-{mode}"
            before = listing(dest/f"{prefix}.nm", "nm", "-U", original(static))
            if route != "direct":
                exports = listing(dest/f"{prefix}.exports", "nm", "-gUj", original(shared))
                command(root, dest/f"{prefix}.log", probe, original(shared))
            for state in ("off", "on"):
                key = f"{route}-{state}-{mode}"
                lib = run/f"{route}-{state}"/"bgfx"/OUTPUT
                after = listing(dest/f"{key}.nm", "nm", "-U", lib/static)
                result[key] = dict(baseline=baseline, initializers=check_initializers(before, after),
                                   archive_sha256=sha256(lib/static))
                if route != "direct":
                    current = listing(dest/f"{key}.exports", "nm", "-gUj", lib/shared)
                    stats = verify_exports(names, exports.splitlines(), current.splitlines())
                    command(root, dest/f"{key}.log", probe, lib/shared)
                    # Compare the actual vtable and enumeration diagnostics without command paths.
                    def output(name):
                        return (dest/f"{name}.log").read_text().splitlines()[2:]
                    require(output(key) == output(prefix), "C99 probe output differs from stock")
                    result[key].update(sha256=sha256(lib/shared), slots=len(slots), **stats)
    return result


def interfaces(run, dest):
    root = run / "source/bgfx"
    idl.GENIE_PATH = "tools/bin/darwin/genie"
    pristine, candidate = run / "idl-pristine", run / "idl-candidate"
    pristine.mkdir()
    original = idl.stage(pristine, False)
    shutil.copytree(pristine, candidate)
    for repo in ("bgfx", "bx", "bimg"):
        shutil.copytree(root.parent/repo/"scripts", candidate/repo/"scripts", dirs_exist_ok=True)
    shutil.copy2(root/"makefile", candidate/"bgfx/makefile")
    for stage in (pristine, candidate):
        require(not any((stage/"bgfx"/name).exists() for name in idl.OUTPUTS), "stale generated file")
        require(sha256(stage/"bx"/idl.GENIE_PATH) == sha256(root.parent/"bx"/idl.GENIE_PATH),
                "GENie binary mismatch")
        command(stage/"bgfx", dest/f"{stage.name}.log", "make", "idl")
    hashes = {}
    for name in idl.OUTPUTS:
        values = [idl.sha(original[name]), *(sha256(d/name) for d in (root, pristine/"bgfx", candidate/"bgfx"))]
        require(original[name] and len(set(values)) == 1, f"IDL regeneration differs at {name}")
        hashes[name] = values[0]
    return hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    args = parser.parse_args()
    require(sys.platform == "darwin" and platform.machine() == "arm64", "native arm64 macOS required")
    run = BGFX / ".build/m1" / args.run_id
    require(re.fullmatch(r"[a-zA-Z0-9_-]{1,24}", args.run_id) and run.resolve() == run, "invalid run")
    dest = run / "evidence/M1/abi"
    dest.mkdir()
    result = dict(command=sys.orig_argv, result="pass", sources=sha256(dest.parent/"link-maps/inputs.json"),
                  rows=compare(run, dest), idl=interfaces(run, dest))
    (dest/"report.json").write_text(json.dumps(result, indent=2)+"\n")
    print("PASS 12 initializer checks, 8 C99 and export comparisons, 15 generated outputs")


if __name__ == "__main__":
    main()
