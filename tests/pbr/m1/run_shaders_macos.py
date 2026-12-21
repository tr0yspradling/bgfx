"""M1-T06. Compile and exercise an isolated Metal shader pack on Apple Silicon."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

from build_macos import ENV, command
from check_macos import link_args
from renderer_macos import FIXTURE, hardware, launch, package_inputs, require
from run import BGFX, metadata, sha256
from run_targets_macos import check_strict, selection
from shader_cases import RAMP, check_draw, check_rejection, corrupt, corruptions
from shader_pack import compile_pack, compiler


def prerequisites(args, report):
    report.update(metadata(), t05_zip=str(args.t05), t05_sha256=args.t05_sha256)
    require(sha256(args.t05) == args.t05_sha256, "T05 ZIP digest mismatch")
    with zipfile.ZipFile(args.t05) as z:
        targets = json.loads(z.read("evidence/M1/target-probes.json"))
    require(targets["task"] == "M1-T05" and targets["test"] == "FRAME-03"
            and targets["target"] == "macos-arm64" and targets["result"] == "pass",
            "expected passing Metal target probes")
    report.update(t04_zip=str(args.t04), t04_sha256=targets["t04_sha256"])
    prior = selection(args.t04, targets["t04_sha256"])
    reference = prior["observed"]["strict"]
    check_strict(targets["observed"], targets["logs"]["strict"]["exit_code"], reference)
    include, libs, build = package_inputs(args.t03, prior["t03_sha256"], report)
    for source in (prior, targets):
        require(build == source["expected"]["package"] and report["package"] == source["package"]
                and report["inputs_sha256"] == source["inputs_sha256"], "T03 package mismatch")
    device = prior["expected"]["adapter"]
    report["hardware"] = hardware(device["name"])
    report["expected"] = dict(adapter=device, package=build, requested="Metal", fallback=False,
                              target="RGBA16F + D24S8", samples=1, size=[2560, 1440],
                              surface="BGRA8Unorm", display_gray=[RAMP, RAMP[::-1]], tolerance=1,
                              controls=corruptions())
    return include, libs, reference


def compile_probe(evidence, include, libs, report):
    for name in ("renderer_macos.mm", "targets_macos.inl", "shader_load.inl", "shader_draw.inl",
                 "shader_pack.py", "shader_cases.py", "test_shaders_macos.py", "run_shaders_macos.py",
                 "renderer_macos.py", "run_targets_macos.py", "targets_macos.py",
                 "build_macos.py", "check_macos.py", "package_id.py"):
        path = FIXTURE.parent / name
        report["source_sha256"][str(path)] = sha256(path)
    obj = evidence / "shaders.o"
    command(BGFX, evidence / "compile.log", "xcrun", "clang++", "-arch", "arm64", "-std=c++20",
            "-fobjc-arc", "-Wall", "-Wextra", "-Werror", "-fno-exceptions", "-fno-rtti",
            "-O2", "-DNDEBUG", "-DM1_SHADER_PROBES=1", "-I", include, "-MMD", "-c", FIXTURE, "-o", obj)
    command(BGFX, evidence / "link.log", *link_args(obj, libs, evidence))
    return evidence / "probe"


def exercise(evidence, probe, folder, reference, report):
    plan = report["expected"]
    device, build = plan["adapter"], plan["package"]
    logs = report["logs"] = {}
    inventory, code, _ = launch(evidence, probe, "inventory", [], logs)
    report.update(inventory=inventory, probe_sha256=sha256(probe))
    require(code == 0 and inventory["display_online"] is True
            and inventory["devices"] == [device] and inventory["default"] == device,
            "expected online display and the physical T04 adapter")
    (evidence / "request.json").write_text(json.dumps(plan, indent=2) + "\n")
    argv = ["./probe", "strict", build["build_id"], build["commit"],
            device["name"], str(device["registry_id"])]
    lock = report["manifest_sha256"]
    failures = []
    report["result"] = "fail"
    for case, reason in [*plan["controls"].items(), ("draw", None)]:
        with tempfile.TemporaryDirectory(prefix="m1-shader-") as temp:
            cwd = Path(temp).resolve()
            require(not cwd.is_relative_to(BGFX.parent), "stage must be outside the workspace")
            for path in (*folder.iterdir(), probe):
                shutil.copy2(path, cwd)
            require(sha256(cwd / "probe") == report["probe_sha256"]
                    and sha256(cwd / "manifest.json") == lock, "staged probe or manifest differs")
            if reason:
                corrupt(cwd, case)
            log = logs[case] = dict(cwd=str(cwd), argv=argv, files={p.name: sha256(p) for p in cwd.iterdir()})
            out, err = evidence / (case + ".json"), evidence / (case + ".stderr")
            with out.open("xb") as stdout, err.open("xb") as stderr:
                proc = subprocess.run(argv, cwd=cwd, env=dict(ENV, M1_MANIFEST_SHA256=lock),
                                      stdout=stdout, stderr=stderr, timeout=45)
            log.update(exit_code=proc.returncode, stdout_sha256=sha256(out), stderr_sha256=sha256(err))
            row = json.loads(out.read_bytes())
            log.update(diagnostic=row["diagnostic"], init_count=row["init_count"], frames=row["frames"],
                       shutdown_count=row["shutdown_count"])
            try:
                if reason:
                    check_rejection(row, proc.returncode, err.read_text(errors="replace"), reason)
                else:
                    report["observed"] = row
                    check_draw(row, proc.returncode, reference, report["shader_pack"], lock, cwd)
            except ValueError as exc:
                failures.append(f"{case}: {exc}")
    require(not failures, "\n".join(failures))
    report["result"] = "pass"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    for name in ("m0", "t03", "t04", "t05"):
        parser.add_argument("--" + name, type=Path, required=True, help="accepted evidence ZIP")
    parser.add_argument("--m0-sha256", required=True)
    parser.add_argument("--t05-sha256", required=True)
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("native macOS arm64 required")
    os.chdir(BGFX)
    os.umask(0o077)
    dest = Path(".build/m1") / args.run_id
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,23}", args.run_id) or dest.resolve() != BGFX / dest:
        parser.error("invalid run ID")
    try:
        dest.mkdir(parents=True)
    except FileExistsError:
        parser.error("choose an unused run ID")
    evidence = dest / "evidence/M1"
    evidence.mkdir(parents=True)
    report = dict(run_id=args.run_id, utc=datetime.now(timezone.utc).isoformat(), task="M1-T06",
                  test="FRAME-01", command=sys.orig_argv, result="blocked", target="macos-arm64",
                  evidence_level="E3 partial, shader packaging and first use", release="unqualified",
                  seed=None, uncertainty="BGRA8 ramp ±1 byte, timings diagnostic only")
    try:
        include, libs, reference = prerequisites(args, report)
        tool = compiler(args.m0, args.m0_sha256, report)
        report["result"] = "fail"
        folder = compile_pack(tool, evidence, report["expected"]["package"], report)
        probe = compile_probe(evidence, include, libs, report)
        exercise(evidence, probe, folder, reference, report)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
            RuntimeError, zipfile.BadZipFile) as exc:
        report["error"] = str(exc)
        print(exc, file=sys.stderr)
    target = evidence / "shader-manifest.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(report["result"], target)
    return int(report["result"] != "pass")


if __name__ == "__main__":
    sys.exit(main())
