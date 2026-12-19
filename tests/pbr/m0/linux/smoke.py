"""Capture unmodified Linux examples on X11. Use the Mesa CPU ICD unless a GPU is requested."""
from __future__ import annotations

import argparse
from pathlib import Path
import platform
import re
import secrets
import shutil
import struct
import subprocess
import time

from build import HERE, Log, environment, file_id, paths, require, run_dir, utc, write_json


def window_capture(log, label, executable, cwd, capture, helper, env):
    # This example has its own main loop and ignores --screenshot. Override
    # argv[0] only to give its X11 window an unambiguous WM_NAME.
    title = "m0-c99-" + secrets.token_hex(12)
    start = time.perf_counter()
    record = {"executable": str(executable), "argv": [title], "cwd": str(cwd), "utc": utc()}
    with (log.logs / (label + ".log")).open("xb") as stream:
        with subprocess.Popen([title], executable=executable, cwd=cwd, env=env,
                              stdout=stream, stderr=subprocess.STDOUT) as process:
            try:
                log.call(label + "-capture", [helper, title, capture], cwd, env=env, timeout=60)
                process.wait(timeout=20)
            finally:
                if process.poll() is None:
                    record["forced_stop"] = True
                    process.kill()
                    process.wait()
                record["exit_code"] = process.returncode
                record["elapsed_s"] = round(time.perf_counter() - start, 4)
                write_json(log.logs / (label + ".json"), record)
    require(record["exit_code"] == 0 and not record.get("forced_stop"), "C99 shutdown failed")


def inspect_tga(file):
    data = file.read_bytes()
    require(len(data) >= 18 and data[:3] == b"\0\0\2", "expected an uncompressed truecolor TGA")
    w, h, bpp = struct.unpack_from("<HHB", data, 12)
    require((w, h) == (1280, 720) and bpp in (24, 32), "unexpected capture dimensions or format")
    stride = bpp // 8
    require(len(data) == 18 + w * h * stride, "incomplete capture")
    colors = {data[i:i + 3] for i in range(18, len(data), stride * 3)}
    require(len(colors) >= 8, "blank or near-constant screenshot")
    return dict(file_id(file), width=w, height=h, bits=bpp, sampled_rgb_count=len(colors))


def compare(captures):
    """Report RGB differences in top-left coordinates without accepting any reference images."""
    result = {}
    for example in ("01-cubes", "25-c99", "18-ibl"):
        targets = [captures / row / (example + ".tga") for row in ("ordinary", "amalgamated")]
        if not all(p.is_file() for p in targets):
            return
        a, b = (file.read_bytes() for file in targets)
        require(a[:18] == b[:18] and len(a) == len(b), "capture format mismatch")
        w, h, bits, flags = struct.unpack_from("<HHBB", a, 12)
        count, bounds = 0, [w, h, 0, 0]
        for index, offset in enumerate(range(18, len(a), bits // 8)):
            if a[offset:offset + 3] != b[offset:offset + 3]:
                y, x = divmod(index, w)
                if not flags & 32:
                    y = h - 1 - y
                bounds = [min(bounds[0], x), min(bounds[1], y), max(bounds[2], x), max(bounds[3], y)]
                count += 1
        result[example] = {"identical": a == b, "changed_rgb_pixels": count, "pixels": w * h,
                           "top_left_xyxy_inclusive": bounds if count else None}
    write_json(captures / "comparison.json", result)


def enumerate_adapter(log, scratch, row, env, adapter):
    info = scratch / "sdk/usr/bin/vulkaninfo"
    if not info.is_file():
        info = shutil.which("vulkaninfo", path=env["PATH"])
    require(info, "vulkaninfo is required")
    label = row + "-devices"
    log.call(label, [info, "--summary"], scratch, env=env, timeout=60)
    return select_device((log.logs / (label + ".log")).read_text(errors="replace"), adapter)


def select_device(summary, adapter):
    devices = re.split(r"^GPU\d+:\s*$", summary, flags=re.MULTILINE)[1:]
    candidates = []
    for device in devices:
        values = dict(re.findall(r"^\s*(\w+)\s*=\s*(.+)$", device, re.MULTILINE))
        vendor, gpu = (int(values[key], 0) for key in ("vendorID", "deviceID"))
        if adapter:
            if values["deviceType"] not in ("PHYSICAL_DEVICE_TYPE_DISCRETE_GPU",
                                            "PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU"):
                continue
            if (vendor, gpu) != adapter:
                continue
        elif values["deviceType"] != "PHYSICAL_DEVICE_TYPE_CPU" or "llvmpipe" not in values["deviceName"]:
            continue
        candidates.append(values)
    require(len(candidates) == 1, "expected one matching Vulkan adapter")
    return candidates[0]


def verify_backend(trace, device):
    """Use the stock Debug caps dump, including for the C99 auto-selection path."""
    expected = (int(device["vendorID"], 0) & 0xffff, int(device["deviceID"], 0) & 0xffff)
    selected = re.findall(r"Capabilities \(renderer ([^,]+), vendor 0x(\w+), device 0x(\w+)\)", trace)
    require(len(selected) == 1, "missing or repeated bgfx renderer capabilities")
    name, vendor, gpu = selected[0]
    require(name == "Vulkan" and (int(vendor, 16), int(gpu, 16)) == expected,
            f"unexpected renderer, fallback or adapter {selected}")
    physical = re.findall(r"Using physical device \d+: (.+)", trace)
    require(physical == [device["deviceName"]], f"unexpected physical device {physical}")
    require("Shutdown complete." in trace and "BGFX FATAL" not in trace
            and "VK_ERROR_DEVICE_LOST" not in trace, "device loss or unclean bgfx shutdown")
    return dict(renderer=name, caps_vendor=vendor, caps_device=gpu, physical=physical[0])


def run(run_id, row, adapter=None):
    root = run_dir(run_id)
    scratch = Path((root / "scratch.txt").read_text().strip()).resolve()
    require(scratch.parent == Path("/var/tmp") and scratch.name.startswith("bgfx-m0-linux."),
            "unknown scratch directory")
    log = Log(root)
    source, out, suffix = paths(scratch, row)
    runtime = source / "examples/runtime"
    env = environment(scratch)
    require(env.get("DISPLAY"), "an X11 display is required")
    debug = suffix == "Debug"
    if adapter:
        require(debug and all(0 < n < 0xffff for n in adapter), "use Debug and nonzero PCI IDs")
        require("microsoft" not in platform.release().lower(), "native Linux hardware required")
    else:
        driver = Path("/usr/share/vulkan/icd.d/lvp_icd.x86_64.json")
        require(driver.is_file(), "Mesa CPU Vulkan ICD required")
        for key in ("VK_DRIVER_FILES", "VK_ADD_DRIVER_FILES"):
            env.pop(key, None)
        env.update(VK_ICD_FILENAMES=str(driver), LP_NUM_THREADS="3")
    device = enumerate_adapter(log, scratch, row, env, adapter)
    env["VK_LOADER_DEBUG"] = "all"
    helper = out / "c99-window"
    dest = log.ev / "captures" / row
    dest.mkdir(parents=True)
    log.call(row + "-x11-helper", ["gcc", "-std=c99", "-pedantic-errors", "-Wall", "-Wextra",
             HERE / "c99-window.c", "-lX11", "-o", helper], out, env=env)
    report = {"evidence": "stock hardware observation" if adapter else "E2", "status": "pending",
              "row": row, "software_only": not adapter, "physical_device": device,
              "strict_native": False, "stock_fallback_enabled": True, "requested_pci": adapter,
              "environment": {k: env.get(k) for k in ("VK_ICD_FILENAMES", "VK_DRIVER_FILES",
                              "VK_ADD_DRIVER_FILES", "VK_LOADER_DEBUG", "LP_NUM_THREADS")},
              "examples": {}}
    if not adapter:
        report["driver"] = dict(file_id(driver), manifest=str(driver))
    for name in ("01-cubes", "25-c99", "18-ibl"):
        label = row + "-" + name
        executable = out / f"example-{name}{suffix}"
        capture = dest / (name + ".tga")
        if name == "25-c99":
            window_capture(log, label, executable, runtime, capture, helper, env)
        else:
            if debug:
                executable = out / "examplesDebug"
            options = ["--vk"] if adapter else ["--vk", "--sw"]
            options += ["--screenshot", capture.with_suffix(""), "--screenshot-frame", "30",
                        "--fixed-fps", "60"]
            if debug:
                options.append(name)
            log.call(label, [executable, *options], runtime, env=env, timeout=90)
        trace = (log.logs / (label + ".log")).read_text(errors="replace")
        require("vkCreateDevice" in trace, "Vulkan device creation trace absent")
        if not adapter:
            require("libvulkan_lvp.so" in trace, "missing CPU Vulkan trace")
        report["examples"][name] = {
            "executable": file_id(executable), "capture": inspect_tga(capture), "exit": 0,
            "observed": verify_backend(trace, device) if debug else "Loader trace only, CPU ICD",
            "capture_method": "XGetImage, WM_DELETE_WINDOW" if name == "25-c99" else "bgfx requestScreenShot",
        }
        write_json(dest / "report.json", report)
    report["status"] = "pass"
    write_json(dest / "report.json", report)
    if row == "amalgamated":
        compare(dest.parent)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("row", choices=("ordinary", "amalgamated", "clang", "clang-compat"))
    parser.add_argument("--adapter", nargs=2, metavar=("VENDOR_HEX", "DEVICE_HEX"),
                        type=lambda value: int(value, 16), help="native Debug stock observations only")
    args = parser.parse_args()
    run(args.run, args.row, tuple(args.adapter) if args.adapter else None)
