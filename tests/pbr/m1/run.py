"""Run the M1-T01 CPU fixtures on Apple Silicon. Requires Python 3.10+."""

import argparse
from datetime import datetime, timezone
import getpass
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys


BGFX = Path(__file__).resolve().parents[3]
FIXTURE = "tests/pbr/m1/contract.cpp"
INPUTS = (FIXTURE, "tests/pbr/m1/run.py", "src/pbr/contract.inl",
          "include/bgfx/pbr.h", "include/bgfx/bgfx.h", "include/bgfx/defines.h")
FLAGS = ["-arch", "arm64", "-Iinclude", "-Isrc", "-std=c++20", "-Wall", "-Wextra",
         "-Werror", "-pedantic", "-fno-exceptions", "-fno-rtti"]
MODES = {"Debug": ["-O0", "-g"], "Release": ["-O2", "-DNDEBUG"]}

# Pin coverage independently of whichever cases the executable happens to emit.
EXPECTED = {
    0: {
        "disabled-create": "Disabled",
        "disabled-before-init": "Disabled",
        "disabled-frame": "Disabled",
    },
    1: {
        "first-create": "Ok",
        "same-context-twice": "DuplicateContext",
        "create-before-init": "DeviceNotInitialized",
        "create-noop": "UnsupportedRenderer",
        "prepare-before-init": "DeviceNotInitialized",
        "full-capacity-host-order": "Ok",
        "missing-layout": "InvalidViewCount",
        "empty-layout": "InvalidViewCount",
        "insufficient-capacity": "InvalidViewCount",
        "late-host-collision": "ViewCollision",
        "id-equals-limit": "ViewOutOfRange",
        "id-above-limit": "ViewOutOfRange",
        "zero-width": "Suspended",
        "zero-height": "Suspended",
        "depth-width-mismatch": "IncompatibleTarget",
        "depth-height-mismatch": "IncompatibleTarget",
        "texture-too-large": "IncompatibleTarget",
        "height-above-limit": "IncompatibleTarget",
        "wide-ids-at-limit": "Ok",
        "unresolved-renderer": "UnsupportedRenderer",
        "renderer-lost": "UnsupportedRenderer",
        "no-color-slot": "UnsupportedColor",
        "hdr-not-sampleable": "UnsupportedColor",
        "hdr-not-renderable": "UnsupportedColor",
        "depth-not-renderable": "UnsupportedDepth",
        "valid-after-rejections": "Ok",
    },
}


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def output(*args):
    return subprocess.check_output(args, encoding="utf-8").rstrip()


def metadata():
    git = {}
    for name in ("bgfx", "bx", "bimg"):
        cmd = ["git", "--no-optional-locks", "-C", BGFX.parent / name]
        git[name] = {"head": output(*cmd, "rev-parse", "HEAD"),
                     "status": output(*cmd, "status", "--porcelain", "-uall").splitlines()}
    compiler = output("xcrun", "--find", "clang++")
    return {
        "operator": getpass.getuser(), "macos": platform.mac_ver()[0], "arch": platform.machine(),
        "git": git, "source_sha256": {name: sha256(name) for name in INPUTS},
        "python": platform.python_version(), "sdk": output("xcrun", "--show-sdk-version"),
        "compiler": {"path": compiler, "sha256": sha256(compiler),
                     "version": output("xcrun", "clang++", "--version")},
    }


def invoke(run, label, argv):
    base = Path("evidence/M1/logs") / label
    stdout, stderr = str(base) + ".stdout", str(base) + ".stderr"
    with (run / stdout).open("xb") as out, (run / stderr).open("xb") as err:
        process = subprocess.run(argv, stdout=out, stderr=err)
    return {"argv": argv, "exit_code": process.returncode, "stdout": stdout, "stderr": stderr}


def read_cases(path, enabled):
    cases = []
    remaining = EXPECTED[enabled].copy()
    for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        case = json.loads(line)
        if not isinstance(case, dict) or any(type(case.get(key)) is not bool
                                             for key in ("pass", "state_valid")):
            raise ValueError(f"invalid case on line {index}")
        for key in ("case", "expected", "actual"):
            if not isinstance(case.get(key), str) or not case[key].strip():
                raise ValueError(f"invalid {key} on line {index}")
        name = case["case"]
        expected = remaining.pop(name, None)
        if expected is None:
            raise ValueError(f"unexpected or duplicate case {name} on line {index}")
        effects = [case.get(key) for key in ("draws", "allocations", "view_mutations")]
        if any(type(count) is not int or count < 0 for count in effects):
            raise ValueError(f"invalid counters on line {index}")
        allowed = [0, 0, 0]
        if expected == "Ok":
            allowed = [0, 1, 0] if name == "first-create" else [1, 1, 1]
        passed = (case["pass"] and case["state_valid"] and effects == allowed
                  and case["actual"] == case["expected"] == expected)
        case["result"] = "pass" if passed else "fail"
        cases.append(case)
    if remaining:
        raise ValueError(f"missing cases: {', '.join(remaining)}")
    return cases


def check(run, mode, enabled):
    name = f"{mode}-pbr{enabled}"
    binary = run / name
    row = {"mode": mode, "BGFX_CONFIG_PBR": enabled, "result": "fail"}
    argv = ["xcrun", "clang++", *FLAGS, *MODES[mode], f"-DBGFX_CONFIG_PBR={enabled}",
            FIXTURE, "-o", str(binary)]
    try:
        row["build"] = invoke(run, name + "-build", argv)
        if row["build"]["exit_code"] == 0:
            row["binary_sha256"] = sha256(binary)
            row["test"] = invoke(run, name + "-test", [str(binary)])
            cases = read_cases(run / row["test"]["stdout"], enabled)
            row["cases"] = cases
            if row["test"]["exit_code"] == 0 and all(c["result"] == "pass" for c in cases):
                row["result"] = "pass"
    except (OSError, ValueError) as exc:
        row["error"] = str(exc)
    print(name, row["result"], row.get("error", ""))
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    name = parser.parse_args().run_id
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,23}", name):
        parser.error("use a fresh run ID of 1–24 letters, digits, underscores or hyphens, starting with a letter or digit")
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("native macOS arm64 required")
    os.chdir(BGFX)
    run = Path(".build/m1") / name
    if run.resolve() != BGFX / run:
        parser.error("refusing redirected output directory")
    try:
        run.mkdir(parents=True)
    except FileExistsError:
        parser.error("run ID already exists, use a fresh ID")
    evidence = run / "evidence/M1"
    (evidence / "logs").mkdir(parents=True)
    report = {
        "run_id": name, "utc": datetime.now(timezone.utc).isoformat(), "task": "M1-T01",
        "test": "FRAME-01", "scope": "CPU contract fixtures only, no renderer or bgfx linkage",
        "seed": None, "uncertainty": "Exact error and integer counter comparisons",
        "command": sys.orig_argv, "result": "blocked",
    }
    try:
        report.update(metadata())
        rows = [check(run, mode, enabled) for mode in MODES for enabled in (0, 1)]
        report["rows"] = rows
        report["result"] = "pass" if all(r["result"] == "pass" for r in rows) else "fail"
    except (OSError, subprocess.CalledProcessError) as exc:
        report["error"] = str(exc)
        print(exc, file=sys.stderr)
    target = evidence / "contract-tests.json"
    target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(report["result"], target)
    return int(report["result"] != "pass")


if __name__ == "__main__":
    sys.exit(main())
