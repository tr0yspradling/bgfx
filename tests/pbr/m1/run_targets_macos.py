"""M1-T05. Probe single-sample HDR targets on the T04 Metal device."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import zipfile

from build_macos import command
from check_macos import link_args
from package_id import UPSTREAM
from renderer_macos import CASES, FIXTURE, hardware, launch, package_inputs, require, validate
from run import BGFX, metadata, sha256
from targets_macos import validate_targets


def selection(archive, digest):
    """Use the accepted archive, independent of mutable T04 working files."""
    require(sha256(archive) == digest, "T04 ZIP digest mismatch")
    with zipfile.ZipFile(archive) as z:
        prior = json.loads(z.read("evidence/M1/renderer.json"))
        require(prior["task"] == "M1-T04" and prior["test"] == "FRAME-01"
                and prior["target"] == "macos-arm64" and prior["result"] == "pass",
                "expected passing T04 selection evidence")
        cases = {mode: (prior["observed"][mode], prior["logs"][mode]["exit_code"],
                        z.read(f"evidence/M1/{mode}.stderr").decode(errors="replace"))
                 for mode in CASES}
    validate(cases, prior["expected"]["package"], prior["expected"]["adapter"])
    return prior


def compile_probe(evidence, include, libs, hashes):
    for name in ("renderer_macos.mm", "renderer_macos.py", "target_sample.inl", "targets_macos.inl",
                 "targets_macos.py", "test_targets_macos.py", "run_targets_macos.py",
                 "build_macos.py", "check_macos.py", "package_id.py"):
        path = FIXTURE.parent / name
        hashes[str(path)] = sha256(path)
    for stage in ("vs", "fs"):
        path = f"src/{stage}_debugfont.bin.h"
        original = subprocess.check_output(["git", "--no-optional-locks", "show", f"{UPSTREAM}:{path}"])
        hashes[path] = sha256(path)
        require(hashes[path] == hashlib.sha256(original).hexdigest(), f"modified inherited input: {path}")
    obj = evidence / "targets.o"
    command(BGFX, evidence / "compile.log", "xcrun", "clang++", "-arch", "arm64", "-std=c++20",
            "-fobjc-arc", "-Wall", "-Wextra", "-Werror", "-fno-exceptions", "-fno-rtti",
            "-O2", "-DNDEBUG", "-DM1_TARGET_PROBES=1", "-I", include, "-MMD", "-c", FIXTURE, "-o", obj)
    command(BGFX, evidence / "link.log", *link_args(obj, libs, evidence))
    return evidence / "probe"


def check_strict(row, code, reference):
    require(code == 0, f"target probe exited {code}")
    require(type(row["pid"]) is int and row["pid"] > 0 and type(row["frames"]) is int
            and row["frames"] > reference["frames"], "missing target frames")
    # Preserve all T04 checks, including both renderer queries, the queue, layer,
    # clear and lifecycle. Historical process IDs need not be unique across runs.
    for key, expected in reference.items():
        if key not in ("pid", "frames"):
            require(json.dumps(row[key], sort_keys=True) == json.dumps(expected, sort_keys=True),
                    f"strict Metal observation differs from T04: {key}")
    validate_targets(row)


def run(args, evidence, report):
    report.update(metadata(), t04_zip=str(args.t04), t04_sha256=args.sha256)
    prior = selection(args.t04, args.sha256)
    include, libs, build = package_inputs(args.t03, prior["t03_sha256"], report)
    require(build == prior["expected"]["package"] and report["package"] == prior["package"]
            and report["inputs_sha256"] == prior["inputs_sha256"], "T03 package differs from T04")
    device = prior["expected"]["adapter"]
    report["hardware"] = hardware(device["name"])
    probe = compile_probe(evidence, include, libs, report["source_sha256"])
    report["probe_sha256"] = sha256(probe)
    logs = report["logs"] = {}
    inventory, code, _ = launch(evidence, probe, "inventory", [], logs)
    report["inventory"] = inventory
    require(code == 0 and inventory["display_online"] is True
            and inventory["devices"] == [device] and inventory["default"] == device,
            "expected online display and the physical T04 adapter")
    plan = report["expected"] = dict(
        adapter=device, package=build, requested="Metal", fallback=False, init_fallback=False,
        color="RGBA16F", depth="D24S8", samples=1, extents=[[2560, 1440], [3440, 1440]],
        clear_red=[1, 4, 2], sampled_gray_bytes=[32, 128, 64],
        rollback="retain the first pair through the failed second allocation")
    (evidence / "request.json").write_text(json.dumps(plan, indent=2) + "\n")
    report["result"] = "fail"
    arguments = [build["build_id"], build["commit"], device["name"], str(device["registry_id"])]
    row, code, _ = launch(evidence, probe, "strict", arguments, logs)
    report["observed"] = row
    check_strict(row, code, prior["observed"]["strict"])
    report["result"] = "pass"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--t03", type=Path, required=True, help="accepted T03 ZIP in its build directory")
    parser.add_argument("--t04", type=Path, required=True, help="accepted T04 ZIP")
    parser.add_argument("--sha256", required=True, help="expected T04 ZIP digest")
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
    report = dict(run_id=args.run_id, utc=datetime.now(timezone.utc).isoformat(), task="M1-T05",
                  test="FRAME-03", command=sys.orig_argv, result="blocked", target="macos-arm64",
                  evidence_level="E3 partial, target creation, sampling and rollback only",
                  release="unqualified", shader_pack=None, seed=None, uncertainty="exact comparisons")
    try:
        run(args, evidence, report)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
            RuntimeError, zipfile.BadZipFile) as exc:
        report["error"] = str(exc)
        print(exc, file=sys.stderr)
    target = evidence / "target-probes.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(report["result"], target)
    return int(report["result"] != "pass")


if __name__ == "__main__":
    sys.exit(main())
