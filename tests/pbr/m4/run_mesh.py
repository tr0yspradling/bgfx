"""Capture or verify the M4-T02 static triangle and hierarchy checks on Apple Silicon."""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Callable
import unittest

from build_asset_macos import CODECS, RECEIPT, TOOL, build
from experiment import (BGFX, ENV, freeze, metadata, native, output, read_json, require,
                        run_command, save, sha256, verify, verify_inputs)
from mesh_checks import TOLERANCE, measure, verify_cases
from mesh_input import NATIVE_LIMITS
from run_schema import LIMITS, SUITE, canonical, destination


ROOT = BGFX / ".build/m4"
REPORT = "mesh-cases.json"
PATTERN = "test_mesh*.py"
CONTRACT = dict(task="M4-T02", test="ASSET-02", features=["A06"], source_profile=1, evidence_level="E2",
                scope="Static triangles, shared local streams, transformed samples and conservative bounds",
                configuration="Release", release="unqualified", seed=None, source_limits=LIMITS,
                mesh_limits=NATIVE_LIMITS, mesh_command=[str(TOOL.relative_to(BGFX)), "--mesh"],
                comparison=dict(exact="Integers, topology, shapes, locations and codes",
                                max_abs_float=TOLERANCE, repeat="Identical observations"))


@dataclass(frozen=True)
class AssetChecks:
    report: str
    pattern: str
    contract: dict
    measure: Callable
    verify_cases: Callable
    extra_sources: tuple = ()

    @property
    def unit(self):
        return ["-B", "-m", "unittest", "discover", "-s", str(SUITE), "-p", self.pattern, "-v"]


MESH = AssetChecks(REPORT, PATTERN, CONTRACT, measure, verify_cases)
UNIT = MESH.unit


def schema_receipt(run):
    # Use a separate process. ASSET-01 verifies its own imported module inventory
    # and the archived M2 basis, M3 lookup, bakes and two-sky study in place.
    folder = destination(ROOT, run)
    source = folder / "schema-cases.json"
    digest = sha256(source)
    argv = [sys.executable, "-B", str(SUITE / "run_schema.py"), run, "--verify"]
    check = subprocess.run(argv, env=ENV, cwd=BGFX, timeout=120, capture_output=True, text=True)
    require(check.returncode == 0, "ASSET-01 replay failed: " + check.stderr.strip())
    record = read_json(source.read_bytes())
    require(digest == sha256(source) and record["result"] == "pass" and record["run"] == run,
            "Changed source evidence")
    receipt = dict(run=run, sha256=digest, request_sha256=sha256(folder / "request.json"),
                   archive_sha256=record["archive"]["sha256"], lighting=record["lighting"], command=argv)
    return receipt, set(record["archive"]["sources"])


def sources(schema_sources, tool, checks=MESH):
    files = schema_sources | {str(p.relative_to(BGFX)) for p in (BGFX / SUITE).glob(checks.pattern)}
    files.update(str(SUITE / name) for name in ("build_asset_macos.py", "mesh_cases.py", "mesh_input.py",
                                                "mesh_checks.py", "run_mesh.py"))
    files.update(str(SUITE / name) for name in checks.extra_sources)
    for unit in tool["config"]["dependencies"].values():
        files.update(unit)
    return sorted(files)


def test_ids(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from test_ids(test)
        else:
            yield test.id()


def unit_count(folder, processes, checks=MESH):
    require(set(processes) == {"unit"}, "Missing unit run")
    unit = processes["unit"]
    require(unit["argv"][1:] == checks.unit and unit["expected"] == unit["exit"] == 0, "Wrong unit command")
    for stream in ("stdout", "stderr"):
        require(sha256(folder / ("unit." + stream)) == unit[stream], "Changed unit " + stream)
    log = (folder / "unit.stderr").read_text()
    summary = re.search(r"\nRan ([1-9][0-9]*) tests? in [0-9.]+s\n\nOK\n\Z", log)
    passed = re.findall(r"^test_\w+ \(([\w.]+)\) \.\.\. ok$", log, re.MULTILINE)
    expected = list(test_ids(unittest.TestLoader().discover(str(BGFX / SUITE), pattern=checks.pattern)))
    require(summary and int(summary[1]) == len(passed) and passed == expected,
            f"Require the complete passing {checks.pattern} suite without skips")
    return len(passed)


def check_report(folder, run, request, report, checks=MESH):
    require(canonical(request) == canonical(dict(request, **checks.contract, run=run, result="blocked")),
            "Unexpected asset request")
    count = unit_count(folder, report["processes"], checks)
    expected = dict(request, result="pass", unit_tests=count, processes=report["processes"],
                    measurements=report["measurements"])
    require(canonical(report) == canonical(expected), "Asset report and request disagree")


def check_tool(tool):
    require(TOOL.resolve() == TOOL and sha256(TOOL) == tool["sha256"], "Changed asset executable")
    require(tool["config"]["recipe"]["codecs"] == {p: sha256(BGFX / p) for p in CODECS},
            "Changed bimg decoder sources")
    current = read_json(RECEIPT.read_bytes())
    # A later commit can leave the measured code, compiler and executable intact.
    # Keep the original checkout in the evidence without requiring it to be HEAD.
    current["config"]["checkout"] = tool["config"]["checkout"]
    require(canonical(current) == canonical(tool), "Asset build receipt differs")


def run(args, checks=MESH):
    native()
    os.chdir(BGFX)
    os.umask(0o077)
    folder = destination(ROOT, args.run)
    if args.verify:
        report = read_json((folder / checks.report).read_bytes())
        request = read_json((folder / "request.json").read_bytes())
        check_report(folder, args.run, request, report, checks)
        receipt, inputs = schema_receipt(report["schema"]["run"])
        require(canonical(receipt) == canonical(report["schema"]), "Changed ASSET-01 or lighting receipt")
        require(sorted(report["archive"]["sources"]) == sources(inputs, report["tool"], checks), "Incomplete source inventory")
        verify(BGFX, folder / "sources.zip", report["archive"])
        check_tool(report["tool"])
        checks.verify_cases(folder, report["measurements"])
        print("Verified", folder / checks.report)
        return 0

    folder.parents[1].mkdir(parents=True)
    folder.mkdir(parents=True)
    report = dict(checks.contract, run=args.run, result="blocked", command=sys.orig_argv,
                  utc=datetime.now(timezone.utc).isoformat())
    try:
        meta = metadata()
        meta.pop("source_sha256")
        verify_inputs(meta["git"])
        report.update(meta, os_build=output("sw_vers", "-buildVersion"),
                      cpu=output("sysctl", "-n", "machdep.cpu.brand_string"), python_sha256=sha256(sys.executable))
        receipt, inputs = schema_receipt(args.schema)
        tool, compiled, linked = build()
        require(tool["config"]["checkout"] == meta["git"]["bgfx"]["head"], "Checkout changed during build")
        archive = freeze(BGFX, folder / "sources.zip", sources(inputs, tool, checks))
        report.update(schema=receipt, tool=tool, compiled=compiled, linked=linked, archive=archive)
        save(folder / "request.json", report)
        report["result"] = "fail"
        report["measurements"] = checks.measure(folder)
        checks.verify_cases(folder, report["measurements"])
        run_command(folder, report, "unit", [sys.executable, *checks.unit])
        report["unit_tests"] = unit_count(folder, report["processes"], checks)
        check_tool(tool)
        verify(BGFX, folder / "sources.zip", archive)
        report["result"] = "pass"
        check_report(folder, args.run, read_json((folder / "request.json").read_bytes()), report, checks)
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        if report["result"] == "pass":
            report["result"] = "fail"
        report["error"] = str(exc)
        print(exc, file=sys.stderr)
    save(folder / checks.report, report)
    print(report["result"], folder / checks.report)
    return int(report["result"] != "pass")


def main(description, checks):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("run")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--schema", help="Accepted M4-T01 source run with its M2 and M3 inputs")
    action.add_argument("--verify", action="store_true", help="Check an existing capture without writing")
    try:
        sys.exit(run(parser.parse_args(), checks))
    except (ValueError, KeyError, OSError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main(__doc__, MESH)
