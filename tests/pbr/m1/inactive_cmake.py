"""Offline CMake compatibility supplement for M1-T11 on Apple Silicon."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import time


HERE = Path(__file__).resolve().parent
BGFX = HERE.parents[2]
PROJECT = HERE / "cmake"
WRAPPER_REVISION = "bde764cb5c705241fb9cb1bab22cc9e7327e61cb"
WRAPPER_SHA256 = "8413ae2c14d713ccbeb88fe5ef7af95f2f64600f9bfa34707439d0c10e5055f4"
WRAPPER_LICENSE_SHA256 = "a2010f343487d3f7618affe54f789f5487602331c0a8d03f49e9a7c547cf0499"
PINS = {
    "bgfx": "480b30456b652d39d5bff0e2cdba07755f3bb910",
    "bx": "dd48339d99bc5e5e54e16747779c909c8c95bb61",
    "bimg": "8ac8ecf85671fb4923bf8e4ca53c1af38563298a",
}
ENV = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "DEVELOPER_DIR") if key in os.environ}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def file_record(path):
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": sha256(path)}


def verify_wrapper(archive, staged):
    require(sha256(archive) == WRAPPER_SHA256, "unexpected M0 wrapper archive digest")
    require(staged.name == f"bgfx.cmake-{WRAPPER_REVISION}" and staged.is_dir(),
            "missing reviewed staged wrapper")
    checked = 0
    with tarfile.open(archive) as bundle:
        require(bundle.pax_headers.get("comment") == WRAPPER_REVISION,
                "wrapper archive revision mismatch")
        prefix = staged.name + "/"
        for member in bundle.getmembers():
            if not member.isfile():
                continue
            require(member.name.startswith(prefix), f"unexpected wrapper member {member.name}")
            relative = member.name[len(prefix):]
            extracted = staged / relative
            source = bundle.extractfile(member)
            require(source is not None and extracted.is_file(), f"missing staged wrapper file {relative}")
            require(hashlib.sha256(source.read()).hexdigest() == sha256(extracted),
                    f"staged wrapper differs at {relative}")
            checked += 1
    require(checked > 20, "incomplete wrapper archive comparison")
    require(sha256(staged / "LICENSE") == WRAPPER_LICENSE_SHA256, "wrapper license mismatch")
    return checked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("native macOS arm64 required")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,23}", args.run_id):
        parser.error("use a short T11 run ID")

    run = BGFX / ".build/m1" / args.run_id
    require(run.is_dir() and run.resolve() == run, f"missing T11 run {run}")
    scratch = run / "cmake"
    evidence = run / "evidence/M1/cmake"
    require(not scratch.exists() and not evidence.exists(), "remove only the prior CMake supplement before retrying")
    scratch.mkdir()
    evidence.mkdir(parents=True)

    m0 = BGFX / ".build/m0/mac01"
    archive = m0 / "cmake/wrapper.tar.gz"
    wrapper = m0 / "cmake" / f"bgfx.cmake-{WRAPPER_REVISION}"
    wrapper_files = verify_wrapper(archive, wrapper)
    stock = m0 / "ref"
    live = run / "source"
    enabled = run / "ordinary-on/bgfx/.build/osx-arm64/bin"
    stock_archive = stock / "bgfx/.build/osx-arm64/bin/libbgfxRelease.a"
    for repo, pin in PINS.items():
        require((stock / repo).is_dir() and (live / repo).is_dir(), f"missing {repo} source snapshot")
        if repo != "bgfx":
            head = subprocess.check_output(
                ["git", "--no-optional-locks", "-C", BGFX.parent / repo, "rev-parse", "HEAD"],
                text=True, env=ENV).strip()
            require(head == pin, f"live {repo} pin changed")
    for artifact in (stock_archive, *(enabled / f"lib{name}Release.a" for name in ("bgfx", "bimg", "bx"))):
        require(artifact.is_file(), f"missing archive {artifact}")

    report = {
        "run": args.run_id,
        "task": "M1-T11",
        "test": "FRAME-04 supplemental CMake compatibility",
        "utc": datetime.now(timezone.utc).isoformat(),
        "result": "incomplete",
        "wrapper": {
            "revision": WRAPPER_REVISION,
            "archive": file_record(archive),
            "license": file_record(wrapper / "LICENSE"),
            "staged_files_verified": wrapper_files,
        },
        "pins": PINS,
        "inputs": {
            "project": {path.name: file_record(path) for path in sorted(PROJECT.iterdir()) if path.is_file()},
            "runner": file_record(Path(__file__)),
            "stock_bgfx": file_record(stock_archive),
            "enabled_archives": {name: file_record(enabled / f"lib{name}Release.a")
                                 for name in ("bgfx", "bimg", "bx")},
        },
        "commands": [],
        "checks": {},
        "limitations": [
            "CMake source probes do not initialize a renderer or qualify an installed package.",
            "The reviewed wrapper has no --with-pbr package option; enabled identity uses the existing T11 static archive through an imported normal link.",
        ],
    }

    def save():
        (evidence / "report.json").write_text(json.dumps(report, indent=2) + "\n")

    def call(label, command, expected=0, contains=None):
        command = [str(item) for item in command]
        record = {"label": label, "argv": command, "expected": expected}
        report["commands"].append(record)
        save()
        start = time.monotonic()
        result = subprocess.run(command, cwd=scratch, env=ENV,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        (evidence / f"{label}.log").write_bytes(result.stdout)
        record.update(exit=result.returncode, seconds=round(time.monotonic() - start, 3))
        save()
        require(result.returncode == expected, f"{label} returned {result.returncode}, see its log")
        if contains is not None:
            require(contains.encode() in result.stdout, f"{label} missed expected diagnostic")
        return result.stdout.decode(errors="replace")

    def configure(label, build, roots, mode, **values):
        command = ["cmake", "-G", "Ninja", "-S", PROJECT, "-B", build,
                   "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_OSX_ARCHITECTURES=arm64",
                   "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON", f"-DPROBE_MODE={mode}"]
        for repo in PINS:
            command.extend([f"-D{repo.upper()}_DIR:PATH={roots / repo}",
                            f"-DEXPECTED_{repo.upper()}_DIR:PATH={roots / repo}"])
        command.extend(f"-D{key}={value}" for key, value in values.items())
        call(label, command)

    # Negative checks run first: reject source substitution, then require the
    # real stock archive to fail solely at the public PBR query.
    wrong = scratch / "wrong-source"
    wrong_command = ["cmake", "-G", "Ninja", "-S", PROJECT, "-B", wrong,
                     "-DCMAKE_OSX_ARCHITECTURES=arm64", "-DPROBE_MODE=source",
                     f"-DWRAPPER_DIR={wrapper}"]
    for repo in PINS:
        selected = live / ("bx" if repo == "bgfx" else repo)
        wrong_command.extend([f"-D{repo.upper()}_DIR:PATH={selected}",
                              f"-DEXPECTED_{repo.upper()}_DIR:PATH={live / repo}"])
    call("negative-source-resolution", wrong_command, expected=1, contains="M1 rejected BGFX_DIR")
    report["checks"]["wrong_source_rejected"] = True

    stock_query = scratch / "stock-query"
    configure("stock-query-configure", stock_query, live, "archive",
              BGFX_ARCHIVE=stock_archive,
              BIMG_ARCHIVE=enabled / "libbimgRelease.a",
              BX_ARCHIVE=enabled / "libbxRelease.a")
    failure = call("negative-stock-query", ["cmake", "--build", stock_query, "--target", "m1-query", "--parallel", "4"], expected=1)
    undefined = re.findall(r'"([^"]+)", referenced from:', failure)
    require(undefined == ["bgfx::pbr::getBuildInfo()"],
            f"stock substitution failed for unexpected symbols: {undefined}")
    require("symbol(s) not found for architecture arm64" in failure and "library not found" not in failure,
            "stock substitution did not reach the expected arm64 symbol failure")
    report["checks"]["stock_failed_only_at_query"] = True

    # Source resolution checks extend the archived M0 wrapper replay for both
    # pristine and current snapshots, fully offline and without a native launch.
    for label, roots in (("stock-source", stock), ("live-source", live)):
        build = scratch / label
        configure(label + "-configure", build, roots, "source", WRAPPER_DIR=wrapper,
                  BGFX_AMALGAMATED="OFF")
        require(not (build / "_deps").exists(), f"{label} created a download tree")
        cache = (build / "CMakeCache.txt").read_text()
        require("FETCHCONTENT_FULLY_DISCONNECTED:BOOL=ON" in cache, f"{label} was not offline")
        commands = json.loads((build / "compile_commands.json").read_text())
        selected = {Path(row["file"]).resolve() for row in commands}
        for repo in PINS:
            require(any(path.is_relative_to((roots / repo).resolve()) for path in selected),
                    f"{label} did not select {repo}")
        call(label + "-build", ["cmake", "--build", build, "--target", "m1-source-probe", "--parallel", "4"])
        output = call(label + "-run", [build / "m1-source-probe"])
        require("API 178" in output and "invalid version rejected" in output,
                f"{label} source probe response changed")
        shutil.copy2(build / "source-probe.map", evidence / f"{label}.map")
        report["checks"][label] = {
            "result": output.strip(),
            "compile_units": len(commands),
            "map": file_record(evidence / f"{label}.map"),
        }

    live_query = scratch / "live-query"
    configure("live-query-configure", live_query, live, "archive",
              BGFX_ARCHIVE=enabled / "libbgfxRelease.a",
              BIMG_ARCHIVE=enabled / "libbimgRelease.a",
              BX_ARCHIVE=enabled / "libbxRelease.a")
    call("live-query-build", ["cmake", "--build", live_query, "--target", "m1-query", "--parallel", "4"])
    query_output = call("live-query-run", [live_query / "m1-query"])
    require("query=1" in query_output and "api=178" in query_output and "shader=14" in query_output,
            "enabled build info response changed")
    mapping = (live_query / "query.map").read_text(errors="replace")
    owners = re.findall(r"^\[\s*(\d+)\] .*/libbgfxRelease\.a\(([^)]+)\)$", mapping, re.M)
    query_refs = re.findall(r"^0x[0-9A-Fa-f]+\s+0x[0-9A-Fa-f]+\s+\[\s*(\d+)\] __ZN4bgfx3pbr12getBuildInfoEv$", mapping, re.M)
    require(len(query_refs) == 1, "expected one linked getBuildInfo definition")
    owner = [unit for number, unit in owners if number == query_refs[0]]
    require(owner == ["pbr.o"], f"unexpected query owner: {owner}")
    shutil.copy2(live_query / "query.map", evidence / "live-query.map")
    report["checks"]["enabled_query"] = {
        "result": query_output.strip(),
        "owner": owner[0],
        "normal_static_link": True,
        "map": file_record(evidence / "live-query.map"),
    }

    report["result"] = "pass"
    save()
    print(f"M1-T11 offline CMake compatibility passed: {evidence / 'report.json'}")


if __name__ == "__main__":
    main()
