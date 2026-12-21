"""Build the M1 static library matrix in fresh macOS arm64 workspaces."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys

from package_id import package_record, verify_versions
from run import BGFX, metadata, output, sha256


GENIE = "../bx/tools/bin/darwin/genie"
CHECKPOINT = "c86043ec8d573a93355e5d087beafe0088db30ee"
DEPENDENCIES = {"bx": "dd48339d99bc5e5e54e16747779c909c8c95bb61",
                "bimg": "8ac8ecf85671fb4923bf8e4ca53c1af38563298a"}
OUTPUT = Path(".build/osx-arm64/bin")
MODES = ("Debug", "Release")
ROUTES = ("ordinary", "generated", "direct")
STOCK_EXAMPLES = ("example-01-cubes", "example-18-ibl", "example-25-c99")
ENV = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "DEVELOPER_DIR") if k in os.environ}
DIRECT = """-D__STDC_LIMIT_MACROS -D__STDC_FORMAT_MACROS -D__STDC_CONSTANT_MACROS
    -I../bx/include/compat/osx -I3rdparty -I../bimg/include -I../bx/include
    -I3rdparty/khronos -Iinclude -Wall -Wextra -g -std=c++20 -fno-rtti -fno-exceptions
    -arch arm64 -Wno-unused-command-line-argument -Wfatal-errors -Wunused-value -Wundef
    -x objective-c++""".split()


def command(cwd, log, *args):
    with log.open("xb") as stream:
        stream.write(f"cwd = {cwd}\n$ {shlex.join(map(str, args))}\n".encode())
        stream.flush()
        proc = subprocess.run(args, cwd=cwd, env=ENV, stdout=stream, stderr=subprocess.STDOUT)
        stream.write(f"\nexit={proc.returncode}\n".encode())
    if proc.returncode:
        raise RuntimeError(f"command failed, see {log}")


def verify_inputs(revisions):
    for repo in ("bgfx", *DEPENDENCIES):
        root = BGFX.parent / repo
        git = ["git", "--no-optional-locks", "-C", root]
        top, shallow, head = output(*git, "rev-parse", "--show-toplevel",
                                    "--is-shallow-repository", "HEAD").splitlines()
        if Path(top) != root or shallow != "false" or head != revisions[repo]["head"]:
            raise ValueError(f"expected an unchanged full-history checkout at {root}")
        if repo == "bgfx":
            subprocess.run([*git, "merge-base", "--is-ancestor", CHECKPOINT, head], check=True)
        elif head != DEPENDENCIES[repo] or revisions[repo]["status"]:
            raise ValueError(f"expected clean {repo} at {DEPENDENCIES[repo]}")


def snapshot(dest, revisions):
    """Export tracked inputs plus local changes, leaving all build products behind."""
    inputs = {}
    for repo in ("bgfx", "bx", "bimg"):
        root = BGFX.parent / repo
        target = dest / repo
        target.mkdir(parents=True)
        git = ["git", "--no-optional-locks", "-C", root]
        head = revisions[repo]["head"]
        with subprocess.Popen([*git, "archive", head], stdout=subprocess.PIPE) as archive:
            subprocess.run(["tar", "-xf", "-", "-C", target], stdin=archive.stdout, check=True)
            if archive.wait():
                raise RuntimeError(f"failed to export {repo}")
        changed = subprocess.check_output([*git, "diff", "--name-only", "-z", head])
        added = subprocess.check_output([*git, "ls-files", "--others", "--exclude-standard", "-z"])
        for name in os.fsdecode(changed + added).split("\0"):
            if not name:
                continue
            if repo != "bgfx":
                raise ValueError(f"expected clean {repo}, found {name}")
            source = root / name
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / name)
            inputs[name] = sha256(target / name)
    return inputs


def recipe(log, route, mode, enabled=True):
    if route != "direct":
        return ["bgfx.make", sha256(log / "bgfx.make"), f"config={mode.lower()}"]
    opt = ["-O0", "-D_DEBUG", "-DBX_CONFIG_DEBUG=1"] if mode == "Debug" else [
        "-O3", "-DNDEBUG", "-DBX_CONFIG_DEBUG=0"]
    return [*DIRECT, *opt, f"-DBGFX_CONFIG_PBR={int(enabled)}"]


def clone_source(source, dest):
    if sys.platform == "darwin":
        # APFS clones share blocks until written. cp falls back to copying.
        dest.mkdir()
        subprocess.run(["/bin/cp", "-cR", str(source) + "/", dest], check=True)
    else:
        shutil.copytree(source, dest, symlinks=True)


def scratch_files(run, inactive):
    """Recognize only matrix intermediates under each private build root."""
    for route in ROUTES:
        for state in ("on", "off"):
            root = run / f"{route}-{state}" / "bgfx"
            if route == "direct":
                files = [root / ".build" / mode / "amalgamated.o" for mode in MODES]
            else:
                obj = root / OUTPUT.parent / "obj"
                # T02's duplicate archive member control consumes the standalone PBR object.
                files = [p for p in obj.rglob("*") if p.suffix in (".o", ".d") and p.name != "pbr.o"]
                if not inactive and state == "off":
                    for sample in (root / "examples").glob("[0-9][0-9]-*"):
                        if not sample.is_dir() or int(sample.name[:2]) >= 57:
                            continue
                        app = root / OUTPUT / f"example-{sample.name}.app"
                        mac = app / "Contents/MacOS"
                        for mode in MODES:
                            name = app.stem + mode
                            files.extend([mac / name, mac / (name + ".dSYM") /
                                          "Contents/Resources/DWARF" / name])
                            if sample.name == "50-headless":
                                files.extend([app.parent / name, app.parent / (name + ".dSYM") /
                                              "Contents/Resources/DWARF" / name])
            for path in files:
                if path.is_file() and path.resolve() == path:
                    st = path.stat()
                    yield str(path.relative_to(run)), [st.st_dev, st.st_ino, st.st_ctime_ns,
                                                       st.st_mtime_ns, st.st_size]


def release_scratch(run, info, *, compatibility=False):
    """Only successful new runs own a scratch inventory. Keep changed files."""
    inactive = info.get("inactive", False)
    if inactive != compatibility or not info.get("scratch"):
        return
    for name, signature in scratch_files(run, inactive):
        if info["scratch"].get(name) == signature:
            (run / name).unlink()


def build(run, evidence, route, enabled, jobs, info):
    label = f"{route}-{'on' if enabled else 'off'}"
    print("Building", label, flush=True)
    root = run / label / "bgfx"
    log = evidence / label
    log.mkdir()
    clone_source(run / "source", root.parent)
    project = ".build/projects/gmake-osx-arm64"
    if route == "direct":
        (root / OUTPUT).mkdir(parents=True)
    else:
        flags = ["--with-pbr"] if enabled else ["--with-examples"]
        if enabled and info.get("inactive"):
            flags.append("--with-examples")
        if route == "generated":
            flags.append("--with-amalgamated")
        command(root, log / "genie.log", GENIE, *flags, "--with-shared-lib", "--gcc=osx-arm64", "gmake")
        for name in ("Makefile", "bgfx.make", "bgfx-shared-lib.make"):
            shutil.copy2(root / project / name, log / name)

    for mode in MODES:
        stamp = []
        if enabled:
            package = package_record(info, route, mode, recipe(log, route, mode))
            (log / f"{mode}-package.json").write_text(json.dumps(package, indent=2) + "\n")
            stamp = [f'-DBGFX_PBR_BUILD_ID="{package["build_id"]}"',
                     f'-DBGFX_PBR_FORK_COMMIT="{info["git"]["bgfx"]["head"]}"']
        if route == "direct":
            flags = recipe(log, route, mode, enabled)
            obj = root / ".build" / mode / "amalgamated.o"
            obj.parent.mkdir()
            command(root, log / f"{mode}.log", "xcrun", "clang++", *flags, *stamp,
                    "-c", "src/amalgamated.cpp", "-o", obj)
            command(root, log / f"{mode}-ar.log", "xcrun", "ar", "-rcs",
                    OUTPUT / f"libbgfx{mode}.a", obj)
        else:
            targets = ["bgfx", "bgfx-shared-lib", "bimg"] if enabled else ["all"]
            if info.get("inactive"):
                targets = ["bgfx", "bgfx-shared-lib", "bimg", *STOCK_EXAMPLES]
            options = [f"CPPFLAGS={shlex.join(stamp)}"] if enabled else []
            command(root, log / f"{mode}.log", "make", f"-j{jobs}", "-C", project,
                    f"config={mode.lower()}", "verbose=1", *options, *targets)
        print(label, mode, "built", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--enabled-only", action="store_true", help="rebuild the six M1-T03 rows")
    mode.add_argument("--inactive", action="store_true", help="M1-T11 with the three M0 examples in both states")
    parser.add_argument("--jobs", type=int, default=6, help="jobs per make in two concurrent builds")
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("native macOS arm64 required")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,23}", args.run_id) or args.jobs < 1:
        parser.error("use a fresh short run ID and positive job count")
    os.chdir(BGFX)
    run = BGFX / ".build/m1" / args.run_id
    if run.exists() or run.resolve() != run:
        parser.error("choose a fresh run ID under .build/m1/")
    info = metadata()
    verify_inputs(info["git"])
    evidence = run / "evidence/M1/link-maps"
    evidence.mkdir(parents=True)
    info.update(utc=datetime.now(timezone.utc).isoformat(), command=sys.orig_argv,
                enabled_only=args.enabled_only, inactive=args.inactive,
                local_inputs=snapshot(run / "source", info["git"]))
    if os.path.lexists(run / "source/bgfx/.build"):
        raise ValueError("snapshot contains build outputs")
    verify_versions(run / "source/bgfx")
    (evidence / "inputs.json").write_text(json.dumps(info, indent=2) + "\n")
    states = (True,) if args.enabled_only else (False, True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [pool.submit(build, run, evidence, route, enabled, args.jobs, info)
                 for route in ROUTES for enabled in states]
        for task in tasks:
            task.result()
    info["scratch"] = dict(scratch_files(run, args.inactive))
    (evidence / "inputs.json").write_text(json.dumps(info, indent=2) + "\n")


if __name__ == "__main__":
    main()
