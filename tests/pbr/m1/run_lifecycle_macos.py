"""Build and replay the integrated M1 sample, or launch a verified existing run."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from build_macos import ENV
from frame_cases import sample_mixed
from lifecycle_cases import PHASES, save_cycles, validate_cycles
from orientation_cases import measure, save_png
from renderer_macos import hardware, require
from run import BGFX, metadata, sha256
from shader_pack import compile_pack

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
from dev_macos import native, shaderc
from input_archive import freeze, verify
from sample_macos import build_sample, validate_host


SOURCE = BGFX / "examples/57-pbr-frame/frame_macos.mm"


def archive_inputs(dest):
    names = ("build_macos.py check_macos.py frame_cases.py hdr_cases.py lifecycle_cases.py lifecycle_macos.inl "
             "link_map.py orientation_cases.py orientation_macos.inl package_id.py renderer_macos.py "
             "replay_cases.py replay_macos.inl run.py run_lifecycle_macos.py run_replay_macos.py shader_cases.py "
             "shader_load.inl shader_pack.py shaders stock_macos.py targets_macos.py").split()
    return freeze(BGFX, dest/"sources.zip", [
        "include/bgfx/pbr.h", "src/pbr.cpp", "src/pbr", "src/bgfx.cpp", "src/amalgamated.cpp",
        "scripts/bgfx.lua", "scripts/genie.lua", "examples/57-pbr-frame", "examples/pbr-common",
        "tests/pbr/common", *("tests/pbr/m1/"+name for name in names)])


def stage(evidence, folder, report):
    require(set(report["shader_pack"]["entries"]) == {"vertex", "textured", "present"},
            "unexpected shader pack layout")
    files = {f"{k}.bin": v["sha256"] for k, v in report["shader_pack"]["entries"].items()}
    files["manifest.json"] = report["manifest_sha256"]
    files["probe"] = report["probe_sha256"]
    require(not folder.is_relative_to(BGFX.parent), "use an external runtime directory")
    for name, digest in files.items():
        path = evidence / ("." if name == "probe" else "metal") / name
        shutil.copy2(path, folder)
        require(sha256(folder / name) == digest, f"stale {name}")
    return dict(ENV, M1_MANIFEST_SHA256=files["manifest.json"])


def images(cwd, evidence, report, count):
    captures = report["captures"] = {}
    for width, name in [(2560, "crossing-scene-first"), (3440, "behind-host-first")]:
        first = None
        for i in sorted({0, count-1}):
            path = cwd / f"cycle-{i}-{width}.bgra"
            data = path.read_bytes()
            require(len(data) == width*1440*4, "unexpected display byte count")
            digest = sha256(path)
            require(not first or first == digest, "different pixels after repeating resize")
            first = digest
            png = evidence / (path.stem+".png")
            save_png(png, data, width)
            captures[png.name] = dict(sha256=sha256(png), bgra_sha256=digest,
                scene=measure(data, width, False), host=sample_mixed(data, width, name))


def run(evidence, package, count, report):
    report.update(metadata())
    report["source_archive"] = archive_inputs(evidence)
    probe = build_sample(evidence, package, SOURCE, report)
    tool = shaderc()
    report["shaderc"] = dict(sha256=sha256(tool), version=subprocess.check_output(
        [tool, "--version"], text=True).strip(), linked=subprocess.check_output(
            ["otool", "-L", tool], text=True).splitlines()[1:])
    compile_pack(tool, evidence, report["package"], report)
    report["hardware"] = hardware(report["expected_device"])
    (evidence/"request.json").write_text(json.dumps(dict(phases=PHASES, cycles=count,
        fallback=False, renderer="Metal", model=report["expected_device"], package=report["package"],
        hdr=[0.18,1,4], display=[109,188,231], seed=None, exposure=1, jitter=False,
        source_archive=report["source_archive"]), indent=2)+"\n")
    report["result"] = "fail"
    with tempfile.TemporaryDirectory(prefix="pbr-frame-") as temp:
        cwd = Path(temp).resolve()
        env = stage(evidence, cwd, report)
        argv = ["./"+probe.name, "--cycles", str(count)]
        report.update(argv=argv, cwd=str(cwd), files=sorted(p.name for p in cwd.iterdir()))
        with (evidence/"native.json").open("xb") as out, (evidence/"native.stderr").open("xb") as err:
            proc = subprocess.run(argv, cwd=cwd, env=env, stdout=out, stderr=err, timeout=120+8*count)
        report["exit"] = proc.returncode
        doc = json.loads((evidence/"native.json").read_bytes())
        require(proc.returncode == 0, "sample failed, inspect native.stderr and native.json")
        validate_host(doc, report)
        require(doc["manifest_sha256"] == report["manifest_sha256"] and doc["loaded"] ==
                {k: v["sha256"] for k, v in report["shader_pack"]["entries"].items()}, "loaded shader mismatch")
        validate_cycles(doc, count)
        images(cwd, evidence, report, count)
        verify(BGFX, evidence/"sources.zip", report["source_archive"])
        report.update(frames=len(doc["frame_ids"]), cycles=count, device_id=doc["registry"],
                      baseline=doc["baseline"], settled=doc["settled"])
        if count >= 100:
            save_cycles(doc, count, evidence/"lifecycle.csv")
            report["result"] = "pass"
        else:
            report["result"] = "diagnostic"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--package", help="ordinary development package ID")
    parser.add_argument("--cycles", type=int, default=100, help="less than 100 is diagnostic only")
    parser.add_argument("--device", default="Apple M3 Max", help="required physical adapter")
    parser.add_argument("--demo", action="store_true", help="launch an existing verified run interactively")
    args = parser.parse_args()
    native()
    os.chdir(BGFX)
    os.umask(0o077)
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", args.run_id):
        parser.error("invalid run ID")
    evidence = BGFX / ".build/m1" / args.run_id / "evidence/M1"
    if evidence.resolve() != evidence:
        parser.error("unexpected output path")
    summary = evidence/"lifecycle.json"
    if args.demo:
        doc = json.loads(summary.read_bytes())
        require(doc["result"] == "pass", "select a verified lifecycle run")
        with tempfile.TemporaryDirectory(prefix="pbr-frame-") as temp:
            cwd = Path(temp).resolve()
            return subprocess.call(["./probe", "--demo"], cwd=cwd, env=stage(evidence, cwd, doc))
    if not args.package or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", args.package):
        parser.error("select an existing development package with --package")
    if (evidence.parents[1]).exists() or not 1 <= args.cycles <= 10000:
        parser.error("choose an unused run ID and a positive cycle count through 10000")
    evidence.mkdir(parents=True)
    report = dict(run_id=args.run_id, task="M1-T10", test="FRAME-04", utc=datetime.now(timezone.utc).isoformat(),
                  command=sys.orig_argv, result="blocked", evidence_level="E3 native lifecycle",
                  expected_device=args.device, release="unqualified")
    try:
        run(evidence, BGFX/".build/pbr"/args.package, args.cycles, report)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        report["error"] = str(exc)
        print(exc, file=sys.stderr)
    summary.write_text(json.dumps(report, indent=2)+"\n")
    print(report["result"], summary)
    return int(report["result"] not in ("pass","diagnostic"))


if __name__ == "__main__":
    sys.exit(main())
