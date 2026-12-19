"""Offline Linux x86-64 resolution probe using the M0 private Ubuntu SDK."""

import argparse
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tarfile
import time

from probe import ARCHIVE_SHA256, HERE, REVISIONS, WORKSPACE, WRAPPER, require, sha, verify_inputs, verify_revision


def inputs():
    # A Windows Git index forces a full reread of every file across the WSL mount.
    # Use the host's Git on that mount and keep compilation entirely in Linux.
    if not WORKSPACE.is_relative_to("/mnt") or not shutil.which("git.exe"):
        return verify_inputs()
    tracked = set()
    for name, pin in REVISIONS.items():
        def git(*args):
            return subprocess.check_output(["git.exe", "--no-optional-locks", *args],
                                           cwd=WORKSPACE / name, text=True, stdin=subprocess.DEVNULL).strip()
        require(git("rev-parse", "--is-inside-work-tree") == "true" and not git("rev-parse", "--show-prefix"),
                f"wrong root for {name}")
        require(git("rev-parse", "--is-shallow-repository") == "false", f"shallow history for {name}")
        verify_revision(name, git("rev-parse", "HEAD"), git)
        paths = [".", ":(exclude)tests/pbr/m0"] if name == "bgfx" else ["."]
        require(not git("status", "--porcelain", "--untracked-files=all", "--", *paths),
                f"unexpected changes in {name}")
        tracked.update(f"{name}/{p}" for p in git("ls-tree", "-r", "--name-only", pin).splitlines())
    return tracked


def inspect(build, amalgamated, tracked):
    sources = []
    for row in json.loads((build / "compile_commands.json").read_text()):
        path = Path(row["directory"], row["file"]).resolve()
        if path == HERE / "probe.cpp":
            continue
        source = path.relative_to(WORKSPACE).as_posix()
        require(source in tracked, f"untracked or substituted source {path}")
        if source.startswith("bgfx/"):
            flags = shlex.split(row["command"])
            for flag in ("-std=c++20", "-fno-rtti", "-fno-exceptions", "-DBX_CONFIG_DEBUG=0"):
                require(flag in flags, f"missing {flag} in {source}")
            sources.append(source)
    expected = ["bgfx/src/amalgamated.cpp"] if amalgamated else sorted(
        p for p in tracked if re.fullmatch(r"bgfx/src/[^/]+\.cpp", p) and p != "bgfx/src/amalgamated.cpp"
    )
    require(sorted(sources) == expected, "unexpected bgfx compilation units")
    return expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("scratch", type=Path, help="Linux lane scratch.txt pointing to staged SDK and CMake")
    parser.add_argument("run_id")
    args = parser.parse_args()
    require(re.fullmatch(r"[A-Za-z0-9_-]+", args.run_id), "invalid run ID")
    require(sha(args.archive) == ARCHIVE_SHA256, "archive digest mismatch")
    private = Path(args.scratch.read_text().strip()).resolve(strict=True)
    sdk = private / "sdk/usr"
    cmake = private / "cmake/usr/bin/cmake"
    ninja = WORKSPACE / "bx/tools/bin/linux/ninja"
    out = WORKSPACE / "bgfx/.build/m0" / args.run_id
    out.mkdir(exist_ok=False)
    evidence = out / "evidence/M0/cmake"
    evidence.mkdir(parents=True)
    (out / "tmp").mkdir()
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "TMPDIR": str(out / "tmp"),
           "LD_LIBRARY_PATH": str(private / "cmake/usr/lib/x86_64-linux-gnu"),
           "CPATH": str(sdk / "include"), "LIBRARY_PATH": str(sdk / "lib/x86_64-linux-gnu")}
    metadata = {
        "run": args.run_id, "task": "M0-T10", "test": "BASE-02", "pins": REVISIONS,
        "source": f"https://github.com/bkaradzic/bgfx.cmake/tree/{WRAPPER}",
        "archive_sha256": ARCHIVE_SHA256, "environment": env, "commands": [], "results": {},
        "probe": {f: sha(HERE / f) for f in ("linux.py", "probe.py", "probe.cpp", "linux/CMakeLists.txt")},
    }

    def run(label, command, rejection=None):
        print(label, flush=True)
        start = time.monotonic()
        proc = subprocess.run(command, cwd=out, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        (evidence / (label + ".log")).write_bytes(proc.stdout)
        metadata["commands"].append({"label": label, "args": list(map(str, command)),
                                     "exit": proc.returncode, "seconds": round(time.monotonic() - start, 3)})
        (evidence / "commands.json").write_text(json.dumps(metadata["commands"], indent=2))
        if rejection:
            require(proc.returncode and rejection.encode() in proc.stdout, "insensitive wrong-path control")
        else:
            require(proc.returncode == 0, f"see {label}.log")
        return proc.stdout.decode(errors="replace")

    tracked = inputs()
    tools = [cmake, ninja, *(Path("/usr/bin") / name for name in ("c++", "cc", "nm", "ar", "ld"))]
    metadata["tools"] = {p.name: {"sha256": sha(p), "version": run(p.name, [p, "--version"]).splitlines()[0]}
                         for p in tools}
    with tarfile.open(args.archive) as tar:
        require(tar.pax_headers.get("comment") == WRAPPER, "archive revision mismatch")
        tar.extractall(out, filter="data")
    project = out / f"bgfx.cmake-{WRAPPER}"
    metadata["license_sha256"] = sha(project / "LICENSE")
    flags = [cmake, "-S", HERE / "linux", "-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM:FILEPATH={ninja}",
             f"-DM0_CMAKE_SOURCE:PATH={project}", "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
             f"-DCMAKE_PREFIX_PATH:PATH={sdk}", "-DCMAKE_CXX_FLAGS=-fno-exceptions -fno-rtti"]
    flags += [f"-D{name.upper()}_DIR:PATH={WORKSPACE / name}" for name in REVISIONS]
    run("substitution", [*flags, "-B", "negative", f"-DBGFX_DIR:PATH={WORKSPACE / 'bx'}"],
        rejection="M0 rejected BGFX_DIR")
    for name, mode in (("ordinary", "OFF"), ("amalgamated", "ON")):
        build = out / name
        run(name + "-configure", [*flags, "-B", build, f"-DBGFX_AMALGAMATED={mode}"])
        cache = (build / "CMakeCache.txt").read_text()
        for repo in REVISIONS:
            require(f"{repo.upper()}_DIR:PATH={WORKSPACE / repo}\n" in cache, f"wrong {repo} path")
        require("FETCHCONTENT_FULLY_DISCONNECTED:BOOL=ON" in cache and not (build / "_deps").exists(),
                "dependencies were not isolated")
        for filename in ("CMakeCache.txt", "compile_commands.json", "build.ninja"):
            shutil.copyfile(build / filename, evidence / f"{name}-{filename}")
        sources = inspect(build, mode == "ON", tracked)
        run(name + "-build", [cmake, "--build", build, "--target", "m0-resolution", "--parallel", "2"])
        deps = run(name + "-deps", [ninja, "-C", build, "-t", "deps"])
        relevant = {(build / line.strip()).resolve() for line in deps.splitlines() if line.startswith("    ")}
        for path in ["bgfx/include/bgfx/bgfx.h", "bgfx/include/bgfx/c99/bgfx.h",
                     "bx/include/bx/bx.h", "bimg/include/bimg/bimg.h", *sources]:
            require(WORKSPACE / path in relevant, f"missing compiler input {path}")
        exe = build / "m0-resolution"
        run(name + "-check", [exe])
        symbols = run(name + "-symbols", ["nm", "-C", "--defined-only", exe])
        link_map = build / "m0-resolution.map"
        shutil.copyfile(link_map, evidence / f"{name}.map")
        member = "amalgamated" if mode == "ON" else "bgfx"
        require(f"libbgfx.a({member}.cpp.o)" in link_map.read_text(), f"wrong library member in {name}")
        for prefix in ("bgfx_get_interface", "bgfx::getSupportedRenderers("):
            require(sum(f" T {prefix}" in line for line in symbols.splitlines()) == 1,
                    f"wrong definition count for {prefix}")
        outputs = [exe, link_map, *(build / "upstream/cmake").glob("*/*.a")]
        metadata["results"][name] = {"sources": sources, "sha256": {p.name: sha(p) for p in outputs}}
    inputs()
    metadata["result"] = "pass"
    (evidence / "resolution.json").write_text(json.dumps(metadata, indent=2))
    print(f"Both Linux CMake modes passed. See {evidence}")


if __name__ == "__main__":
    main()
