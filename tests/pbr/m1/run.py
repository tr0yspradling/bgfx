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
          "include/bgfx/bgfx.h", "include/bgfx/defines.h")
FLAGS = ["-arch", "arm64", "-Iinclude", "-Isrc", "-std=c++20", "-Wall", "-Wextra",
         "-Werror", "-pedantic", "-fno-exceptions", "-fno-rtti"]
MODES = {"Debug": ["-O0", "-g"], "Release": ["-O2", "-DNDEBUG"]}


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
    seen = set()
    for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        case = json.loads(line)
        if not isinstance(case, dict) or type(case.get("pass")) is not bool:
            raise ValueError(f"invalid case on line {index}")
        for key in ("case", "expected", "actual"):
            if not isinstance(case.get(key), str) or not case[key].strip():
                raise ValueError(f"invalid {key} on line {index}")
        if case["case"] in seen:
            raise ValueError(f"duplicate case on line {index}")
        seen.add(case["case"])
        effects = [case.get(key) for key in ("draws", "allocations", "view_mutations")]
        if any(type(count) is not int or count < 0 for count in effects):
            raise ValueError(f"invalid counters on line {index}")
        passed = (case["pass"] and case["actual"] == case["expected"]
                  and (case["expected"] == "Ok" or not any(effects)))
        case["result"] = "pass" if passed else "fail"
        cases.append(case)
    if not cases:
        raise ValueError("no case output")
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
