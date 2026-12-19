"""Check source resolution in the reviewed external CMake project on Windows x64."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import time

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[4]
sys.path.insert(0, str(HERE.parent))
from baseline import PINS as REVISIONS, verify_revision
WRAPPER = "bde764cb5c705241fb9cb1bab22cc9e7327e61cb"
ARCHIVE_SHA256 = "8413ae2c14d713ccbeb88fe5ef7af95f2f64600f9bfa34707439d0c10e5055f4"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_inputs():
    tracked = set()
    for repo, pin in REVISIONS.items():
        root = WORKSPACE / repo

        def git(*args):
            return subprocess.check_output(
                ["git", "--no-optional-locks", "-C", root, *args], text=True
            ).strip()

        require(Path(git("rev-parse", "--show-toplevel")).resolve() == root, f"wrong root for {repo}")
        verify_revision(repo, git("rev-parse", "HEAD"), git)
        require(git("rev-parse", "--is-shallow-repository") == "false", f"shallow {repo}")
        paths = [".", ":(exclude)tests/pbr/m0"] if repo == "bgfx" else ["."]
        require(not git("status", "--porcelain", "--untracked-files=all", "--", *paths),
                f"unexpected changes in {repo}")
        tracked.update(f"{repo}/{p}" for p in git("ls-tree", "-r", "--name-only", pin).splitlines())
    return tracked


def inspect_commands(build, amalgamated, tracked):
    commands = json.loads((build / "compile_commands.json").read_text(encoding="utf8"))
    selected = {}
    for row in commands:
        path = Path(row["directory"], row["file"]).resolve()
        if path == HERE / "probe.cpp":
            continue
        relative = path.relative_to(WORKSPACE)
        repo = relative.parts[0]
        require(relative.as_posix() in tracked and relative.parts[1] in ("src", "3rdparty"),
                f"unexpected source {path}")
        selected[Path(row["output"]).as_posix()] = relative.as_posix()
        if repo == "bgfx":
            flags = {word.lstrip("-/") for word in row["command"].split()}
            for flag in ("std:c++20", "Zc:__cplusplus", "Zc:preprocessor",
                         "GR-", "EHs-c-", "DBX_CONFIG_DEBUG=0"):
                require(flag in flags, f"missing {flag} in {path}")
    expected = ["bgfx/src/amalgamated.cpp"] if amalgamated else sorted(
        p for p in tracked if re.fullmatch(r"bgfx/src/[^/]+\.cpp", p)
        and p not in ("bgfx/src/amalgamated.cpp", "bgfx/src/glcontext_glx.cpp")
    )
    require(sorted(p for p in selected.values() if p.startswith("bgfx/")) == expected,
            "unexpected bgfx translation units")
    return selected


def inspect_compilation(build, selected, deps):
    # compile_commands also contains optional libraries the probe does not build.
    objects = set(re.findall(r"^(.+\.obj): #deps .*\(VALID\)", deps, flags=re.MULTILINE))
    objects.discard("CMakeFiles/m0-resolution.dir/probe.cpp.obj")
    built = sorted(selected[obj] for obj in objects)
    require(all(any(p.startswith(name + "/") for p in built) for name in REVISIONS),
            "expected all three libraries to compile")
    require(all(obj in objects for obj, path in selected.items() if path.startswith("bgfx/")),
            "a selected bgfx translation unit was not built")
    headers = set()
    for line in deps.splitlines():
        if line.startswith("    "):
            header = (build / line.strip()).resolve()
            if header.is_relative_to(WORKSPACE):
                headers.add(header.relative_to(WORKSPACE).as_posix())
    required = {"bgfx/include/bgfx/bgfx.h", "bgfx/include/bgfx/c99/bgfx.h",
                "bx/include/bx/bx.h", "bimg/include/bimg/bimg.h"}
    require(required <= headers, f"missing header dependencies: {required - headers}")
    return built


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Locally staged bgfx.cmake archive")
    parser.add_argument("run_id", help="Fresh directory name under bgfx/.build/m0")
    args = parser.parse_args()
    require(re.fullmatch(r"[A-Za-z0-9_-]+", args.run_id), "invalid run ID")
    require(os.environ.get("VSCMD_ARG_TGT_ARCH") == "x64", "use an x64 VS developer shell")
    for name in ("CL", "_CL_", "LINK", "_LINK_", "CMAKE_TOOLCHAIN_FILE", "CMAKE_PROJECT_INCLUDE"):
        require(not os.environ.get(name), f"clear environment override {name}")
    tracked = verify_inputs()
    require(sha(args.archive) == ARCHIVE_SHA256, "unexpected bgfx.cmake archive")
    out = WORKSPACE / "bgfx/.build/m0" / args.run_id
    require(not (out / "negative").exists(), "use a fresh run ID")
    evidence = out / "evidence/M0/cmake"
    evidence.mkdir(parents=True, exist_ok=False)
    project = out / f"bgfx.cmake-{WRAPPER}"
    require(not project.exists(), "extraction path already exists")
    with tarfile.open(args.archive) as tar:
        require(tar.pax_headers.get("comment") == WRAPPER, "archive revision mismatch")
        tar.extractall(out, filter="data")

    report = {
        "run": args.run_id, "task": "M0-T10", "test": "BASE-02",
        "source": f"https://github.com/bkaradzic/bgfx.cmake/tree/{WRAPPER}",
        "archive_sha256": ARCHIVE_SHA256, "license_sha256": sha(project / "LICENSE"),
        "pins": REVISIONS, "commands": [], "results": {},
        "tools": {name: sha(Path(shutil.which(name))) for name in ("cmake", "ninja", "cl", "link")},
        "probe": {f: sha(HERE / f) for f in ("CMakeLists.txt", "probe.cpp", "probe.py")},
    }

    def run(label, command, rejection=None):
        start = time.monotonic()
        result = subprocess.run(command, cwd=out, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        (evidence / (label + ".log")).write_bytes(result.stdout)
        report["commands"].append({"label": label, "args": list(map(str, command)),
                                   "exit": result.returncode, "seconds": round(time.monotonic() - start, 3)})
        (evidence / "commands.json").write_text(json.dumps(report["commands"], indent=2), encoding="utf8")
        if rejection:
            require(result.returncode and rejection.encode() in result.stdout, "substitution control failed")
        else:
            require(result.returncode == 0, f"see {label}.log")
        return result.stdout.decode(errors="replace")

    flags = ["cmake", "-S", HERE, "-G", "Ninja", f"-DM0_CMAKE_SOURCE:PATH={project}",
             "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
             "-DCMAKE_CXX_FLAGS=/DWIN32 /D_WINDOWS /GR- /EHs-c- /D_HAS_EXCEPTIONS=0"]
    flags += [f"-D{name.upper()}_DIR:PATH={WORKSPACE / name}" for name in REVISIONS]
    run("substitution", [*flags, "-B", "negative", f"-DBGFX_DIR:PATH={WORKSPACE / 'bx'}"],
        rejection="M0 rejected BGFX_DIR")
    for name, mode in (("ordinary", "OFF"), ("amalgamated", "ON")):
        build = out / name
        require(not build.exists(), f"{name} cache already exists")
        run(name + "-configure", [*flags, "-B", build, f"-DBGFX_AMALGAMATED={mode}"])
        cache = (build / "CMakeCache.txt").read_text(encoding="utf8")
        for repo in REVISIONS:
            require(f"{repo.upper()}_DIR:PATH={(WORKSPACE / repo).as_posix()}\n" in cache,
                    f"{name} selected a different {repo}")
        require("FETCHCONTENT_FULLY_DISCONNECTED:BOOL=ON" in cache and not (build / "_deps").exists(),
                "offline check failed")
        selected = inspect_commands(build, mode == "ON", tracked)
        for file in ("CMakeCache.txt", "compile_commands.json", "build.ninja"):
            shutil.copyfile(build / file, evidence / f"{name}-{file}")
        run(name + "-build", ["cmake", "--build", build, "--target", "m0-resolution", "--parallel", "2"])
        deps = run(name + "-deps", ["ninja", "-C", build, "-t", "deps"])
        units = inspect_compilation(build, selected, deps)
        exe = build / "m0-resolution.exe"
        run(name + "-check", [exe])
        link_map = build / "m0-resolution.map"
        shutil.copyfile(link_map, evidence / f"{name}.map")
        lines = link_map.read_text(errors="replace").splitlines()
        member = "amalgamated" if mode == "ON" else "bgfx"
        for symbol in ("bgfx_get_interface", "?getSupportedRenderers@bgfx@@"):
            hits = [s for s in lines if len(s.split()) >= 3 and s.split()[1].startswith(symbol)]
            require(len(hits) == 1 and f"bgfx:{member}.cpp.obj" in hits[0],
                    f"unexpected link resolution for {symbol}: {hits}")
        outputs = [exe, link_map, *(build / "upstream/cmake").glob("*/*.lib")]
        report["results"][name] = {"sources": units, "sha256": {p.name: sha(p) for p in outputs}}
    verify_inputs()
    report["result"] = "pass"
    (evidence / "resolution.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print(f"Both CMake modes passed. See {evidence}")


if __name__ == "__main__":
    main()
