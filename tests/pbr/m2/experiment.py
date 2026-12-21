"""Native arm64 numerical experiments. Preserve the request, measurements, failures and local sources."""

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

PBR = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PBR/"m1"), str(PBR/"common")]
from build_macos import ENV, verify_inputs
from dev_macos import native
from input_archive import freeze, verify
from run import BGFX, metadata, output, sha256

CXX = ("xcrun clang++ -arch arm64 -std=c++20 -Wall -Wextra -Werror -pedantic "
       "-fno-exceptions -fno-rtti -fno-fast-math -ffp-contract=off").split()
MODES = {"debug": ["-O0","-g"], "release": ["-O3","-DNDEBUG"],
         "sanitize": ["-O1","-g","-fsanitize=address,undefined","-fno-sanitize-recover=all"]}


def require(test, message):
    if not test:
        raise ValueError(message)


def finite(x):
    require(type(x) in (float, int) and math.isfinite(x), f"invalid measurement {x!r}")
    return x


def read_json(text):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "duplicate key")
        return obj
    return json.loads(text, object_pairs_hook=unique, parse_constant=finite,
                      parse_float=lambda s: finite(float(s)))


def location(level, name):
    require(level in ("M2", "M3") and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", name),
            "invalid experiment name")
    dest = BGFX/".build"/level.lower()/name/"evidence"/level
    require(dest.resolve() == dest, "redirected experiment output")
    return dest


def save(target, data):
    with target.open("x") as stream:
        json.dump(data, stream, allow_nan=False, indent=2)
        stream.write("\n")


def run_command(folder, report, name, argv, *, cwd=BGFX, expected=0, timeout=1800, stdin=None, env=None):
    rows = report.setdefault("processes", {})
    require(re.fullmatch("[A-Za-z0-9._-]+", name) and name not in rows, "invalid or duplicate step")
    row = rows[name] = dict(argv=list(map(str,argv)), cwd=str(cwd), expected=expected)
    out, err = folder/(name+".stdout"), folder/(name+".stderr")
    if stdin:
        row["stdin"] = {"path":str(stdin), "sha256":sha256(stdin)}
    with out.open("xb") as stdout, err.open("xb") as stderr:
        cmd = dict(cwd=cwd, env=ENV if env is None else env, stdout=stdout, stderr=stderr, timeout=timeout)
        if stdin:
            with stdin.open("rb") as inputs:
                proc = subprocess.run(argv, stdin=inputs, **cmd)
        else:
            proc = subprocess.run(argv, **cmd)
    row.update(exit=proc.returncode, stdout=sha256(out), stderr=sha256(err))
    require(proc.returncode == expected, f"{name} returned {proc.returncode}, see {err}")
    return out.read_text()


def build(folder, report, name, sources, *, mode="release", flags=(), libs=()):
    binary = folder/name
    run_command(folder, report, name+"-build", [*CXX,*MODES[mode],*flags,*sources,*libs,"-o",binary])
    report.setdefault("binaries",{})[name] = sha256(binary)
    return binary


def experiment(run_id, task, test, filename, sources, request, measure, *, level="E2"):
    """Run measure(dest, report) only after freezing the cases and implementation."""
    native()
    os.chdir(BGFX)
    os.umask(0o077)
    epoch = task.split("-")[0]
    dest = location(epoch, run_id)
    dest.parents[1].mkdir(parents=True)
    dest.mkdir(parents=True)
    report = dict(run=run_id, task=task, test=test, result="blocked", command=sys.orig_argv,
                  utc=datetime.now(timezone.utc).isoformat(), evidence_level=level,
                  request=request, release="unqualified")
    try:
        meta = metadata()
        # M1 records its fixed test inputs here. This experiment has its own archive.
        meta.pop("source_sha256")
        verify_inputs(meta["git"])
        report.update(meta)
        report["os_build"] = output("sw_vers", "-buildVersion")
        paths = ["tests/pbr/m2/experiment.py","tests/pbr/m1/run.py","tests/pbr/m1/build_macos.py",
                 "tests/pbr/common/dev_macos.py","tests/pbr/common/input_archive.py",*sources]
        report["archive"] = freeze(BGFX, dest/"sources.zip", paths)
        save(dest/"request.json",report)
        report["result"] = "fail"
        measure(dest,report)
        verify(BGFX,dest/"sources.zip",report["archive"])
        report["result"] = "pass"
    except (ValueError, TypeError, KeyError, IndexError, RuntimeError, OSError, ArithmeticError,
            subprocess.SubprocessError) as exc:
        report["error"] = str(exc)
        print(exc,file=sys.stderr)
    save(dest/filename,report)
    print(report["result"], dest/filename)
    return int(report["result"] != "pass")
