"""ASSET-01. Load the prepared painted triangle on native Apple Silicon Metal."""

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from build_asset_macos import BGFX, TOOL, build
from dev_macos import BASE, ensure_package
from experiment import (CXX, MODES, freeze, metadata, native, read_json, require, run_command,
                        save, sha256, verify)
from renderer_macos import hardware
from run_schema import SUITE, VERSIONS, destination
from sample_macos import build_sample, validate_host
from texture_cases import triangle


def check_host(host, report):
    validate_host(host, report)
    require(host["metadata"] == dict(vertices=3, indices=3, primitives=1, instances=2, parity=[1, -1],
                                     materials=1, textures=3, masked=True, metallic=.25, roughness=.5,
                                     roles=[0, 1, 2]), "Unexpected scene")
    before, loaded = host["before"], host["loaded"]
    require(len(before) == len(loaded) == 11 and before == host["released"] == host["after"],
            "Unexpected counts after unload")
    # MetalHost reports index buffers, textures and vertex buffers at 3, 7 and 9.
    require([loaded[i] - before[i] for i in (3, 7, 9)] == [1, 3, 1], "Missing scene resources")
    reads = host["readbacks"]
    require(len(reads) == 6, "Missing texture levels")
    for i, row in enumerate(reads):
        require((row["texture"], row["mip"]) == divmod(i, 2) and row["matched"] is True
                and row["bytes"] == (16 if i % 2 else 64) and row["ready"] <= row["completed"]
                and row["completed"] in host["frame_ids"], "Unexpected texture readback")


def capture(folder, report):
    report["hardware"] = hardware(report["device"])
    tool, _, _ = build()
    report["tool"] = tool
    inputs = [SUITE / name for name in (
        "run_scene.py", "build_asset_macos.py", "scene.cpp", "scene_macos.mm", "test_scene_pack.py",
        "run_schema.py", "asset_source.py", "asset_schema.py", "schema_cases.py", "texture_cases.py",
        "texture_checks.py", "sampler_cases.py", "mesh_input.py")]
    inputs += ["tools/pbr-assetc/asset_pack.py", "examples/pbr-common/metal_host.h", "include/bgfx/pbr.h",
               "src/pbr.cpp", "src/pbr", "tests/pbr/m1/mock_device.h", "tests/pbr/m1/renderer_macos.py",
               "tests/pbr/m1/run.py", "tests/pbr/m1/build_macos.py", "tests/pbr/m1/package_id.py",
               "tests/pbr/m2/experiment.py", "tests/pbr/m3/bimg_host.py", "tests/pbr/m3/build_bake_macos.py",
               "tests/pbr/common/dev_macos.py", "tests/pbr/common/sample_macos.py", "tests/pbr/common/input_archive.py"]
    for unit in tool["config"]["dependencies"].values():
        inputs.extend(unit)
    archive = folder / "sources.zip"
    report["archive"] = freeze(BGFX, archive, inputs)
    run_command(folder, report, "unit", [sys.executable, "-B", "-m", "unittest", "discover",
                                        "-s", SUITE, "-p", "test_scene_pack.py", "-v"])
    tests = (folder / "unit.stderr").read_text()
    require("Ran 2 tests" in tests and tests.endswith("\nOK\n"), "Expected both scene tests")
    for ext in ("gltf", "glb"):
        source = triangle("painted." + ext).write(folder)
        run_command(folder, report, "prepare-" + ext, [sys.executable, "-B", "tools/pbr-assetc/asset_pack.py",
                                                     source, folder / ext])
        manifest = read_json((folder / ext / "manifest.json").read_bytes())
        require(manifest["lighting"] == VERSIONS and manifest["source_sha256"] == sha256(source)
                and manifest["tool_sha256"] == tool["sha256"] == sha256(TOOL)
                and manifest["sha256"] == sha256(folder / ext / "scene.bin"), "Wrong scene inputs")
        report[ext] = dict(source=manifest["source_sha256"], scene=manifest["sha256"], bytes=manifest["bytes"])
    require(report["gltf"]["scene"] == report["glb"]["scene"], "Different prepared data")
    with tempfile.TemporaryDirectory() as temp:
        # The CPU fixture links a simulated device in place of the renderer.
        cpu = Path(temp) / "scene"
        run_command(folder, report, "compile-cpu", [*CXX, *MODES["release"], "-Iinclude", "-DBGFX_CONFIG_PBR=1",
                    "-DBGFX_PBR_MOCK_DEVICE=1", "-x", "objective-c++", SUITE / "scene.cpp", "src/pbr.cpp", "-o", cpu])
        report["cpu"] = read_json(run_command(folder, report, "cpu", [cpu, folder / "gltf/scene.bin"]))
        require(report["cpu"] == dict(copies=8, mips=6), "Unexpected queued data")
        ensure_package("Release")
        probe = build_sample(Path(temp), BASE / "Release", SUITE / "scene_macos.mm", report)
        for log in ("compile.log", "link.log", "link.map"):
            shutil.copyfile(probe.parent / log, folder / log)
        report["host"] = read_json(run_command(folder, report, "metal", [probe], cwd=folder / "glb"))
        check_host(report["host"], report)
    verify(BGFX, archive, report["archive"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--device", required=True)
    args = parser.parse_args()
    native()
    os.chdir(BGFX)
    os.umask(0o077)
    folder = destination(BGFX / ".build/m4", args.run)
    folder.mkdir(parents=True)
    report = dict(task="M4-T05", test="ASSET-01", run=args.run, device=args.device, result="fail",
                  scope="Prepared scene upload and unload", configuration="Release", seed=None,
                  command=sys.orig_argv, utc=datetime.now(timezone.utc).isoformat(), release="unqualified")
    try:
        meta = metadata()
        meta.pop("source_sha256")
        report.update(meta)
        capture(folder, report)
        report["result"] = "pass"
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        report["error"] = str(error)
        print(error, file=sys.stderr)
    finally:
        save(folder / "load-scene.json", report)
    print(report["result"], folder / "load-scene.json")
    return int(report["result"] != "pass")


if __name__ == "__main__":
    sys.exit(main())
