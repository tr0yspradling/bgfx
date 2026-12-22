"""LIGHT-01. Compare glTF, GLB and hand-authored lights on native Apple Silicon Metal."""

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
from environment_probe import pixels, stage_sky
from experiment import (CXX, ENV, MODES, freeze, location, metadata, native, read_json, require,
                        run_command, save, sha256, verify, verify_inputs)
from light_cases import TOLERANCE, assess, cases, encode_probes, source
from metal_test import SOURCES, basis_for, check_host, surface
from programs import compile_programs, stage_programs
from renderer_macos import hardware
from run_packages import verified
from run_schema import SUITE, VERSIONS, destination, lighting, verify_cases
from sample_macos import build_sample


def prior_inputs(run, report):
    # The study predates scene loading. Reuse its measured inputs without
    # requiring today's renderer sources to match that earlier executable.
    root = destination(BGFX / ".build/m4", run)
    path = root / "schema-cases.json"
    old = read_json(path.read_bytes())
    require(old["result"] == "pass" and old["task"] == "M4-T01" and old["run"] == run
            and old["archive"]["sha256"] == sha256(root / "sources.zip"), "Unverified source study")
    verify_cases(root, old["measurements"])
    review = location("M3", old["study"])
    record = read_json((review / "review.json").read_bytes())
    require(record["result"] == "pass" and record["task"] == "M3-T10" and not record["request"]["preview"]
            and lighting(review, record) == old["lighting"], "Changed lighting evidence")
    report.update(schema_sha256=sha256(path), lighting=old["lighting"])
    return verified(old["lighting"]["bakes"], ["studio"])


def prepare(folder, report):
    tool, _, _ = build()
    report["tool"] = tool
    inputs = [*SOURCES, "tools/pbr-assetc/asset_pack.py", "examples/pbr-common/environment_macos.h",
              "tests/pbr/m1/mock_device.h", "tests/pbr/m1/run.py", "tests/pbr/m1/build_macos.py",
              "tests/pbr/m1/package_id.py", "tests/pbr/common/dev_macos.py", "tests/pbr/common/input_archive.py",
              "tests/pbr/m2/experiment.py", "tests/pbr/m2/lighting.cpp", "tests/pbr/m3/environment_probe.py",
              "tests/pbr/m3/run_packages.py", "tests/pbr/m3/run_reflectance.py", "tests/pbr/m3/build_bake_macos.py",
              "tests/pbr/m3/bimg_host.py", "tools/pbr-bake/pack.py", "src/bgfx_shader.sh"]
    inputs.extend(SUITE / name for name in ("run_lights.py", "light_cases.py", "lights_macos.mm",
                  "test_light_pack.py", "run_schema.py", "schema_cases.py", "build_asset_macos.py",
                  "asset_source.py", "asset_schema.py", "mesh_input.py"))
    for unit in tool["config"]["dependencies"].values():
        inputs.extend(unit)
    report["archive"] = freeze(BGFX, folder / "sources.zip", inputs)
    report["receivers"] = cases()
    (folder / "probes.bin").write_bytes(encode_probes(report["receivers"]))
    report["probes_sha256"] = sha256(folder / "probes.bin")
    save(folder / "request.json", report)
    run_command(folder, report, "unit", [sys.executable, "-B", "-m", "unittest", "discover",
                                        "-s", SUITE, "-p", "test_light_pack.py", "-v"])
    log = (folder / "unit.stderr").read_text()
    require("Ran 4 tests" in log and log.endswith("\nOK\n"), "Expected all light packing tests")
    for ext in ("gltf", "glb"):
        path = folder / ("lights." + ext)
        path.write_bytes(source(ext))
        cli = [sys.executable, "-B", "tools/pbr-assetc/asset_pack.py"]
        run_command(folder, report, "prepare-" + ext, [*cli, path, folder / ext])
        manifest = read_json((folder / ext / "manifest.json").read_bytes())
        require(manifest["schema"] == 2 and manifest["sections"]["lights"]["count"] == 9
                and not manifest["warnings"] and manifest["lighting"] == VERSIONS
                and manifest["tool_sha256"] == tool["sha256"] == sha256(TOOL)
                and manifest["source_sha256"] == sha256(path)
                and manifest["sha256"] == sha256(folder / ext / "scene.bin"), "Wrong prepared scene")
        report[ext] = dict(source=sha256(path), scene=manifest["sha256"], bytes=manifest["bytes"],
                           manifest=sha256(folder / ext / "manifest.json"))
        for index, limit in ((0, "Maximum 1 directional"), (1, "Maximum 8 point and spot")):
            name = f"overflow-{index}-{ext}"
            bad = folder / (name + "." + ext)
            bad.write_bytes(source(ext, index))
            output = folder / name
            run_command(folder, report, name, [*cli, bad, output], expected=2)
            diagnostic = (folder / (name + ".stderr")).read_text()
            require("light-limit at /nodes/11/" in diagnostic and limit in diagnostic and not output.exists(),
                    "Expected an explicit light limit before packing")
            report[ext][name] = dict(source=sha256(bad), diagnostic=diagnostic.splitlines()[-1])
    require(report["gltf"]["scene"] == report["glb"]["scene"], "Scene payloads differ")


def capture(folder, report, root, bake):
    table = basis_for(report["lighting"])
    require(sha256(table) == report["lighting"]["table_sha256"], "Wrong reflectance table")
    entry = bake["packages"]["studio"]
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp).resolve()
        cpu = tmp / "lighting"
        run_command(folder, report, "compile-cpu", [*CXX, *MODES["release"], "-Iinclude", "-DBGFX_CONFIG_PBR=1",
                    "-DBGFX_PBR_MOCK_DEVICE=1", "-x", "objective-c++", "tests/pbr/m2/lighting.cpp",
                    "src/pbr.cpp", "-o", cpu])
        require(run_command(folder, report, "cpu", [cpu, table]) == "lighting lifecycle passed\n",
                "Missing CPU light checks")
        ensure_package("Release")
        probe = build_sample(tmp, BASE / "Release", SUITE / "lights_macos.mm", report)
        for log in ("compile.log", "link.log", "link.map"):
            shutil.copyfile(tmp / log, folder / log)
        specs = {}
        for name in ("surface", "environment", "punctual", "punctual-environment"):
            defines = ["PBR_GEOMETRY=1"]
            if "environment" in name:
                defines.append("PBR_ENVIRONMENT=2")
            if "punctual" in name:
                defines.append("PBR_PUNCTUAL=1")
            specs[name] = surface(defines=defines)
        compile_programs(folder, report["package"]["build_id"], specs, report)
        cwd = tmp / "run"
        cwd.mkdir()
        env = {**ENV, **stage_programs(folder, cwd, report)}
        stage_sky(root / "studio", cwd / "studio", entry)
        staged = {"gltf.bin": (folder / "gltf/scene.bin", report["gltf"]["scene"]),
                  "glb.bin": (folder / "glb/scene.bin", report["glb"]["scene"]),
                  "table.bin": (table, report["lighting"]["table_sha256"]),
                  "probes.bin": (folder / "probes.bin", report["probes_sha256"])}
        for name, (path, digest) in staged.items():
            shutil.copyfile(path, cwd / name)
            require(sha256(cwd / name) == digest, "Changed staged " + name)
        try:
            host = read_json(run_command(folder, report, "metal", [probe, entry["key"], entry["index_sha256"]],
                                         cwd=cwd, env=env))
        finally:
            if (cwd / "pixels.bin").exists():
                shutil.copyfile(cwd / "pixels.bin", folder / "pixels.bin")
        report["host"] = host
        check_host(host, report)
        require(host["collision_rejected"] is True and host["overflow_rejected"] is True,
                "Light array conflict or overflow accepted")
    image = folder / "pixels.bin"
    report["pixels_sha256"] = sha256(image)
    values = pixels(image, host, 1, 1, 3*len(report["receivers"]))[:, 0, 0, :]
    require((values[:, 3] == 1).all(), "Receiver not drawn")
    csv = folder / "light-units.csv"
    report["results"] = assess(csv, report["receivers"], values[:, :3].tolist())
    report["csv_sha256"] = sha256(csv)
    verify(BGFX, folder / "sources.zip", report["archive"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--schema", required=True, help="M4-T01 run with an approved M3 study")
    parser.add_argument("--device", required=True)
    args = parser.parse_args()
    native()
    os.chdir(BGFX)
    os.umask(0o077)
    folder = destination(BGFX / ".build/m4", args.run)
    folder.mkdir(parents=True)
    report = dict(task="M4-T06", test="LIGHT-01", run=args.run, schema=args.schema, device=args.device,
                  configuration="Release", release="unqualified", result="fail", seed=None, tolerance=TOLERANCE,
                  command=sys.orig_argv, utc=datetime.now(timezone.utc).isoformat())
    try:
        meta = metadata()
        meta.pop("source_sha256")
        verify_inputs(meta["git"])
        report.update(meta, hardware=hardware(args.device))
        root, bake = prior_inputs(args.schema, report)
        prepare(folder, report)
        capture(folder, report, root, bake)
        report["result"] = "pass"
    except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        report["error"] = str(error)
        print(error, file=sys.stderr)
    finally:
        save(folder / "light-units.json", report)
    print(report["result"], folder / "light-units.json")
    return int(report["result"] != "pass")


if __name__ == "__main__":
    sys.exit(main())
