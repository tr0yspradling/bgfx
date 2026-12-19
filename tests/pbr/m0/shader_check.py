"""Compile the original 01-cubes pair with this run's shaderc. No runtime-cache lookup."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
import os
import shutil
import struct
import subprocess
import time

from baseline import PINS, digest, file_id, require, utc, write_json


def profile(data, target, stage):
    """Identify the real program stage in this pinned pair, beyond the bgfx header."""
    require(stage in ("vs", "fs") and len(data) >= 26 and data[:4] == stage.upper().encode() + b"H\x0e",
            "expected shaderc v14 cube stage")
    pos = 22
    for _ in range(int.from_bytes(data[20:22], "little")):
        require(pos < len(data), "truncated uniform")
        pos += 12 + data[pos]
    size = int.from_bytes(data[pos:pos+4], "little")
    blob = data[pos+4:pos+4+size]
    require(len(blob) == size and size >= 20, "truncated shader code")
    if target == "dxil":
        require(blob[:4] == b"DXBC" and size >= 36, "expected DX container")
        length, count = struct.unpack_from("<II", blob, 24)
        require(size == length and 32 + 4 * count <= size, "invalid part table")
        parts = []
        for (offset,) in struct.iter_unpack("<I", blob[32:32+4*count]):
            require(32 + count * 4 <= offset <= size - 8, "invalid part offset")
            if blob[offset:offset+4] == b"DXIL":
                n = int.from_bytes(blob[offset+4:offset+8], "little")
                require(n >= 24 and offset + 8 + n <= size, "invalid program length")
                parts.append(blob[offset+8:offset+8+n])
        require(len(parts) == 1 and parts[0][8:12] == b"DXIL", "expected one DXIL program")
        version, words = struct.unpack_from("<II", parts[0])
        require(version == (0x10060 if stage == "vs" else 0x60) and 4 * words == len(parts[0]),
                "unexpected DXIL stage or shader model")
        return "vs_6_0" if stage == "vs" else "ps_6_0"
    require(target == "spirv" and size % 4 == 0, "invalid SPIR-V size")
    words = struct.unpack(f"<{size // 4}I", blob)
    require(words[:2] == (0x07230203, 0x10000), "expected SPIR-V 1.0")
    pos, entry = 5, []
    while pos < len(words):
        n, opcode = divmod(words[pos], 65536)
        require(n and pos + n <= len(words), "invalid SPIR-V instruction")
        if opcode == 15:  # OpEntryPoint
            require(n >= 4, "truncated entry point")
            entry.append(words[pos + 1])
        pos += n
    require(entry == [0 if stage == "vs" else 4], "wrong SPIR-V execution model")
    return "SPIR-V 1.0 " + ("vertex" if stage == "vs" else "fragment")


def compiler_modules(child):
    """Observe compiler DLLs while our own short-lived Windows shader build is running."""
    psapi = ct.WinDLL("psapi")
    modules = (wt.HMODULE * 512)()
    needed = wt.DWORD()
    path = ct.create_unicode_buffer(32768)
    process = wt.HANDLE(int(child._handle))
    seen = set()
    loaded = {}
    while child.poll() is None:
        if psapi.EnumProcessModules(process, modules, ct.sizeof(modules), ct.byref(needed)):
            for ptr in modules[:needed.value // ct.sizeof(wt.HMODULE)]:
                if ptr not in seen and psapi.GetModuleFileNameExW(process, wt.HMODULE(ptr), path, len(path)):
                    seen.add(ptr)
                    name = os.path.basename(path.value).lower()
                    if name in ("dxcompiler.dll", "dxil.dll"):
                        loaded[name] = path.value
        time.sleep(0.001)
    return loaded


def compile_pair(log, row):
    src = log.root / row / "bgfx"
    label = f"shaders-{row}"
    dest = log.ev / "shader-smoke" / row
    stage = log.root / f"compiler-{row}"
    stage.mkdir()
    tool = stage / "shadercRelease.exe"
    original = src / ".build/win64_vs2022/bin" / tool.name
    shutil.copyfile(original, tool)
    require(digest(tool) == digest(original), "compiler copy differs")
    for dll in ("dxcompiler.dll", "dxil.dll"):
        shutil.copyfile(src / "tools/bin/windows" / dll, stage / dll)
    log.call(label + "-version", [tool, "--version"], stage)
    version = (log.logs / (label + "-version.log")).read_text().strip()
    require("version 1.19.178" in version, "wrong shaderc version")
    manifest = {"source": PINS["bgfx"], "version": version, "stage": str(stage),
                "tools": {p.name: file_id(p) for p in stage.iterdir()}, "shaders": {}}
    for folder, flags in [("dxil", ["--platform", "windows", "-p", "s_6_0", "-O", "3"]),
                          ("spirv", ["--platform", "linux", "-p", "spirv"])]:
        (dest / folder).mkdir(parents=True)
        for prefix, kind in [("vs", "vertex"), ("fs", "fragment")]:
            shader = f"examples/01-cubes/{prefix}_cubes.sc"
            out = dest / folder / f"{prefix}_cubes.bin"
            varying = "examples/01-cubes/varying.def.sc"
            argv = [str(tool), "-f", shader, "-o", str(out), "--type", kind, *flags,
                    "-i", "src", "--varyingdef", varying, "--depends", "--disasm"]
            item = {"argv": argv, "cwd": str(src), "utc": utc()}
            start = time.perf_counter()
            with (out.parent / (prefix + ".log")).open("xb") as stream:
                with subprocess.Popen(argv, cwd=src, stdout=stream, stderr=subprocess.STDOUT) as child:
                    loaded = compiler_modules(child) if folder == "dxil" else {}
                    item["exit_code"] = child.wait(timeout=90)
            item["elapsed_s"] = time.perf_counter() - start
            item["loaded"] = loaded
            write_json(out.with_suffix(".json"), item)
            require(item["exit_code"] == 0, f"{shader} failed, see {out.parent}")
            for name, path in loaded.items():
                require(os.path.samefile(path, stage / name), f"other compiler DLL selected: {path}")
            if folder == "dxil":
                require("dxcompiler.dll" in loaded, "DXC module not observed during compilation")
            payload = out.read_bytes()
            item["profile"] = profile(payload, folder, prefix)
            deps = (out.parent / (out.name + ".d")).read_text(encoding="utf-8")
            inputs = {shader, varying}
            for line in deps.splitlines()[1:]:
                path = line.strip().rstrip("\\").strip()
                if path:
                    inputs.add((src / path).resolve().relative_to(src).as_posix())
            item.update({"inputs": {f: digest(src / f) for f in sorted(inputs)}, **file_id(out)})
            manifest["shaders"][out.relative_to(dest).as_posix()] = item
            print(folder, kind, item["sha256"], sorted(loaded), flush=True)
    write_json(dest / "manifest.json", manifest)
