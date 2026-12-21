"""Build or reuse the ordinary Debug or Release package on Apple Silicon."""

import argparse
from contextlib import contextmanager
import ctypes
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "m1"))
from build_macos import BGFX, DEPENDENCIES, GENIE, OUTPUT, command, verify_inputs
from check_macos import capture, link_args, listing
from link_map import audit
from package_id import UPSTREAM, package_record, verify_versions
from run import output, sha256
sys.path.pop(0)


BASE = BGFX / ".build/pbr"
MAC01 = "9fac8694a0fbd82d8f73f64c8f5963d55e5b60800078ce52d47ff0f1ae20fc0e"
MODES = ("Debug", "Release")


def libraries(mode):
    if mode not in MODES:
        raise ValueError("expected Debug or Release")
    return [f"lib/lib{name}{mode}.a" for name in ("bgfx", "bimg", "bx")]


LIBS = libraries("Release")
RECIPE = ("Makefile", "bgfx.make", "bimg.make", "bx.make")


def native():
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise ValueError("requires native macOS arm64")


def shaderc() -> Path:
    native()
    root = BGFX / ".build/m0/mac01"
    archive = root / "M0-mac01.zip"
    if sha256(archive) != MAC01:
        raise ValueError("M0 mac01 archive digest mismatch")
    with zipfile.ZipFile(archive) as z:
        prior = json.loads(z.read("evidence/M0/shader-smoke/manifest.json"))
    tool = root / "ord/bgfx" / OUTPUT / "shadercRelease"
    include = "src/bgfx_shader.sh"
    if (prior["source_pins"] != dict(bgfx=UPSTREAM, **DEPENDENCIES)
            or prior["row"] != "ord" or prior["profile"] != "metal"
            or sha256(tool) != prior["compiler"]["sha256"]
            or sha256(BGFX / include) != prior["inputs"][include]["sha256"]
            or output(tool, "--version") != prior["version"] or "1.19.178" not in prior["version"]):
        raise ValueError("unexpected M0 Metal compiler, pins or shader include")
    return tool


def hashes(root, paths):
    result = {}
    for path in paths:
        if path.is_symlink():
            raise ValueError(f"unexpected symbolic link {path}")
        if path.is_file():
            result[str(path.relative_to(root))] = sha256(path)
    return result


def inventory():
    return hashes(BGFX.parent, (p for repo in ("bgfx", *DEPENDENCIES)
                               for sub in ("src", "include", "scripts", "3rdparty")
                               for p in (BGFX.parent / repo / sub).rglob("*")))


def core_key(sources):
    return {k: v for k, v in sources.items()
            if k not in ("bgfx/src/pbr.cpp", "bgfx/include/bgfx/pbr.h")
            and not k.startswith("bgfx/src/pbr/")}


def inputs():
    native()
    verify_versions(BGFX)
    git = {}
    for name in ("bgfx", *DEPENDENCIES):
        args = ["git", "--no-optional-locks", "-C", BGFX.parent / name]
        git[name] = dict(head=output(*args, "rev-parse", "HEAD"),
                         status=output(*args, "status", "--porcelain", "-uall").splitlines())
    verify_inputs(git)
    return dict(git=git, arch="arm64", sdk=output("xcrun", "--show-sdk-version"),
                compiler=dict(sha256=sha256(output("xcrun", "--find", "clang++"))),
                local_inputs=inventory())


def identity(info, folder, mode="Release"):
    if any(not (folder / name).is_file() for name in RECIPE):
        raise ValueError("incomplete development package recipe")
    recipe = {name: sha256(folder / name) for name in RECIPE}
    recipe.update(genie=sha256(BGFX / GENIE), config=mode.lower(), pbr=True, stamp_target="pbr.o")
    record = package_record(info, "ordinary", mode, recipe)
    return dict(record, commit=info["git"]["bgfx"]["head"],
                compatibility=record["inputs"]["compatibility"])


def artifacts(folder):
    return hashes(folder, [*(folder / "include").rglob("*"), *(folder / "lib").rglob("*"),
                           folder / "probe", folder / "link.map", folder / "match.log"])


def verify_package(folder: Path, *, info=None) -> dict:
    record = json.loads((folder / "package.json").read_text())
    if not isinstance(record, dict) or not isinstance(record.get("inputs"), dict):
        raise ValueError("invalid package record")
    mode = record["inputs"].get("mode")
    libs = libraries(mode)
    expected = identity(inputs() if info is None else info, folder, mode)
    if any(record.get(k) != v for k, v in expected.items()):
        raise ValueError("stale package inputs or wrong build identity")
    actual = artifacts(folder)
    headers = {name.split("/", 1)[1]: digest for name, digest in expected["inputs"]["local"].items()
               if name.split("/", 1)[1].startswith("include/")}
    if headers != {k: v for k, v in actual.items() if k.startswith("include/")}:
        raise ValueError("staged headers do not match the source inventory")
    required = [*libs, "include/bgfx/pbr.h", "probe", "link.map", "match.log"]
    if any(k not in actual for k in required) or actual != record.get("sha256"):
        raise ValueError("missing or changed package artifacts")
    return record


def build(root, folder, info, mode, previous):
    command(root, folder / "genie.log", BGFX / GENIE, "--with-pbr", "--gcc=osx-arm64", "gmake")
    project = root / ".build/projects/gmake-osx-arm64"
    for name in RECIPE:
        shutil.copyfile(project / name, folder / name)
    record = identity(info, folder, mode)
    stamps = [f'-DBGFX_PBR_BUILD_ID="{record["build_id"]}"',
              f'-DBGFX_PBR_FORK_COMMIT="{record["commit"]}"']
    # Only PBR consumes the stamps. Cache other objects under their complete
    # input tuple and unpack into a fresh tree, never reuse an old archive.
    core = dict(record["inputs"], local=core_key(info["local_inputs"]))
    key = hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()
    cache = folder / ".objects"
    objects = root / ".build/osx-arm64/obj" / mode
    reusable = previous is not None and previous["cache"]["key"] == key
    record["cache"] = dict(key=key, reused=reusable)
    if reusable:
        # The complete old package, including every object, was verified under the lock.
        prior = BASE / mode / ".objects"
        for obj in prior.rglob("*.o"):
            dest = objects / obj.relative_to(prior)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(obj, dest)
    command(root, folder / "make.log", "/usr/bin/make", "-j8", "-C", project, f"config={mode.lower()}",
            "verbose=1", "CC=/usr/bin/clang", "CXX=/usr/bin/clang++", "AR=/usr/bin/ar",
            "CPPFLAGS=$(if $(filter %/pbr.o,$@)," + shlex.join(stamps) + ")", "bgfx", "bimg", "bx")
    for dep in objects.rglob("*.d"):
        if dep.name != "pbr.d" and re.search(r"/(src/pbr/|bgfx/pbr\.h)", dep.read_text()):
            raise ValueError(f"cannot cache PBR-dependent object: {dep}")
    for obj in objects.rglob("*.o"):
        if obj.name != "pbr.o":
            target = cache / obj.relative_to(objects)
            target.parent.mkdir(parents=True, exist_ok=True)
            obj.rename(target)
    for name in ("bgfx", *DEPENDENCIES):
        shutil.copytree(root.parent / name / "include", folder / "include", dirs_exist_ok=True)
    (folder / "lib").mkdir()
    for name in libraries(mode):
        shutil.copyfile(root / OUTPUT / Path(name).name, folder / name)
    return record


def check(folder, record):
    libs = [folder / name for name in libraries(record["inputs"]["mode"])]
    obj = folder / "build_id.o"
    command(folder, folder / "compile.log", "xcrun", "clang++", "-arch", "arm64", "-std=c++20",
            "-Wall", "-Wextra", "-Werror", "-pedantic", "-fno-exceptions", "-fno-rtti",
            "-Iinclude", "-c", BGFX / "tests/pbr/m1/build_id.cpp", "-o", obj)
    command(folder, folder / "link.log", *link_args(obj, libs, folder))
    members = listing(folder / "members.txt", "ar", "-t", libs[0])
    symbols = listing(folder / "symbols.txt", "nm", "-U", libs[0])
    record["audit"] = audit(libs[0], members, symbols, (folder / "link.map").read_text(errors="replace"),
                            amalgamated=False, enabled=True)
    args = [record[k] for k in ("build_id", "commit", "compatibility")]
    if capture(folder, folder / "match.log", [folder / "probe", *args]) != (0, " ".join(args) + "\n"):
        raise ValueError("runtime package mismatch")


@contextmanager
def package_lock(*, writer=False):
    if BASE.resolve() != BASE or (BASE / ".lock").is_symlink():
        raise ValueError("redirected development output")
    BASE.mkdir(parents=True, exist_ok=True)
    with (BASE / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX if writer else fcntl.LOCK_SH)
        yield


def managed_files(folder):
    files = {}
    for path in folder.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f"unexpected package entry: {path}")
        if path != folder / ".inventory.json":
            files[str(path.relative_to(folder))] = None if path.is_dir() else sha256(path)
    return files


def inspect_slot(folder):
    inventory_path = folder / ".inventory.json"
    if (folder.is_symlink() or inventory_path.is_symlink() or not inventory_path.is_file()
            or json.loads(inventory_path.read_text()) != managed_files(folder)):
        raise ValueError(f"unmanaged or changed files in {folder}, refusing to replace")
    record = json.loads((folder / "package.json").read_text())
    if record["inputs"]["mode"] != folder.name:
        raise ValueError("wrong package configuration")
    return record


def publish(stage, folder, previous):
    if previous and inspect_slot(folder) != previous:
        raise ValueError("previous package changed during build")
    # Darwin sys/stdio.h. Exchange entire directories in one operation so
    # even an interrupted writer leaves a verified package at the live path.
    rename_swap, rename_excl = 0x2, 0x4
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(os.fsencode(stage), os.fsencode(folder), rename_swap if previous else rename_excl):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), folder)


def ensure_package(mode):
    if mode not in MODES:
        raise ValueError("expected Debug or Release")
    folder = BASE / mode
    with package_lock(writer=True):
        previous = inspect_slot(folder) if folder.exists() or folder.is_symlink() else None
        info = inputs()
        if previous and previous["build_id"] == identity(info, folder, mode)["build_id"]:
            return verify_package(folder, info=info)
        # Do not disturb the last verified package during a failed or concurrent build.
        with tempfile.TemporaryDirectory(dir=BASE) as scratch:
            tmp = Path(scratch)
            stage = tmp / "package"
            stage.mkdir()
            (stage / "inputs.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n")
            for name, digest in info["local_inputs"].items():
                dest = tmp / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(BGFX.parent / name, dest)
                if sha256(dest) != digest:
                    raise ValueError(f"input changed during snapshot: {name}")
            record = build(tmp / "bgfx", stage, info, mode, previous)
            check(stage, record)
            record.update(sha256=artifacts(stage), utc=datetime.now(timezone.utc).isoformat(),
                          command=sys.orig_argv)
            (stage / "package.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
            verify_package(stage)
            (stage / ".inventory.json").write_text(json.dumps(managed_files(stage), sort_keys=True))
            publish(stage, folder, previous)
            return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=MODES, nargs="?", default="Release")
    args = parser.parse_args()
    record = ensure_package(args.mode)
    print(BASE / args.mode, record["build_id"])


if __name__ == "__main__":
    main()
