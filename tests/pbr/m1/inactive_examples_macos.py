"""M1-T11 Apple M3 Max example replay using the accepted mac01 and mac02 evidence.

Run with a fresh candidate build ID, then the same ID with --stock for
matching pristine captures. Add --verify to either command for offline checks.
LLDB changes only the live Init options. Stock sources and binaries stay intact.
"""

import argparse
from collections import Counter
import ctypes as ct
import hashlib
import itertools
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / ".build/m0/mac02/evidence/M0/captures"
DEBUG_LOGS = {
    "01-cubes": "9ada795f2d6ca84ed5ccf2302fdc664fb7b56a5ab6d95b829de37dc7b8d01067",
    "18-ibl": "8f5639611f576028a56fde1a202eb8643dd37c3b66293c928550a23f52001847",
    "25-c99": "5f290e5c0734601f8b74003d536b7ab1c2bcfb98531eb439532d622d37faf2a9",
}
SOURCES = {
    "01-cubes": ("cubes.cpp", "b59ef6ae62ab285d05e665213f6868f0d20b3ad2be0f4f6cc67fd41aaa499db5"),
    "18-ibl": ("ibl.cpp", "9cb72671debb003dbc33e97d7fc483b410d209341280be7a2bca2fa6a1e7cb80"),
    "25-c99": ("helloworld.c", "2110c4c24effff482f4152dbc91d9450e0b7efeb7ce3e4d0b9bcf117b55dc3bd"),
}
ROUTES = ("ordinary-off", "ordinary-on", "generated-off", "generated-on")
MODES = ("Debug", "Release")
METAL = 5


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_session(data, device):
    require(METAL in data["supported"] and data["requested"] == data["renderer"] == METAL
            and data["fallback"] == 0 and data["vendor"] == 0x106b and data["device"] == device
            and data["init"] == data["shutdown"] == 1 and data["exit"] == 0, f"bad session {data}")


def compare_trace(before, after, numbered_cache=None):
    # Entry and renderer threads can interleave. Keep message content and multiplicity.
    def messages(log):
        return Counter(re.sub(r"^\d{4}-\d\d-\d\d [\d:.+-]+ example-[\w-]+\[\d+:\d+\] ", "", line)
                       for line in log.splitlines() if line)
    old, new = messages(before), messages(after)
    # LLDB also forwards the OS Metal shader cache's nonblocking lock messages.
    cache = {line: new.pop(line) for line in list(new) if re.fullmatch(
        r"flock failed to lock list file \(/var/folders/[^()]+/com.apple.metal/[\d_]+/"
        r"(?:libraries|functions)\.list\): errno = 35", line)}
    # A busy cache can also report the numbered list. Preserve this diagnostic
    # separately so it cannot substitute for either of the baseline messages.
    if numbered_cache is not None:
        for line in list(new):
            match = re.fullmatch(r"flock failed to lock list file \(/var/folders/[^()]+/com.apple.metal/"
                                 r"[\d_]+/((?:libraries|functions)1\.list)\): errno = 35", line)
            if match:
                filename = match.group(1)
                numbered_cache[filename] = numbered_cache.get(filename, 0) + new.pop(line)
    require(old == new, f"trace added {new-old}, removed {old-new}")
    return sum(cache.values())


def check_image(expected, actual):
    require(expected == actual, f"TGA mismatch {expected} vs {actual}")


def c99_capture(process, lldb):
    """Use stock Ctrl-P and Ctrl-Q bindings, only on our live debugger child."""
    cg = ct.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cg.CGEventCreateKeyboardEvent.argtypes = [ct.c_void_p, ct.c_uint16, ct.c_bool]
    cg.CGEventCreateKeyboardEvent.restype = ct.c_void_p
    cg.CGEventSetFlags.argtypes = [ct.c_void_p, ct.c_uint64]
    cg.CGEventSetFlags.restype = None
    cg.CGEventPostToPid.argtypes = [ct.c_int, ct.c_void_p]
    cg.CGEventPostToPid.restype = None
    cf.CFRelease.argtypes = [ct.c_void_p]
    cf.CFRelease.restype = None
    cg.CGPreflightPostEventAccess.restype = ct.c_bool
    require(cg.CGPreflightPostEventAccess(), "targeted key events unavailable")
    pid = process.GetProcessID()
    for key in (35, 12):
        time.sleep(1.3)
        if key == 12:
            require(list(Path("temp").glob("screenshot-*.tga")), "missing C99 capture")
        for down in (True, False):
            event = cg.CGEventCreateKeyboardEvent(None, key, down)
            require(event, "cannot create targeted key event")
            try:
                cg.CGEventSetFlags(event, (1 << 18) | 1)
                require(pid > 0 and process.GetProcessID() == pid
                        and process.GetState() == lldb.eStateRunning, "C99 sample stopped")
                cg.CGEventPostToPid(pid, event)
            finally:
                cf.CFRelease(event)


def strict_launch(exe, args):
    import lldb

    debugger = lldb.SBDebugger.Create()
    debugger.SetAsync(False)
    target = debugger.CreateTarget(str(exe))
    error = lldb.SBError()

    def address(suffix):
        symbol = target.GetModuleAtIndex(0).FindSymbol("_ZN4bgfx" + suffix)
        require(symbol.IsValid(), "missing sample symbol " + suffix)
        return symbol.GetStartAddress()

    # Break at the first instruction, before arm64 x0 can be repurposed.
    init = target.BreakpointCreateBySBAddress(address("4initERKNS_4InitE"))
    shutdown = target.BreakpointCreateBySBAddress(address("8shutdownEv"))
    listener = debugger.GetListener()
    proc = target.Launch(listener, args, None, None, str(Path.cwd() / "stdout.log"),
                         str(Path.cwd() / "trace.log"), os.getcwd(), 0, False, error)

    def read(at, size):
        value = proc.ReadUnsignedFromMemory(at, size, error)
        require(error.Success(), str(error))
        return value

    try:
        require(error.Success() and init.GetHitCount() == 1, f"expected init: {error} {proc}")
        for name, fields in (("Init", {"type": 0, "fallback": 33}),
                             ("Caps", {"rendererType": 0, "vendorId": 16, "deviceId": 18})):
            layout = target.FindFirstType("bgfx::" + name)
            offsets = {f.GetName(): f.GetOffsetInBytes() for f in layout.fields}
            require(fields.items() <= offsets.items(), "unexpected DWARF layout " + name)
        frame = proc.GetSelectedThread().GetFrameAtIndex(0)
        pointer = frame.FindRegister("x0").GetValueAsUnsigned()
        query = address("21getSupportedRenderersEhPNS_12RendererType4EnumE").GetLoadAddress(target)
        result = frame.EvaluateExpression(
            "({int r[11]={};int n=((unsigned char(*)(unsigned char,int*))%#x)(11,r);"
            "unsigned long mask=0;for(int i=0;i<n;++i)mask|=1ul<<r[i];mask;})" % query)
        require(result.GetError().Success(), str(result.GetError()))
        supported = [i for i in range(11) if result.GetValueAsUnsigned() & (1 << i)]
        require(METAL in supported and read(pointer, 4) in (11, METAL)
                and read(pointer + 33, 1) == 1, "unexpected stock Init or missing Metal")
        for offset, data in ((0, METAL.to_bytes(4, "little")), (33, b"\0")):
            require(proc.WriteMemory(pointer + offset, data, error) == len(data)
                    and error.Success(), str(error))
        session = dict(supported=supported, requested=read(pointer, 4), fallback=read(pointer + 33, 1))
        require(session["requested"] == METAL and not session["fallback"], "failed to set strict Metal")
        if not args:
            debugger.SetAsync(True)
            require(proc.Continue().Success(), "C99 continue failed")
            while proc.GetState() == lldb.eStateStopped:
                require(listener.WaitForEvent(2, lldb.SBEvent()), "no C99 continue event")
            c99_capture(proc, lldb)
            while proc.GetState() == lldb.eStateRunning:
                listener.WaitForEvent(1, lldb.SBEvent())
            debugger.SetAsync(False)
        else:
            require(proc.Continue().Success(), "continue failed")
        require(shutdown.GetHitCount() == 1, f"missing shutdown {proc} {proc.GetSelectedThread()}")
        caps = address("6g_capsE").GetLoadAddress(target)
        session.update(renderer=read(caps, 4), vendor=read(caps + 16, 2), device=read(caps + 18, 2))
        require(proc.Continue().Success() and proc.GetState() == lldb.eStateExited, "sample failed")
        session.update(init=init.GetHitCount(), shutdown=shutdown.GetHitCount(), exit=proc.GetExitStatus())
        return session
    finally:
        if proc.IsValid() and proc.GetState() != lldb.eStateExited:
            proc.Kill()
        lldb.SBDebugger.Destroy(debugger)


def executable(tree, mode, name):
    app = tree / ".build/osx-arm64/bin" / f"example-{name}.app"
    return app / "Contents/MacOS" / f"example-{name}{mode}"


def arguments(name):
    return [] if name == "25-c99" else [
        "--mtl", "--fixed-fps", "60", "--screenshot", "frame", "--screenshot-frame", "30"]


def capture(tree, dest, mode, name):
    sys.path.insert(0, str(ROOT / "tests/pbr/m0"))
    from examples import preview
    dest.mkdir(parents=True)
    (dest / "temp").mkdir()
    folders = [] if name == "25-c99" else ["meshes", "textures", "shaders", "font", "images"]
    for folder in folders:
        (dest / folder).symlink_to(tree / "examples/runtime" / folder, target_is_directory=True)
    try:
        env = {k: os.environ[k] for k in ("HOME", "TMPDIR", "PATH", "DEVELOPER_DIR") if k in os.environ}
        env["PYTHONPATH"] = subprocess.check_output(["xcrun", "lldb", "-P"], text=True).strip()
        cmd = ["/usr/bin/python3", "-B", str(Path(__file__).resolve()), tree.parents[1].name,
               "--sample", tree.parent.name, mode, name]
        with (dest / "debugger.log").open("xb") as log:
            subprocess.run(cmd, cwd=dest, env=env, check=True, timeout=45, stdout=log, stderr=log)
        preview(image_path(dest, name), dest / "frame.png")
    finally:
        for folder in folders:
            (dest / folder).unlink()


def image_path(dest, name):
    if name != "25-c99":
        return dest / "frame.tga"
    path, = (dest / "temp").glob("screenshot-*.tga")
    return path


# The pinned stock UI prints stats->gpuMemoryUsed at example-glue.cpp:550.
# Reviewed 8x13 unit-digit cells observed in these macOS captures. Keep the
# tens digit, label, units, all other text and the entire scene byte-exact.
GLYPHS = {
    "9d6d00e2c1e5add1cda3f5d97431101789c69650ab459af8080aff851b248605": 1,
    "0c05df2136df3718bd262b0d5cd71db7bfddb8d65bb38682ed50f9349445d7a4": 2,
    "56e521ed88cc1b58e1ac2559f407e303b3b4f1ffce03332c8b14c17896b9d1f4": 4,
    "d27de85775c352a0a16d3d68c6c3c594a890551298b269f7a8e9c00ce4e94a99": 5,
    "23c25b9ed93a9785281d3875cef49f63df1b9e65ec7f25aed772cd8ce6bc8b88": 6,
    "eecc07a4b5c3ff8edaaed03cc24dd0656fba95bbff2c683c959e915870d8cf80": 9,
}


def counter(frame, name):
    if name == "25-c99":
        return None
    offsets = (18 + 4 * (1280 * y + 94) for y in range(239, 252))
    glyph = b"".join(frame[i:i+32] for i in offsets)
    code = hashlib.sha256(glyph).hexdigest()
    require(code in GLYPHS, f"unrecognized GPU memory glyph {code}")
    return (40 if name == "01-cubes" else 80) + GLYPHS[code]


def compare_pairs(out):
    pairs = {}
    for label, (route, mode) in STOCK.items():
        for name in DEBUG_LOGS:
            stock = out / "stock" / label / name
            before = image_path(stock, name).read_bytes()
            for feature in ("off", "on"):
                key = f"{route}-{feature}/{mode}/{name}"
                dest = out / key
                after = image_path(dest, name).read_bytes()
                # Both images already match M0 outside this cell. Retain raw
                # frames and list every changed pixel in display coordinates.
                changes = []
                for y in range(239, 252):
                    for x in range(94, 102):
                        i = 18 + 4*(1280*y + x)
                        if before[i:i+4] != after[i:i+4]:
                            changes.append([x, y])
                pairs[key] = dict(stock=label, stock_mib=counter(before, name),
                                  candidate_mib=counter(after, name), changed_pixels=changes,
                                  identical=before == after)
    return pairs


def verify(tree, dest, mode, name, device):
    exe = executable(tree, mode, name)
    filename, expected = SOURCES[name]
    source = tree / "examples" / name / filename
    require(digest(source) == expected, "sample source changed")
    record = json.loads((dest / "session.json").read_text())
    require(digest(exe) == record["binary"] and record["args"] == arguments(name), "different sample")
    check_session(record, device)
    log = BASE / ("dbg" if mode == "Debug" else "ref") / name / "trace.log"
    require(digest(log) == DEBUG_LOGS[name] if mode == "Debug" else not log.read_bytes(), "M0 trace")
    numbered = {}
    cache = compare_trace(log.read_text(), (dest / "trace.log").read_text() + (dest / "stdout.log").read_text(),
                          numbered)
    if numbered:
        record["additional_metal_cache_warnings"] = numbered
    comparison = BASE / "comparison.json"
    require(digest(comparison) == "b949faf29fab6ddded0e7374ff8e6e5d292f3921dccc3019470bf5b0b334cc63",
            "unexpected M0 comparison")
    ref = json.loads(comparison.read_text())["samples"][name]
    baseline = image_path(BASE / "dbg" / name, name)
    check_image(ref["tga_sha256"], digest(baseline))
    actual = image_path(dest, name)
    expected, pixels = baseline.read_bytes(), bytearray(actual.read_bytes())
    require(len(pixels) == len(expected), "wrong capture size")
    changed = 0
    if name != "25-c99":
        # Only the decimal digits of the live GPU memory counter in the stock UI.
        counter(pixels, name)
        for y in range(239, 252):
            for x in range(94, 102):
                i = 18 + 4 * (1280 * y + x)
                changed += pixels[i:i+4] != expected[i:i+4]
                pixels[i:i+4] = expected[i:i+4]
    check_image(ref["tga_sha256"], hashlib.sha256(pixels).hexdigest())
    image = dict(tga_sha256=digest(actual), png_sha256=digest(dest / "frame.png"),
                 m0_tga_sha256=ref["tga_sha256"], changed_pixels=changed,
                 changed_outside_counter=0)
    return dict(record, source_sha256=digest(source), trace_sha256=digest(dest / "trace.log"),
                reference_trace=digest(log), changed_messages=0, metal_cache_warnings=cache, image=image)


STOCK = {"dbg": ("ordinary", "Debug"), "ref": ("ordinary", "Release"),
         "adbg": ("generated", "Debug"), "amg": ("generated", "Release")}


def stock_examples(out, verify_only):
    from stock_macos import MATRIX_SHA256
    base = ROOT / ".build/m0/mac01"
    matrix = base / "evidence/M0/build-matrix.json"
    require(digest(matrix) == MATRIX_SHA256, "unexpected M0 build matrix")
    rows = json.loads(matrix.read_text())["rows"]
    report = {}
    for label, (route, mode) in STOCK.items():
        tree = base / label / "bgfx"
        for name in DEBUG_LOGS:
            dest = out / "stock" / label / name
            print(dest.relative_to(out), flush=True)
            exe = executable(tree, mode, name)
            artifact = str(exe.relative_to(tree / ".build/osx-arm64/bin"))
            require(digest(exe) == rows[label]["artifacts"][artifact]["sha256"], "wrong M0 binary")
            if not verify_only:
                capture(tree, dest, mode, name)
            report[f"{label}/{name}"] = verify(tree, dest, mode, name, 1009)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--sample", nargs=3, help=argparse.SUPPRESS)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--stock", action="store_true")
    args = parser.parse_args()
    require(re.fullmatch(r"[a-zA-Z0-9_-]+", args.run), "invalid run")
    run = ROOT / ".build/m1" / args.run
    out = run / "evidence/M1/examples"
    require(platform.system() == "Darwin" and platform.machine() == "arm64", "requires Apple Silicon")
    if args.sample:
        route, mode, name = args.sample
        if args.run == "mac01" and route in STOCK:
            run = ROOT / ".build/m0/mac01"
        else:
            require(route in ROUTES, "unexpected route")
        require(mode in MODES and name in DEBUG_LOGS, "unexpected sample")
        exe = executable(run / route / "bgfx", mode, name)
        require(subprocess.check_output(["lipo", "-archs", exe], text=True).strip() == "arm64", "architecture")
        binary = digest(exe)
        require(not any(Path(filename).exists() for filename in
                        ("session.json", "stdout.log", "trace.log", "frame.tga")), "existing output")
        session = strict_launch(exe, arguments(name))
        session.update(binary=binary, args=arguments(name))
        with Path("session.json").open("x") as stream:
            json.dump(session, stream, indent=2)
        return
    if not args.verify and not args.stock:
        from renderer_macos import hardware
        out.mkdir(parents=True)
        hardware("Apple M3 Max")
        core = ct.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        require(core.CGDisplayIsOnline(core.CGMainDisplayID()), "no online display")
        swift = BASE / "device.swift"
        require(digest(swift) == "9399f2ce8382aade4739d9d98035a6552e8eb37e67d767eeaa1c350d6393a4e2",
                "unexpected M0 adapter probe")
        (out / "device.json").write_bytes(subprocess.check_output(["xcrun", "swift", swift]))
    inventory = json.loads((out / "device.json").read_text())
    require(inventory["registry_ids"] == [inventory["default_registry_id"]]
            and inventory["default"] == "Apple M3 Max" and inventory["family"] == 1009, "adapter mismatch")
    report = dict(device=inventory, samples={})
    for route, mode, name in itertools.product(ROUTES, MODES, DEBUG_LOGS):
        tree = run / route / "bgfx"
        dest = out / route / mode / name
        key = dest.relative_to(out).as_posix()
        print(key, flush=True)
        if not args.verify and not args.stock:
            capture(tree, dest, mode, name)
        report["samples"][key] = verify(tree, dest, mode, name, inventory["family"])
    path = out / "report.json"
    if args.stock:
        require(report == json.loads(path.read_text()), "candidate evidence mismatch")
        stock = stock_examples(out, args.verify)
        for label, (route, mode) in STOCK.items():
            for name in DEBUG_LOGS:
                warnings = stock[f"{label}/{name}"]["metal_cache_warnings"]
                for feature in ("off", "on"):
                    key = f"{route}-{feature}/{mode}/{name}"
                    require(report["samples"][key]["metal_cache_warnings"] == warnings,
                            f"Metal cache warnings differ for {key}")
        report = stock
        path = out / "stock.json"
    if args.verify:
        require(report == json.loads(path.read_text()), "example evidence mismatch")
    else:
        with path.open("x") as stream:
            json.dump(report, stream, indent=2, sort_keys=True)

    if args.stock:
        pairs = compare_pairs(out)
        path = out / "pairs.json"
        if args.verify:
            require(pairs == json.loads(path.read_text()), "different paired captures")
        else:
            with path.open("x") as stream:
                json.dump(pairs, stream, indent=2, sort_keys=True)


if __name__ == "__main__":
    main()
