"""Capture unmodified Windows examples. Use the example's own screenshot path."""
import ctypes as ct
from ctypes import wintypes as wt
from pathlib import Path
import re
import shutil
import struct
import subprocess
import time
import zlib

from baseline import digest, require, utc, write_json


def preview(src, dst):
    """Lossless RGB preview for viewing. Keep original .tga and hash as primary evidence."""
    data = src.read_bytes()
    width, height, depth, flags = struct.unpack_from("<HHBB", data, 12)
    require(data[:3] == b"\0\0\2" and depth == 32 and len(data) == 18 + 4 * width * height,
            "unexpected TGA layout")
    rows = []
    for y in range(height):
        offset = 18 + 4 * width * (y if flags & 32 else height - 1 - y)
        bgra = data[offset:offset + 4 * width]
        row = bytearray(1 + 3 * width)
        row[1::3], row[2::3], row[3::3] = bgra[2::4], bgra[1::4], bgra[0::4]
        rows.append(row)
    scanlines = b"".join(rows)

    def chunk(name, payload):
        return struct.pack(">I", len(payload)) + name + payload + struct.pack(">I", zlib.crc32(name + payload))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    dst.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                    + chunk(b"IDAT", zlib.compress(scanlines)) + chunk(b"IEND", b""))
    colors = len(set(zip(data[18::64], data[19::64], data[20::64])))
    require(colors >= 8, f"flat frame ({colors} distinct sample colors)")
    return {"width": width, "height": height, "sample_colors": colors, "tga_sha256": digest(src),
            "png_sha256": digest(dst)}


def own_window(process):
    user = ct.WinDLL("user32", use_last_error=True)
    found = []

    @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(hwnd, unused):
        owner = wt.DWORD()
        user.GetWindowThreadProcessId(wt.HWND(hwnd), ct.byref(owner))
        if owner.value == process.pid:
            name = ct.create_unicode_buffer(128)
            user.GetClassNameW(wt.HWND(hwnd), name, len(name))
            if name.value == "bgfx" and user.IsWindowVisible(wt.HWND(hwnd)):
                found.append(wt.HWND(hwnd))
        return True

    user.EnumWindows(visit, 0)
    return found[0] if found else None


def c99_capture(child, cwd, target):
    # helloworld.c ignores argv and does not enter entry::TestRun. Dispatch only to
    # the bgfx window created by our own process. No desktop capture or global input.
    user = ct.WinDLL("user32", use_last_error=True)
    tmp = cwd / "temp"
    tmp.mkdir(exist_ok=True)
    existing = set(tmp.glob("screenshot-*.tga"))
    timeout = time.monotonic() + 35
    # The window exists before the renderer has submitted its first frame.
    # A print event queued during initialization can produce an all-black TGA.
    sent = time.monotonic() - 1
    while time.monotonic() < timeout and child.poll() is None:
        hwnd = own_window(child)
        if hwnd:
            for path in set(tmp.glob("screenshot-*.tga")) - existing:
                if path.stat().st_size >= 18 + 1280 * 720 * 4:
                    if len(set(path.read_bytes()[18::67])) < 4:
                        existing.add(path)
                        continue
                    require(user.PostMessageW(hwnd, 0x10, 0, 0), "WM_CLOSE failed")
                    require(child.wait(timeout=15) == 0, "25-c99 exit")
                    shutil.copyfile(path, target)
                    return
            if time.monotonic() - sent > 3:
                # entry_windows.cpp maps VK_SNAPSHOT on key release to 'graphics screenshot'.
                require(user.PostMessageW(hwnd, 0x101, 0x2c, wt.LPARAM(0xc0000001)), "snapshot failed")
                sent = time.monotonic()
        time.sleep(0.08)
    if child.poll() is None and (hwnd := own_window(child)):
        user.PostMessageW(hwnd, 0x10, 0, 0)
    raise RuntimeError("no C99 screenshot received")


def capture(log, row, name, config, tag=None, device=("10de", "2684")):
    src = log.root / row / "bgfx"
    exe = src / ".build/win64_vs2022/bin" / f"example-{name}{config}.exe"
    cwd = src / "examples/runtime"
    dest = log.ev / "captures" / (tag or row) / name
    dest.mkdir(parents=True)
    image = dest / "frame.tga"
    args = [str(exe)]
    vendor, pci = (f"{int(x, 16):04x}" for x in device)
    if name != "25-c99":
        vendor_flag = {"10de": "--nvidia", "1002": "--amd", "8086": "--intel"}.get(vendor)
        args += ["--d3d12"] + ([vendor_flag] if vendor_flag else [])
        args += ["--fixed-fps", "60", "--screenshot", str(dest / "frame"),
                 "--screenshot-frame", "60"]
    info = {"utc": utc(), "build": row, "exe_sha256": digest(exe), "argv": args, "cwd": str(cwd),
            "renderer_request": "default" if name == "25-c99" else "Direct3D 12",
            "expected_device": [vendor, pci],
            "configuration": config}
    trace = dest / "trace.log"
    start = time.monotonic()
    with trace.open("xb") as stream:
        proc = subprocess.Popen(args, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL)
        try:
            if name == "25-c99":
                c99_capture(proc, cwd, image)
            info["exit_code"] = proc.wait(timeout=75)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
                info["timed_out"] = True
            info["elapsed_s"] = time.monotonic() - start
            write_json(dest / "result.json", info)
    require(info["exit_code"] == 0 and image.exists(), f"{name}: failed exit or missing screenshot")
    info["image"] = preview(image, dest / "frame.png")
    data = trace.read_text(encoding="utf-8", errors="replace")
    caps = re.findall(r"Capabilities \(renderer (.+?), vendor 0x([0-9a-f]+), device 0x([0-9a-f]+)\)", data, re.I)
    info["observed_caps"] = caps
    info["device_evidence"] = "renderer trace" if caps else "unverified, capture only"
    write_json(dest / "result.json", info)
    print(name, info["exit_code"], info["image"]["sample_colors"], caps, flush=True)
    if config == "Debug" or caps:
        require(caps == [("Direct3D 12", vendor, pci)], f"unexpected or unreported selected device: {caps}")
        require("device lost" not in data.lower(), "device lost during sample")
    return info
