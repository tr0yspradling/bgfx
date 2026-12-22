"""Incremental offline pbr-assetc Release build for native Apple Silicon."""

import fcntl
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "m3"))
from build_bake_macos import capture, guard
from experiment import BGFX, CXX, ENV, MODES, native, read_json, require, sha256, verify_inputs


SOURCE = Path("tools/pbr-assetc")
UNITS = {name: SOURCE / (name + ".cpp") for name in
         ("main", "mesh", "scene", "tangents", "image", "sampling", "textures", "sections")}
UNITS["tangentspace"] = Path("3rdparty/meshoptimizer/src/tangentspace.cpp")
CODECS = {"../bimg/3rdparty/" + path for path in
          ("lodepng/lodepng.cpp", "lodepng/lodepng.h", "stb/stb_image.h")}
ROOT = BGFX / ".build/osx-arm64"
TOOL = ROOT / "bin/pbr-assetcRelease"
OBJECTS = ROOT / "obj/Release/pbr-assetc"
RECEIPT = TOOL.with_suffix(".json")


def dependencies(flags, unit):
    source = UNITS[unit]
    listing = capture(*flags, "-MM", "-MT", "t", source)
    require(listing.startswith("t: "), "unexpected dependency listing")
    paths = shlex.split(listing[3:].replace("\\\n", " "))
    require(str(source) in paths and all(not Path(p).is_absolute() and (
            (BGFX / p).resolve().is_relative_to(BGFX) or p in CODECS) for p in paths),
            "unexpected host include")
    return {p: sha256(BGFX / p) for p in sorted(set(paths))}


def inputs():
    native()
    repos = {}
    for name in ("bgfx", "bx", "bimg"):
        git = ["git", "--no-optional-locks", "-C", BGFX.parent / name]
        repos[name] = dict(head=capture(*git, "rev-parse", "HEAD"),
                           status=capture(*git, "status", "--porcelain"))
    verify_inputs(repos)
    flags = [*CXX, *MODES["release"], "-I3rdparty", "-I../bimg/3rdparty"]
    recipe = dict(flags=flags, builder=sha256(__file__),
                  compiler_sha256=sha256(capture("xcrun", "--find", "clang++")),
                  sdk=capture("xcrun", "--show-sdk-version"),
                  sdk_build=capture("xcrun", "--show-sdk-build-version"))
    deps = {unit: dependencies(flags, unit) for unit in UNITS}
    # Keep the fork's source archive rooted inside bgfx. Bind sibling codec
    # inputs by their hashes and the verified bimg revision in the receipt.
    recipe["codecs"] = {p: files.pop(p) for files in deps.values() for p in sorted(CODECS.intersection(files))}
    require(recipe["codecs"].keys() == CODECS, "missing pinned image decoder")
    require(any("3rdparty/cgltf/cgltf.h" in files for files in deps.values()), "missing cgltf")
    return dict(recipe=recipe, dependencies=deps, checkout=repos["bgfx"]["head"],
                pins={name: repos[name]["head"] for name in ("bx", "bimg")})


def build():
    native()
    for folder in (OBJECTS, TOOL.parent):
        require(folder.resolve() == folder, "redirected " + str(folder))
        folder.mkdir(parents=True, exist_ok=True)
    lock = OBJECTS / ".lock"
    require(not lock.is_symlink(), "redirected lock")
    with lock.open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        require(not RECEIPT.is_symlink(), "redirected receipt")
        previous = sha256(RECEIPT) if RECEIPT.exists() else None
        old = read_json(RECEIPT.read_text()) if RECEIPT.exists() else {}
        prior = old.get("config", {})
        objects = {unit: OBJECTS / (unit + ".o") for unit in UNITS}

        def check_outputs():
            guard(RECEIPT, previous)
            guard(TOOL, old.get("sha256"))
            for unit, path in objects.items():
                guard(path, old.get("objects", {}).get(unit))

        check_outputs()
        config = inputs()
        changed = [unit for unit, path in objects.items() if not path.exists()
                   or config["recipe"] != prior.get("recipe")
                   or config["dependencies"][unit] != prior.get("dependencies", {}).get(unit)]
        if not changed and TOOL.exists() and prior == config:
            return old, [], False

        with tempfile.TemporaryDirectory(dir=OBJECTS) as temp:
            stage = Path(temp)
            flags = config["recipe"]["flags"]
            outputs = objects.copy()
            for unit in changed:
                outputs[unit] = stage / objects[unit].name
                argv = [*flags, "-c", UNITS[unit], "-o", outputs[unit]]
                subprocess.run(argv, cwd=BGFX, env=ENV, check=True)
            binary = stage / TOOL.name
            subprocess.run([*flags, *outputs.values(), "-o", binary], cwd=BGFX, env=ENV, check=True)
            require(inputs() == config, "inputs changed during build")
            record = dict(config=config, sha256=sha256(binary),
                          objects={unit: sha256(path) for unit, path in outputs.items()})
            receipt = stage / RECEIPT.name
            receipt.write_text(json.dumps(record, sort_keys=True, indent=2) + "\n")
            check_outputs()
            for unit in changed:
                outputs[unit].replace(objects[unit])
            binary.replace(TOOL)
            receipt.replace(RECEIPT)
            return record, changed, True


if __name__ == "__main__":
    os.umask(0o077)
    result, compiled, linked = build()
    print(json.dumps(dict(tool=str(TOOL), sha256=result["sha256"], compiled=compiled, linked=linked)))
