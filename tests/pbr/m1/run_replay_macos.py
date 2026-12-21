"""Stage Example 57 from a lifetime run and reproduce the fixed FRAME-02 sequence."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile
import zlib

from frame_cases import CASES, mixed_cases
from hdr_cases import patches
from lifecycle_cases import validate_cycles
from orientation_cases import expected, save_png
from renderer_macos import require
from replay_cases import check_sequence, expected_sequence, verify_capture
from run import BGFX, sha256
from run_lifecycle_macos import archive_inputs, native, stage, validate_host, verify
from shader_cases import corrupt, corruptions


def path(run):
    result = BGFX / ".build/m1" / run / "evidence/M1"
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,48}", run) and result.resolve() == result, "invalid path")
    return result


def verify_inputs(folder, report):
    summary = folder/"lifecycle.json"
    life = json.loads(summary.read_bytes())
    require(life["result"] == "pass" and life["cycles"] >= 100, "select a complete lifecycle run")
    evidence = json.loads((folder/"native.json").read_bytes())
    validate_host(evidence, life)
    validate_cycles(evidence, life["cycles"])
    verify(BGFX, folder/"sources.zip", life["source_archive"])
    require(life["source_archive"] == report["source_archive"], "different sample or reader source")
    report.update(lifecycle_sha256=sha256(summary), native_lifecycle_sha256=sha256(folder/"native.json"),
                  package=life["package"], executable=life["probe_sha256"], shaders=life["manifest_sha256"],
                  hardware=life["hardware"], shaderc=life["shaderc"], cycles=life["cycles"],
                  sample_sources=life["source_sha256"])
    return life


def expectations():
    frames = {}
    for pose in expected_sequence():
        w = pose["width"]
        world = (21,20) if pose["host_first"] else (20,21)
        frames[f"{w}-{pose['name']}"] = dict(
            execution=[[v, 0 if v == 25 else 2, 1] for v in (*world, 23, 25, 30, 40, 50)],
            hdr=patches(w, pose["distance"]), cross=[w//2 + (-572 if pose["reflected"] else 572), 772])
    return dict(mixed={w: mixed_cases(w) for w in (2560,3440)},
                reflected={w: expected(w, True) for w in (2560,3440)},
                rotations=dict(degrees=[90,-90], factor=0.625, anchor=[0,720], disk=[-360,0],
                               arrow=[890,0], labels="all unreflected A-D samples"),
                poses=frames, linear_abs=0.001, linear_relative=0.002, bound="max(abs, relative*reference)",
                gray_display=[109,188,231], display_byte_tolerance=1, corruptions=corruptions())


def controls(folder, life):
    errors = {}
    for case, reason in corruptions().items():
        with tempfile.TemporaryDirectory(prefix="m1-bad-") as temp:
            cwd = Path(temp).resolve()
            env = stage(folder, cwd, life)
            corrupt(cwd, case)
            proc = subprocess.run(["./probe", "--replay"], cwd=cwd, env=env, capture_output=True,
                                  timeout=15, text=True)
            require(proc.returncode == 21 and f"ShaderLoadError: {reason}" in proc.stderr.splitlines()
                    and not proc.stdout and not list(cwd.glob("*.bgra")), f"pack control {case} failed")
            errors[case] = proc.stderr.strip()
    return errors


def replay(folder, life, dest, report, prior):
    report["controls"] = controls(folder, life)
    with tempfile.TemporaryDirectory(prefix="m1-replay-") as temp:
        cwd = Path(temp).resolve()
        require(not any(cwd.iterdir()), "expected empty working directory")
        env = stage(folder, cwd, life)
        names = sorted(p.name for p in cwd.iterdir())
        require(names == ["manifest.json", "present.bin", "probe", "textured.bin", "vertex.bin"],
                "unexpected staged file")
        report.update(cwd=str(cwd), runtime_inputs={name: sha256(cwd/name) for name in names})
        argv = ["./probe", "--replay"]
        with (dest/"native.json").open("xb") as out, (dest/"native.stderr").open("xb") as err:
            run = subprocess.run(argv, cwd=cwd, env=env, stdout=out, stderr=err, timeout=100)
        require(run.returncode == 0, f"sample exited {run.returncode}")
        doc = json.loads((dest/"native.json").read_bytes())
        validate_host(doc, life)
        require(doc["registry"] == life["device_id"] and Path(doc["cwd"]).resolve() == cwd
                and doc["manifest_sha256"] == life["manifest_sha256"]
                and doc["loaded"] == {k: v["sha256"] for k,v in life["shader_pack"]["entries"].items()},
                "device, runtime path or shader mismatch")
        require(doc["baseline"] == doc["settled"] == life["baseline"], "resource drift")
        check_sequence(doc["poses"], doc["frame_ids"])
        report.update(launch=argv, frames=len(doc["frame_ids"]), profile_hash=sha256(dest/"native.json"),
                      device_id=doc["registry"], captures={})
        for row in doc["poses"]:
            w, name = row["width"], row["name"]
            stem = f"{w}-{name}"
            display = (cwd/(stem+".bgra")).read_bytes()
            linear = (cwd/(stem+".rgba16f")).read_bytes()
            png, raw = dest/(stem+".png"), dest/(stem+".rgba16f.z")
            save_png(png, display, w)
            raw.write_bytes(zlib.compress(linear, 2))
            result = dict(png=sha256(png), linear_z=sha256(raw),
                          observations=verify_capture(row, display, linear))
            report["captures"][stem] = result
            if name in CASES:
                if prior:
                    old = prior["captures"][str(w)][name]
                    require(result["png"] == old["sha256"] and result["linear_z"] == old["linear_sha256"],
                            f"integrated and T09 pixels differ at {stem}")
                if row["host_first"]:
                    other = report["captures"][stem.replace("host-first", "scene-first")]
                    require(result == other, "reversed order changed pixels")
    verify(BGFX, dest/"sources.zip", report["source_archive"])
    report["result"] = "pass"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--lifecycle", required=True, help="verified 100-cycle run ID")
    parser.add_argument("--t09", type=Path, help="supplementary comparison with archived E3 images")
    parser.add_argument("--t09-sha256")
    args = parser.parse_args()
    native()
    os.chdir(BGFX)
    os.umask(0o077)
    source, dest = path(args.lifecycle), path(args.run_id)
    require(not dest.parents[1].exists(), "use a fresh run ID")
    dest.mkdir(parents=True)
    report = dict(utc=datetime.now(timezone.utc).isoformat(), command=sys.orig_argv, result="fail",
                  task="M1-T12", test="FRAME-02", lifecycle=args.lifecycle, run=args.run_id,
                  native="macOS arm64 Metal", fallback=False, evidence_level="E3",
                  pending=["Windows x64 Direct3D 12", "Linux x86-64 hardware Vulkan", "Intel Mac Metal"],
                  release="unqualified", human_approval="pending", inputs=list(expected_sequence()),
                  jitter=False, exposure=1, seed=None, samples=1, linear_format="RGBA16F", depth="D24S8")
    try:
        report.update(source_archive=archive_inputs(dest), expected=expectations())
        life = verify_inputs(source, report)
        prior = None
        if args.t09:
            require(sha256(args.t09) == args.t09_sha256, "T09 archive digest mismatch")
            with zipfile.ZipFile(args.t09) as archive:
                prior = json.loads(archive.read("evidence/M1/frame-trace.json"))
            require(prior["result"] == "pass" and prior["task"] == "M1-T09", "invalid T09 result")
            report.update(reference_sha256=args.t09_sha256)
        (dest/"request.json").write_text(json.dumps(report, indent=2)+"\n")
        replay(source, life, dest, report, prior)
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError) as exc:
        report["error"] = str(exc)
        print(exc, file=sys.stderr)
    (dest/"replay.json").write_text(json.dumps(report, indent=2)+"\n")
    print(report["result"], dest/"replay.json")
    return int(report["result"] != "pass")


if __name__ == "__main__":
    sys.exit(main())
