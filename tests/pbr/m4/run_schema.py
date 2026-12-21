"""ASSET-01 source checks for a reviewed M3 lighting profile on Apple Silicon."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import zlib

from asset_schema import inspect_asset
from asset_source import LIMITS, fingerprint
from schema_cases import EXPECTED, GEOMETRY, changed, positives, rejections, relative_files, swatch


BGFX = Path(__file__).resolve().parents[3]
VERSIONS = dict(schema=1, material=1, coordinates=1, diffuse=2, specular=2,
                basis=2, sampler=2, profile=1, compact=1, payloads=5)
REPORT = "schema-cases.json"
COMPATIBILITY = "pbr-6/bgfx-178/shader-14/environment-1/asset-0"
SUITE = Path("tests/pbr/m4")
PATTERN = "test_schema*.py"
UNIT = ["-B", "-m", "unittest", "discover", "-s", str(SUITE), "-p", PATTERN, "-v"]
CONTRACT = dict(task="M4-T01", test="ASSET-01", source_profile=1, evidence_level="E2",
                release="unqualified", limits=LIMITS, seed=None,
                scope="Source records, declared bounds and encoded image bytes. No runtime upload.",
                comparison="Exact, including diagnostics and changed-input controls")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def canonical(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def destination(root, run):
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", run), "Invalid run ID")
    folder = root / run / "evidence/M4"
    require(folder == folder.resolve(), "Redirected evidence directory")
    return folder


def unit_count(folder, processes):
    require(set(processes) == {"unit"}, "Missing unit checks")
    unit = processes["unit"]
    require(unit["argv"][1:] == UNIT and unit["expected"] == unit["exit"] == 0, "Wrong unit invocation")
    logs = {stream: (folder / ("unit." + stream)).read_bytes() for stream in ("stdout", "stderr")}
    for stream, data in logs.items():
        require(hashlib.sha256(data).hexdigest() == unit[stream], "Changed unit " + stream)
    log = logs["stderr"].decode("utf-8")
    summary = re.search(r"\nRan ([1-9][0-9]*) tests? in [0-9.]+s\n\nOK\n\Z", log)
    require(summary and int(summary[1]) == len(re.findall(r"^test_.* \.\.\. ok$", log, re.MULTILINE)),
            "Require a nonempty, successful unit run without skips")
    return int(summary[1])


def check_report(folder, run, request, report):
    require(canonical(request) == canonical(dict(request, **CONTRACT, run=run, result="blocked")),
            "Unexpected schema request")
    count = unit_count(folder, report["processes"])
    expected = dict(request, result="pass", unit_tests=count, processes=report["processes"],
                    lighting=report["lighting"], measurements=report["measurements"])
    require(canonical(report) == canonical(expected), "Report and request disagree")


def check_lighting(header, table, expected, *, compatibility=COMPATIBILITY):
    require(compatibility == COMPATIBILITY, "Incompatible study package")
    require(header == struct.pack("<8s10I", b"PBRENV01", *VERSIONS.values()),
            "Incompatible environment, material or lookup revision")
    require(table and hashlib.sha256(table).hexdigest() == expected, "Missing or incompatible lookup")


def lighting(review, record):
    from experiment import sha256
    from run_packages import verified
    from run_reflectance import checked
    skies = ("studio", "outdoor")
    root, bake = verified(record["request"]["bakes"], skies)
    ref, lookup = checked(bake["request"]["lookup"])
    require(record["bake_manifest"] == sha256(root / "bake-manifest.json")
            and bake["basis"] == lookup["table"], "Study, bakes and measured table disagree")
    indexes = {}
    for sky in skies:
        path = root / sky / "environment.bin"
        check_lighting(path.read_bytes()[:48], (root / sky / "basis.ktx").read_bytes()[68:], lookup["table"],
                       compatibility=record["package"]["compatibility"])
        indexes[sky] = sha256(path)
    return dict(study=record["run"], study_sha256=sha256(review / "review.json"), package=record["package"],
                bakes=bake["run"], bake_sha256=record["bake_manifest"], versions=VERSIONS,
                index_sha256=indexes, lookup=lookup["run"], lookup_sha256=sha256(ref / "reflectance.json"),
                basis=lookup["request"]["basis"], table_sha256=lookup["table"])


def evaluate(directory):
    rows, counts = {}, {}
    for outcome, cases in (("equivalent", positives()), ("different", changed()), ("rejected", rejections())):
        counts[outcome] = 0
        for case in cases:
            path = directory / case.name
            require(case.name not in rows and path.resolve() == path and path.read_bytes() == case.data,
                    "Missing, changed or duplicate fixture " + case.name)
            result = inspect_asset(path)
            if case.error:
                error = result.get("error", {})
                correct = (set(result) == {"error"} and error.get("source") == case.name
                           and (error.get("code"), error.get("at")) == case.error and bool(error.get("message")))
            else:
                correct = ("scene" in result and "error" not in result
                           and (result["scene"] == EXPECTED) == (outcome == "equivalent")
                           and result["warnings"] == ([case.warning] if case.warning else []))
            rows[case.name] = dict(feature="A02" if path.suffix == ".glb" else "A01",
                                   input=fingerprint(case.data), expected=outcome,
                                   diagnostic=case.error and list(case.error), warning=case.warning,
                                   observed=result, result="pass" if correct else "fail")
            counts[outcome] += 1

    files = {"data/mesh bytes.bin": GEOMETRY, "data/corners.png": swatch()}
    for name, data in files.items():
        path = directory / name
        require(path.resolve() == path and path.read_bytes() == data, "Changed relative resource " + name)
    require(all(counts.values()) and {"embedded.gltf", "packed.glb"} <= rows.keys(),
            "Incomplete fixture coverage")
    return dict(features=["A01", "A02"], counts=counts, reference=EXPECTED,
                relative_files={k: fingerprint(v) for k, v in files.items()}, cases=rows)


def measure(folder):
    fixtures = folder / "fixtures"
    fixtures.mkdir()
    relative_files(fixtures)
    for group in (positives, changed, rejections):
        for case in group():
            case.write(fixtures)
    return evaluate(fixtures)


def verify_cases(folder, measurements):
    replay = evaluate(folder / "fixtures")
    require(canonical(replay) == canonical(measurements), "Source observations differ on replay")
    failed = [name for name, row in replay["cases"].items() if row["result"] != "pass"]
    require(not failed, "Unexpected source observations " + ", ".join(failed))


def sources():
    # Capture the selected tests and every imported reader, including the
    # M2/M3 checks. Adding an unrelated M4 suite must leave this run usable.
    files = set(SUITE.glob(PATTERN))
    for module in tuple(sys.modules.values()):
        path = getattr(module, "__file__", None)
        if path and Path(path).is_relative_to(BGFX):
            files.add(Path(path).relative_to(BGFX))
    return sorted(files)


def run(args):
    # Keep the existing M2/M3 experiment files byte-identical for archived replays.
    sys.path[:0] = [str(BGFX / "tests/pbr" / name) for name in ("m3", "m2")]
    from experiment import (freeze, metadata, native, output, read_json, run_command, save, sha256,
                            verify, verify_inputs)
    from run_review import receipt

    native()
    os.chdir(BGFX)
    os.umask(0o077)
    folder = destination(BGFX / ".build/m4", args.run)
    if args.verify:
        report = read_json((folder / REPORT).read_bytes())
        check_report(folder, args.run, read_json((folder / "request.json").read_bytes()), report)
        require(sorted(report["archive"]["sources"]) == [str(p) for p in sources()], "Incomplete archive")
        verify(BGFX, folder / "sources.zip", report["archive"])
        verify_cases(folder, report["measurements"])
        require(canonical(lighting(*receipt(report["study"]))) == canonical(report["lighting"]), "Changed lighting")
        print("Verified", folder / REPORT)
        return 0

    folder.parents[1].mkdir(parents=True)
    folder.mkdir(parents=True)
    report = dict(CONTRACT, run=args.run, study=args.study, result="blocked",
                  command=sys.orig_argv, utc=datetime.now(timezone.utc).isoformat())
    try:
        info = metadata()
        info.pop("source_sha256")
        verify_inputs(info["git"])
        report.update(info, os_build=output("sw_vers", "-buildVersion"),
                      cpu=output("sysctl", "-n", "machdep.cpu.brand_string"),
                      python_sha256=sha256(sys.executable), zlib=zlib.ZLIB_RUNTIME_VERSION,
                      archive=freeze(BGFX, folder / "sources.zip", sources()))
        save(folder / "request.json", report)
        report["result"] = "fail"
        report["lighting"] = lighting(*receipt(args.study))
        report["measurements"] = measure(folder)
        verify_cases(folder, report["measurements"])
        run_command(folder, report, "unit", [sys.executable, *UNIT])
        report["unit_tests"] = unit_count(folder, report["processes"])
        verify(BGFX, folder / "sources.zip", report["archive"])
        report["result"] = "pass"
        check_report(folder, args.run, read_json((folder / "request.json").read_bytes()), report)
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        if report["result"] == "pass":
            report["result"] = "fail"
        report["error"] = str(exc)
        print(exc, file=sys.stderr)
    save(folder / REPORT, report)
    print(report["result"], folder / REPORT)
    return int(report["result"] != "pass")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--study", help="M3-T10 study run with its M3-T07 and M3-T06 inputs")
    action.add_argument("--verify", action="store_true", help="Replay an existing run without writing")
    try:
        sys.exit(run(parser.parse_args()))
    except (ValueError, KeyError, OSError, TypeError) as error:
        sys.exit(str(error))
