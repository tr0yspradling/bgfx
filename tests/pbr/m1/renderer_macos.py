"""M1-T04. Check native selection against the ordinary Release T03 package."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import zipfile

from build_macos import ENV, OUTPUT, command, recipe, verify_inputs
from check_macos import link_args
from package_id import package_record, verify_versions
from run import BGFX, metadata, output, sha256


FIXTURE = Path("tests/pbr/m1/renderer_macos.mm")
CASES = {
    "strict": ("Metal", False, 0, ""),
    "unavailable": ("Direct3D 12", False, 20, "Requested renderer Direct3D 12 unavailable. Fallback disabled."),
    "degraded": ("Direct3D 12", True, 0, "Requested renderer Direct3D 12 unavailable. Using Metal."),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate(cases, build, device):
    """Check observed evidence independently of the probe's own exit status."""
    require(cases.keys() == CASES.keys(), "incomplete selection runs")
    seen = set()
    for mode, (request, fallback, status, diagnostic) in CASES.items():
        row, code, stderr = cases[mode]
        pid = row["pid"]
        require(type(pid) is int and pid > 0 and pid not in seen, "expected separate processes")
        seen.add(pid)
        require(all(row[key] == value for key, value in build.items()), f"{mode} package mismatch")
        supported = row["supported"]
        require(isinstance(supported, list) and "Metal" in supported
                and "Direct3D 12" not in supported and supported == cases["strict"][0]["supported"],
                f"{mode} unexpected renderer inventory")
        require(row["requested"] == request and row["fallback"] is fallback
                and row["diagnostic"] == diagnostic and code == status
                and (not diagnostic or diagnostic in stderr.splitlines()),
                f"{mode} incorrect preference, fallback, diagnostic or exit")
        counts = row["init_count"], row["frames"], row["shutdown_count"]
        require(all(type(n) is int for n in counts), f"{mode} invalid lifecycle counts")
        if mode == "unavailable":
            require(row["actual"] is None and counts == (0, 0, 0), "unavailable backend was attempted")
            continue
        require(counts[0] == counts[2] == 1 and counts[1] > 0, f"{mode} incomplete lifecycle")
        require(row["init_fallback"] is False and
                row["init_type"] == row["actual"] == row["caps_renderer"] == row["after"] == "Metal",
                f"{mode} renderer mismatch or loss")
        adapter = row["adapter"]
        require(adapter["name"] == device["name"] and adapter["vendor_id"] == 0x106b
                and adapter["registry_id"] == adapter["queue_registry_id"] ==
                adapter["layer_registry_id"] == device["registry_id"] != 0
                and adapter["device_id"] >= 1004 and adapter["family_supported"] is True,
                f"{mode} unexpected Metal device, family, queue or surface")
        caps = row["caps"]
        require(caps["supported"] and caps["limits"]["maxViews"] > 0 and caps["formats"].get("BGRA8")
                and caps["color_space"]["Srgb"] is True
                and all(type(caps[k]) is bool for k in ("homogeneous_depth", "origin_bottom_left")),
                f"{mode} incomplete capabilities")
        surface = row["surface"]
        require(surface["width"] == surface["actual_width"] > 0
                and surface["height"] == surface["actual_height"] > 0
                and surface["format"] == "BGRA8" and surface["samples"] == 1
                and surface["flags"] == surface["reset"] == 0
                and row["pixel_bgra"] == [96, 64, 32, 255], f"{mode} unexpected surface or clear")


def package_inputs(archive, digest, info):
    """Trust the accepted T03 ZIP, independent of the mutable build directory."""
    verify_inputs(info["git"])
    verify_versions(BGFX)
    require(sha256(archive) == digest, "T03 ZIP digest mismatch")
    with zipfile.ZipFile(archive) as z:
        def read(path):
            return json.loads(z.read("evidence/M1/link-maps/" + path))

        record = read("ordinary-on/Release-package.json")
        results = read("links/results.json")
        headers = read("inputs.json")["source_sha256"]
    require(results["task"] == "M1-T03", "missing T03 results")
    row, = (r for r in results["rows"] if r["enabled"] and r["route"] == "ordinary"
            and r["mode"] == "Release")
    # This driver replays the frozen revision-1 consumer. Never pair a
    # historical archive with a newer live PBR header or descriptor layout.
    root = archive.parent / "ordinary-on/bgfx"
    paths = ("scripts/bgfx.lua", "scripts/genie.lua", "src/amalgamated.cpp",
             "src/pbr/contract.inl", "include/bgfx/pbr.h", "src/pbr.cpp")
    local = {name: sha256(root/name) for name in paths}
    log = archive.parent / "evidence/M1/link-maps/ordinary-on"
    expected = package_record(dict(info, local_inputs=local), "ordinary", "Release",
                              recipe(log, "ordinary", "Release"),
                              compatibility="pbr-1/bgfx-178/shader-14/environment-0/asset-0")
    require(record == expected, "checkout identity, tools or archived library inputs differ from T03")
    build = dict(build_id=record["build_id"], commit=record["inputs"]["commits"]["bgfx"],
                 compatibility=record["inputs"]["compatibility"])
    require(all(row["identity"][k] == v for k, v in build.items()), "T03 identity mismatch")
    libs = [root / OUTPUT / f"lib{name}Release.a" for name in ("bgfx", "bimg", "bx")]
    hashes = {p.name: sha256(p) for p in libs}
    require(all(row["hashes"][k] == v for k, v in hashes.items()), "T03 library mismatch")
    for name in ("include/bgfx/pbr.h", "include/bgfx/bgfx.h", "include/bgfx/defines.h"):
        hashes[name] = sha256(root / name)
        require(hashes[name] == headers[name], f"T03 header mismatch: {name}")
        if name != "include/bgfx/pbr.h":
            require(sha256(name) == hashes[name], f"live core header differs from T03: {name}")
    info.update(t03_zip=str(archive), t03_sha256=digest, package=record, inputs_sha256=hashes)
    return root / "include", libs, build


def compile_probe(evidence, include, libs):
    obj = evidence / "renderer.o"
    command(BGFX, evidence / "compile.log", "xcrun", "clang++", "-arch", "arm64", "-std=c++20",
            "-fobjc-arc", "-Wall", "-Wextra", "-Werror", "-fno-exceptions", "-fno-rtti",
            "-O2", "-DNDEBUG", "-I", include, "-MMD", "-c", FIXTURE, "-o", obj)
    command(BGFX, evidence / "link.log", *link_args(obj, libs, evidence))
    return evidence / "probe"


def hardware(expected_name):
    # Save only GPU details. The full display profile also contains monitor serials.
    devices = json.loads(output("system_profiler", "-json", "SPDisplaysDataType"))["SPDisplaysDataType"]
    require(len(devices) == 1 and output("sysctl", "-n", "kern.hv_vmm_present") == "0",
            "expected a native Mac with one GPU")
    gpu = devices[0]
    require(gpu["sppci_model"] == expected_name and gpu["sppci_bus"] == "spdisplays_builtin"
            and gpu["spdisplays_vendor"] == "sppci_vendor_Apple" and gpu["spdisplays_mtlgpufamilysupport"],
            "expected built-in Apple GPU with Metal support")
    return dict(model=expected_name, vendor=gpu["spdisplays_vendor"], bus=gpu["sppci_bus"],
                metal=gpu["spdisplays_mtlgpufamilysupport"], os_build=output("sw_vers", "-buildVersion"),
                virtual_machine=False)


def launch(evidence, probe, mode, arguments, logs):
    argv = [str(probe), mode, *arguments]
    out, err = evidence / (mode + ".json"), evidence / (mode + ".stderr")
    log = logs[mode] = dict(argv=argv, stdout=out.name, stderr=err.name)
    with out.open("xb") as stdout, err.open("xb") as stderr:
        proc = subprocess.run(argv, env=ENV, stdout=stdout, stderr=stderr, timeout=45)
    log.update(exit_code=proc.returncode, stdout_sha256=sha256(out), stderr_sha256=sha256(err))
    return json.loads(out.read_bytes()), proc.returncode, err.read_text(errors="replace")


def run(args, evidence, report):
    report.update(metadata())
    report["source_sha256"].update({str(p): sha256(p) for p in
                                    (FIXTURE, FIXTURE.with_suffix(".py"), FIXTURE.parent / "test_renderer_macos.py")})
    include, libs, build = package_inputs(args.t03, args.sha256, report)
    probe = compile_probe(evidence, include, libs)
    report["probe_sha256"] = sha256(probe)
    report["hardware"] = hardware(args.gpu)
    logs = report["logs"] = {}
    inventory, code, _ = launch(evidence, probe, "inventory", [], logs)
    report["inventory"] = inventory
    device = inventory["default"]
    require(code == 0 and inventory["display_online"] is True and inventory["devices"] == [device]
            and device["name"] == args.gpu and type(device["registry_id"]) is int
            and device["registry_id"] > 0, "expected online display and matching physical Metal device")
    plan = dict(adapter=device, package=build, init_fallback=False, cases={
        key: dict(requested=req, fallback=fallback, expected_exit=status, diagnostic=why)
        for key, (req, fallback, status, why) in CASES.items()})
    report["expected"] = plan
    (evidence / "request.json").write_text(json.dumps(plan, indent=2) + "\n")
    report["result"] = "fail"
    arguments = [build["build_id"], build["commit"], args.gpu, str(device["registry_id"])]
    cases = {}
    report["observed"] = {}
    for mode in CASES:
        try:
            cases[mode] = launch(evidence, probe, mode, arguments, logs)
            report["observed"][mode] = cases[mode][0]
        except (ValueError, subprocess.TimeoutExpired) as exc:
            logs[mode]["error"] = str(exc)
    validate(cases, build, device)
    report["result"] = "pass"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--t03", type=Path, required=True, help="accepted ZIP in its original run directory")
    parser.add_argument("--sha256", required=True, help="expected T03 ZIP digest")
    parser.add_argument("--gpu", required=True, help="expected physical Apple GPU name")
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
    report = dict(run_id=args.run_id, utc=datetime.now(timezone.utc).isoformat(), task="M1-T04",
                  test="FRAME-01", command=sys.orig_argv, result="blocked", target="macos-arm64",
                  evidence_level="E3 partial, native selection and swap-chain clear only",
                  release="unqualified", shader_pack=None, seed=None, uncertainty="exact comparisons")
    try:
        run(args, evidence, report)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
            RuntimeError, zipfile.BadZipFile) as exc:
        report["error"] = str(exc)
        print(exc, file=sys.stderr)
    target = evidence / "renderer.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(report["result"], target)
    return int(report["result"] != "pass")


if __name__ == "__main__":
    sys.exit(main())
