"""M1-T07/T08/T09. Replay the accepted Metal pack at both FRAME-02 drawable sizes."""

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
from orientation_cases import expected, measure, save_png
from renderer_macos import FIXTURE, launch, require
from run import BGFX, sha256
from run_shaders_macos import prerequisites
from targets_macos import integers


WIDTHS = (2560, 3440)
VIEWS = {"normal": False, "reflected": True}
T06_SHA256 = "c1e2fcef18f207cdeb181a0cc70f1565525615f462cefe4cf6cdcd9b77b2f156"


def check_host(row, code, reference, width, cwd, report, frames):
    require(code == 0 and type(row["pid"]) is int and row["pid"] > 0,
            f"orientation process failed (exit {code})")
    surface = dict(reference["surface"], width=width, actual_width=width,
                   height=1440, actual_height=1440)
    strict = dict(reference, surface=surface, frames=frames, target=[width, 1440, 1],
                  cwd=str(cwd), manifest_sha256=report["manifest_sha256"],
                  loaded=report["payloads"])
    for key, value in strict.items():
        if key != "pid":
            require(json.dumps(row[key], sort_keys=True) == json.dumps(value, sort_keys=True),
                    f"unexpected Metal observation: {key}")
    require(integers(row["baseline"], 5) and integers(row["settled"], 5)
            and row["baseline"] == row["settled"], "resource counts did not settle")
    # Distances 1, 2, 10 followed by the four mesh markers at 0.9, 1.1, 9, 11.
    # The last three values are the presentation triangle's V coordinates.
    z = [0, 5/9, 1, -10/81, 10/99, 80/81, 100/99]
    for key in ("00", "01", "10", "11"):
        actual = row.get("conventions", {}).get(key, [])
        depths = z if key[0] == "0" else [2*d - 1 for d in z]
        want = depths + ([0, 0, 2] if key[1] == "0" else [1, 1, -1])
        require(isinstance(actual, list) and len(actual) == len(want)
                and all(type(x) in (int, float) and abs(x-y) < 1e-6 for x, y in zip(actual, want)),
                f"clip depth and target origin mismatch: {key}")


def check_run(row, code, reference, width, cwd, report):
    check_host(row, code, reference, width, cwd, report, 10)
    require(len(row["draws"]) == 2, "expected two frames")
    for draw, reflected in zip(row["draws"], VIEWS.values()):
        require(draw["reflected"] is reflected and type(draw["submissions"]) is int
                and draw["submissions"] == 2, "expected object and presentation passes")
        # Pinned defines.h: depth write, LEQUAL, then cull CCW or CW after reflection.
        state = 0x4000000000 | 0x20 | (0x1000000000 if reflected else 0x2000000000)
        require(type(draw.get("depth_state")) is int and draw["depth_state"] == state
                and type(draw.get("object_triangles")) is int and draw["object_triangles"] == 139,
                "unexpected depth, winding or object triangle count")


def captures(evidence, cwd, width, report):
    images = report["captures"][str(width)] = {}
    failures = []
    for name, reflected in VIEWS.items():
        image = images[name] = {}
        try:
            data = (cwd / f"{name}.bgra").read_bytes()
            require(len(data) == width * 1440 * 4, "expected packed BGRA8")
            stem = "orientation" if width == 2560 and not reflected else f"orientation-{width}-{name}"
            png = evidence / f"{stem}.png"
            save_png(png, data, width)
            image.update(file=png.name, sha256=sha256(png))
            image["measurements"] = measure(data, width, reflected)
        except (OSError, ValueError) as exc:
            image["error"] = str(exc)
            failures.append(f"{name}: {exc}")
    require(not failures, "\n".join(failures))


def prepare(args, evidence, report):
    report.update(t06_zip=str(args.t06), t06_sha256=args.t06_sha256)
    require(sha256(args.t06) == args.t06_sha256, "T06 ZIP digest mismatch")
    folder = evidence / "metal"
    folder.mkdir()
    with zipfile.ZipFile(args.t06) as archive:
        prior = json.loads(archive.read("evidence/M1/shader-manifest.json"))
        require(prior["task"] == "M1-T06" and prior["test"] == "FRAME-01"
                and prior["target"] == "macos-arm64" and prior["result"] == "pass",
                "expected passing Metal shader evidence")
        for name in ("manifest.json", "vertex.bin", "textured.bin", "present.bin"):
            (folder / name).write_bytes(archive.read("evidence/M1/metal/" + name))

    args.t05_sha256 = prior["t05_sha256"]
    include, libs, reference = prerequisites(args, report)
    for key in ("package", "inputs_sha256", "expected"):
        require(report[key] == prior[key], f"T06 prerequisite mismatch: {key}")
    manifest = folder / "manifest.json"
    pack = json.loads(manifest.read_bytes())
    require(sha256(manifest) == prior["manifest_sha256"] and pack == prior["shader_pack"]
            and pack["build_id"] == prior["expected"]["package"]["build_id"],
            "T06 manifest mismatch")
    payloads = {role: entry["sha256"] for role, entry in pack["entries"].items()}
    require(payloads == prior["observed"]["loaded"] and set(payloads) == {"vertex", "textured", "present"},
            "unexpected T06 payloads")
    report.update(payloads=payloads, manifest_sha256=prior["manifest_sha256"])
    plan = report["expected"]
    for key in ("size", "controls", "display_gray", "tolerance"):
        del plan[key]
    if args.mixed:
        from frame_cases import mixed_cases
        plan["cases"] = {str(w): mixed_cases(w) for w in WIDTHS}
    else:
        plan["cases"] = {str(w): {name: expected(w, flip) for name, flip in VIEWS.items()} for w in WIDTHS}
    if args.hdr:
        from hdr_cases import patches
        plan["linear"] = {str(w): {str(d): patches(w, d) for d in (3, 9)} for w in WIDTHS}
        plan["readback"] = dict(view=25, format="RGBA16F", display_gray=[109, 188, 231],
                                display_tolerance=1, absolute_floor=0.001, relative=0.002)
    (evidence / "request.json").write_text(json.dumps(plan, indent=2) + "\n")
    return include, libs, reference


def compile_probe(evidence, include, libs, report):
    for path in FIXTURE.parent.iterdir():
        if path.suffix in (".mm", ".inl", ".py"):
            report["source_sha256"][str(path)] = sha256(path)
    mixed = report["task"] in ("M1-T08", "M1-T09")
    obj = evidence / ("mixed.o" if mixed else "orientation.o")
    flags = ["-DM1_MIXED=1"] if mixed else []
    if report["task"] == "M1-T09":
        flags.append("-DM1_HDR=1")
        helper = FIXTURE.parent.parent / "common/readback.h"
        report["source_sha256"][str(helper)] = sha256(helper)
    command(BGFX, evidence / "compile.log", "xcrun", "clang++", "-arch", "arm64", "-std=c++20",
            "-fobjc-arc", "-Wall", "-Wextra", "-Werror", "-fno-exceptions", "-fno-rtti",
            "-O2", "-DNDEBUG", "-DM1_SHADER_PROBES=1", "-DM1_ORIENTATION=1",
            *flags, "-I", include, "-MMD", "-c", FIXTURE, "-o", obj)
    command(BGFX, evidence / "link.log", *link_args(obj, libs, evidence))
    return evidence / "probe"


def exercise(evidence, probe, reference, report):
    plan = report["expected"]
    device, build = plan["adapter"], plan["package"]
    logs = report["logs"] = {}
    inventory, code, _ = launch(evidence, probe, "inventory", [], logs)
    report.update(inventory=inventory, probe_sha256=sha256(probe), observed={}, captures={})
    require(code == 0 and inventory["display_online"] is True and inventory["devices"] == [device]
            and inventory["default"] == device, "expected online display and the physical T04 adapter")
    argv = ["./probe", "strict", build["build_id"], build["commit"],
            device["name"], str(device["registry_id"])]
    files = {f"{role}.bin": digest for role, digest in report["payloads"].items()}
    files["manifest.json"] = report["manifest_sha256"]
    failures = []
    for width in WIDTHS:
        case = str(width)
        with tempfile.TemporaryDirectory(prefix="m1-orientation-") as temp:
            cwd = Path(temp).resolve()
            require(not cwd.is_relative_to(BGFX.parent), "stage must be outside the workspace")
            for name, digest in dict(files, probe=report["probe_sha256"]).items():
                shutil.copy2(probe if name == "probe" else evidence / "metal" / name, cwd)
                require(sha256(cwd / name) == digest, f"staged {name} differs")
            env = dict(M1_WIDTH=case, M1_MANIFEST_SHA256=report["manifest_sha256"])
            log = logs[case] = dict(cwd=str(cwd), argv=argv, env=env)
            out, err = evidence / f"{case}.json", evidence / f"{case}.stderr"
            with out.open("xb") as stdout, err.open("xb") as stderr:
                proc = subprocess.run(argv, cwd=cwd, env=dict(ENV, **env),
                                      stdout=stdout, stderr=stderr, timeout=45)
            log.update(exit_code=proc.returncode, stdout_sha256=sha256(out), stderr_sha256=sha256(err))
            try:
                row = report["observed"][case] = json.loads(out.read_bytes())
                if report["task"] in ("M1-T08", "M1-T09"):
                    from frame_cases import check_trace, mixed_captures
                    mixed_captures(evidence, cwd, width, report)
                    if report["task"] == "M1-T09":
                        from hdr_cases import readbacks
                        readbacks(evidence, cwd, width, row, report)
                        check_host(row, proc.returncode, reference, width, cwd, report, 14)
                    else:
                        check_host(row, proc.returncode, reference, width, cwd, report, 12)
                        check_trace(row)
                else:
                    check_run(row, proc.returncode, reference, width, cwd, report)
                    captures(evidence, cwd, width, report)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                failures.append(f"{case}: {exc}")
    require(not failures, "\n".join(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--mixed", action="store_true", help="run M1-T08 mixed frames")
    parser.add_argument("--hdr", action="store_true", help="run M1-T09 mixed frames with readback")
    for task in ("t03", "t04", "t05", "t06"):
        run = "mac02" if task == "t03" else "mac01"
        archive = Path(".build/m1") / f"{task}-{run}" / f"M1-{task.upper()}-{run}.zip"
        parser.add_argument("--" + task, type=Path, default=archive, help="accepted evidence ZIP")
    parser.add_argument("--t06-sha256", default=T06_SHA256)
    args = parser.parse_args()
    args.mixed |= args.hdr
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
    report = dict(run_id=args.run_id, utc=datetime.now(timezone.utc).isoformat(),
                  task="M1-T08" if args.mixed else "M1-T07",
                  test="FRAME-02", command=sys.orig_argv, result="blocked", target="macos-arm64",
                  evidence_level="E3 display captures", release="unqualified", seed=None)
    if args.hdr:
        report.update(task="M1-T09", test="FRAME-03", evidence_level="E3 linear and display captures")
    try:
        include, libs, reference = prepare(args, evidence, report)
        report["result"] = "fail"
        probe = compile_probe(evidence, include, libs, report)
        exercise(evidence, probe, reference, report)
        report["result"] = "pass"
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
            RuntimeError, zipfile.BadZipFile) as exc:
        report["error"] = str(exc)
        print(exc, file=sys.stderr)
    target = evidence / ("frame-trace.json" if args.mixed else "orientation.json")
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(report["result"], target)
    return int(report["result"] != "pass")


if __name__ == "__main__":
    sys.exit(main())
