"""Link and audit each row produced by build_macos.py on macOS arm64."""

import argparse
import json
import os
from pathlib import Path
import platform
import re
import shlex
import subprocess
import sys

from build_macos import BGFX, ENV, MODES, OUTPUT, ROUTES, STOCK_EXAMPLES, command, recipe, release_scratch, sha256
from link_map import QUERY, audit
from package_id import package_record
from stock_macos import check_stock_failure, stock_archive


FRAMEWORKS = """-framework Cocoa -framework IOKit -framework OpenGL -framework QuartzCore
    -weak_framework Metal -weak_framework MetalKit -weak_framework VideoToolbox
    -weak_framework CoreMedia -weak_framework CoreVideo""".split()


def listing(path, *args):
    data = subprocess.check_output(["xcrun", *args], env=ENV)
    path.write_bytes(data)
    return data.decode(errors="replace")


def examples(root, mode, inactive=False):
    expected = {"example-" + p.name + mode for p in (root / "examples").glob("[0-9][0-9]-*")
                if p.is_dir() and int(p.name[:2]) < 57}
    if len(expected) != 57 or not {name + mode for name in STOCK_EXAMPLES} <= expected:
        raise ValueError("missing stock example directory")
    if inactive:
        expected = {name + mode for name in STOCK_EXAMPLES}
    found = [p for p in (root / OUTPUT).rglob("example-*" + mode)
             if p.is_file() and os.access(p, os.X_OK)]
    if len(found) != len(expected) or {p.name for p in found} != expected:
        raise ValueError(f"{root} {mode}: expected {len(expected)} stock examples")
    return {p.name: sha256(p) for p in sorted(found)}


def compile_probe(root, out, name, *flags):
    obj = out / f"{name}.o"
    command(root, out / "compile.log", "xcrun", "clang++", "-arch", "arm64", "-std=c++20",
            "-Wall", "-Wextra", "-Werror", "-pedantic", "-fno-exceptions", "-fno-rtti",
            "-Iinclude", "-I../bx/include", *flags, "-MMD",
            "-c", f"tests/pbr/m1/{name}.cpp", "-o", obj)
    return obj


def link_args(obj, libs, dest):
    return ["xcrun", "clang++", "-arch", "arm64", obj, *libs, *FRAMEWORKS,
            "-Xlinker", "-map", "-Xlinker", dest / "link.map", "-o", dest / "probe"]


def capture(root, log, args):
    proc = subprocess.run(args, cwd=root, env=ENV, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    with log.open("x") as stream:
        stream.write(f"cwd = {root}\n$ {shlex.join(map(str, args))}\n{proc.stdout}\nexit={proc.returncode}\n")
    return proc.returncode, proc.stdout


def check_identity(root, out, libs, stock, package, members, symbols, amalgamated):
    out.mkdir()
    obj = compile_probe(root, out, "build_id")
    undefined = listing(out / "undefined.txt", "nm", "-u", obj)
    if [name for name in undefined.splitlines() if "4bgfx3pbr" in name] != [QUERY]:
        raise ValueError(f"{obj} must reference only the build query from PBR")
    command(root, out / "link.log", *link_args(obj, libs, out))
    link_map, probe = out / "link.map", out / "probe"
    audit(libs[0], members, symbols, link_map.read_text(errors="replace"),
          amalgamated=amalgamated, enabled=True)

    build_id = package["build_id"]
    commit = package["inputs"]["commits"]["bgfx"]
    compat = package["inputs"]["compatibility"]
    actual = f"{build_id} {commit} {compat}"
    for name, args, code, expected in (
        ("match", (build_id, commit, compat), 0, actual),
        ("missing", ("", commit, compat), 2, "missing build ID"),
        ("mismatch", ("0" * 64, commit, compat), 3, "build ID mismatch"),
        ("commit", (build_id, "0" * 40, compat), 4, "fork commit mismatch"),
        ("compatibility", (build_id, commit, "pbr-0"), 5, "package compatibility mismatch"),
        ("prior-interface", (build_id, commit, "pbr-1/bgfx-178/shader-14/environment-0/asset-0"),
         5, "package compatibility mismatch"),
        ("prior-frame", (build_id, commit, "pbr-2/bgfx-178/shader-14/environment-0/asset-0"),
         5, "package compatibility mismatch"),
        ("prior-direct", (build_id, commit, "pbr-3/bgfx-178/shader-14/environment-0/asset-0"),
         5, "package compatibility mismatch"),
        ("prior-uniform", (build_id, commit, "pbr-4/bgfx-178/shader-14/environment-0/asset-0"),
         5, "package compatibility mismatch"),
        ("prior-environment", (build_id, commit, "pbr-5/bgfx-178/shader-14/environment-1/asset-0"),
         5, "package compatibility mismatch"),
        ("unknown-layout", ("--unknown-layout",), 6, "unsupported build info layout"),
        ("short-layout", ("--short-layout",), 6, "unsupported build info layout"),
    ):
        log = out / f"{name}.log"
        if capture(root, log, [probe, *args]) != (code, expected + "\n"):
            raise ValueError(f"unexpected {name} response, see {log}")

    # Keep the same consumer object, dependencies, frameworks and linker flags.
    negative = out / "stock"
    negative.mkdir()
    check_stock_failure(*capture(root, negative / "link.log",
                                 link_args(obj, [stock, *libs[1:]], negative)))
    return dict(build_id=build_id, compatibility=compat, commit=commit,
                stock=str(stock), stock_sha256=sha256(stock),
                hashes={p.name: sha256(p) for p in (obj, probe, link_map)})


def check(run, dest, route, enabled, mode, stock=None, package=None, inactive=False):
    label = f"{route}-{'on' if enabled else 'off'}"
    root = run / label / "bgfx"
    out = dest / label / mode
    out.mkdir(parents=True)
    archive = root / OUTPUT / f"libbgfx{mode}.a"
    # Direct compilation replaces only bgfx, using matching ordinary dependencies.
    deps = run / ("ordinary-on" if enabled else "ordinary-off") / "bgfx" if route == "direct" else root
    libs = [archive, *(deps / OUTPUT / f"lib{name}{mode}.a" for name in ("bimg", "bx"))]
    obj = compile_probe(root, out, "link", f"-DTEST_PBR={int(enabled)}")
    link_map, probe = out / "link.map", out / "probe"
    command(root, out / "link.log", *link_args(obj, libs, out))
    command(root, out / "probe.log", probe)
    members = listing(out / "members.txt", "ar", "-t", archive)
    symbols = listing(out / "symbols.txt", "nm", "-U", archive)
    result = audit(archive, members, symbols, link_map.read_text(errors="replace"),
                   amalgamated=route != "ordinary", enabled=enabled)
    result.update(route=route, enabled=enabled, mode=mode, archive=str(archive),
                  hashes={p.name: sha256(p) for p in [*libs, probe, link_map]})
    if package is not None:
        result["identity"] = check_identity(root, out / "identity", libs, stock, package,
                                            members, symbols, route != "ordinary")
    if route != "direct":
        shared = root / OUTPUT / f"libbgfx-shared-lib{mode}.dylib"
        if "4bgfx3pbr" in listing(out / "shared.txt", "nm", "-U", shared):
            raise ValueError(f"{shared} contains PBR definitions")
        result["hashes"][shared.name] = sha256(shared)
        if not enabled or inactive:
            result["examples"] = examples(root, mode, inactive)
    print(label, mode, "passed", result["pbr_owner"], flush=True)
    return result


def identity_report(evidence, info, rows):
    enabled = [row for row in rows if row["enabled"]]
    if len({row["identity"]["build_id"] for row in enabled}) != len(ROUTES) * len(MODES):
        raise ValueError("expected six distinct package build IDs")
    lines = ["M1-T03 / FRAME-01 / build identity only / PASS",
             f"Run {evidence.parents[2].name}  macOS {info['macos']} arm64  {info['utc']}",
             "Development snapshot. See link-maps/inputs.json for local hashes and compiler.",
             "Normal static links. No graphics initialization or release qualification.",
             "All rows rejected missing and wrong IDs, wrong commits and incompatible revisions.",
             "Consumers rejected unknown and truncated build info layouts before reading IDs.",
             "Stock failed only at bgfx::pbr::getBuildInfo() from the same build_id.o.",
             "Per-row logs and maps are under link-maps/links/<route>-on/<mode>/identity/.",
             "Full artifact hashes are in link-maps/links/results.json."]
    for row in enabled:
        data = row["identity"]
        label, mode = row["route"] + "-on", row["mode"]
        lines.extend(["", f"{label} {mode}  one query in {row['pbr_owner']}",
                      f"package = link-maps/{label}/{mode}-package.json",
                      f"build_id (runtime = package) = {data['build_id']}",
                      f"fork_commit = {data['commit']}", f"compatibility = {data['compatibility']}",
                      f"stock_sha256 = {data['stock_sha256']}"])
    (evidence.parent / "build-id.txt").write_text("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--stock", type=Path, help="M0 mac01 directory for M1-T03 substitutions")
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("native macOS arm64 required")
    run = BGFX / ".build/m1" / args.run_id
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,23}", args.run_id) or run.resolve() != run:
        parser.error("invalid run ID")
    evidence = run / "evidence/M1/link-maps"
    info = json.loads((evidence / "inputs.json").read_text())
    if info.get("enabled_only") and not args.stock:
        parser.error("--enabled-only builds require --stock for M1-T03")
    stocks = {mode: stock_archive(args.stock.resolve(), mode) for mode in MODES} if args.stock else {}
    states = (True,) if info.get("enabled_only") else (False, True)
    dest = evidence / "links"
    dest.mkdir()
    report = {"task": "M1-T03" if stocks else "M1-T02",
              "test": "FRAME-01" if stocks else "BASE-02", "command": sys.orig_argv,
              "inputs": sha256(evidence / "inputs.json"),
              "checks": {name: sha256(Path(__file__).with_name(name))
                         for name in ("check_macos.py", "build_macos.py", "link_map.py",
                                      "package_id.py", "stock_macos.py")},
              "rows": []}
    for route in ROUTES:
        for enabled in states:
            for mode in MODES:
                package = None
                if stocks and enabled:
                    log = evidence / f"{route}-on"
                    package = json.loads((log / f"{mode}-package.json").read_text())
                    if package != package_record(info, route, mode, recipe(log, route, mode)):
                        raise ValueError(f"package record differs from inputs for {route} {mode}")
                report["rows"].append(check(run, dest, route, enabled, mode, stocks.get(mode), package,
                                            info.get("inactive", False)))
    (dest / "results.json").write_text(json.dumps(report, indent=2) + "\n")
    if stocks:
        identity_report(evidence, info, report["rows"])
    release_scratch(run, info)


if __name__ == "__main__":
    main()
