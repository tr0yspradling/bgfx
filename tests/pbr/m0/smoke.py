"""Build the portable external C++ consumer against an isolated public-only SDK."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil

from baseline import HERE, Log, digest, file_id, output, require, write_json
from shader_check import profile


def stage(src, libdir, folder, config, dependency_libs=None):
    folder.mkdir(parents=True)
    for name in ("main.cpp", "CMakeLists.txt"):
        shutil.copyfile(HERE / "consumer" / name, folder / name)
    inputs = {}
    for key, dep in (("BGFX", src), ("BX", src.parent / "bx")):
        dest = folder / "sdk" / key.lower() / "include"
        shutil.copytree(dep / "include", dest)
        inputs[key + "_INCLUDE_DIR"] = dest
    for name in ("bgfx", "bimg", "bx"):
        filename = (name + config + ".lib" if os.name == "nt" else "lib" + name + config + ".a")
        path = folder / "sdk" / filename
        original = (libdir if name == "bgfx" or not dependency_libs else dependency_libs) / filename
        shutil.copyfile(original, path)
        require(digest(path) == digest(original), "mismatched staged library")
        inputs[name.upper() + "_LIBRARY"] = path
    return inputs


def windows_symbols(data, library):
    # $rtcName and $rtcVarDesc in Debug are data, never additional functions.
    entries = re.findall(r"^\s*[0-9a-f]+:[0-9a-f]+\s+\?(init|frame|shutdown)@bgfx@@"
                         r"[^\s$]+\s+[0-9a-f]+\s+f\s+(?:i\s+)?(\S+)", data, re.M | re.I)
    require(all(origin in (library + ":bgfx.obj", library + ":amalgamated.obj")
                for _, origin in entries), f"core defined outside requested library: {entries}")
    return [name for name, _ in entries]


def audit(build, log_path):
    link_map = build / "m0-consumer.map"
    data = link_map.read_text(encoding="utf-8", errors="replace")
    sdk = build.parent / "sdk"
    libraries = {name: next(sdk.glob(name + "*.lib" if os.name == "nt" else "lib" + name + "*.a"))
                 for name in ("bgfx", "bimg", "bx")}
    if os.name == "nt":
        headers = json.loads((build / "headers.json").read_text(encoding="utf-8-sig"))["Data"]["Includes"]
        symbols = windows_symbols(data, libraries["bgfx"].stem)
        for lib in libraries.values():
            require(re.search(r"\s" + re.escape(lib.stem) + r":\S+\.obj\s*$", data, re.M), f"missing {lib}")
    else:
        trace = log_path.read_text(encoding="utf-8", errors="replace")
        headers = re.findall(r"^\.+ (.+)$", trace, re.M)
        nm = output("nm", "-C", "--defined-only", build / "m0-consumer")
        symbols = re.findall(r"^[0-9a-f]+ T bgfx::(init|frame|shutdown)\([^()]*\)$", nm, re.M)
        loaded = [(build / p).resolve() for p in re.findall(r"^LOAD (.*\.a)$", data, re.M)]
        for lib in libraries.values():
            require(loaded.count(lib) == 1, f"missing or duplicate archive {lib}")
    require(sorted(symbols) == ["frame", "init", "shutdown"], f"unexpected definitions: {symbols}")
    headers = [Path(h).resolve() for h in headers]
    public = sdk / "bgfx/include/bgfx/bgfx.h"
    require(public in headers, "consumer did not include the staged public header")
    require(all("/examples/" not in h.as_posix() and "/bgfx/src/" not in h.as_posix() for h in headers),
            "private or example headers in consumer")
    return {"public_header": str(public), "header_count": len(headers),
            "definitions": sorted(symbols), "link_map": digest(link_map),
            "libraries": {lib.name: file_id(lib) for lib in libraries.values()}}


def check_cycles(lines, interval):
    samples = []
    for line in lines:
        if line.startswith("cycles="):
            samples.append({k: int(v) for k, v in (item.split("=") for item in line.split())})
    require([s["cycles"] for s in samples] == [i * interval for i in range(11)], "incomplete resource run")
    require(all(s["live_indices"] == samples[0]["initial_indices"] for s in samples), "handle growth")
    return samples


def exercise(log, name, source, libs, shaders, config, standard, device, cycles=False, dependency_libs=None,
             diagnose=False):
    target = log.ev / "consumer" / name
    home = log.root / "standalone" / name
    inputs = stage(source, libs, home, config, dependency_libs)
    build = home / "build"
    target.mkdir(parents=True)
    binary = build / ("m0-consumer.exe" if os.name == "nt" else "m0-consumer")
    generator = "Ninja" if os.name == "nt" else "Unix Makefiles"
    flags = [f"-D{k}={v}" for k, v in inputs.items()]
    prefix = "consumer-" + name
    log.call(prefix + "-configure", ["cmake", "-S", ".", "-B", "build", "-G", generator,
                                    "-DFETCHCONTENT_FULLY_DISCONNECTED=ON", f"-DCMAKE_BUILD_TYPE={config}",
                                    f"-DCMAKE_CXX_STANDARD={standard}", *flags], home)
    log.call(prefix + "-build", ["cmake", "--build", "build", "--verbose"], home)
    facts = audit(build, log.logs / (prefix + "-build.log"))
    for path in ("inputs.txt", "m0-consumer.map", "headers.json" if os.name == "nt" else "CMakeCache.txt"):
        shutil.copyfile(build / path, target / path)
    facts.update({"consumer": file_id(binary), "standard_requested": standard, "config": config,
                  "controls": {}, "shaders": {}})
    vs, fs = [shaders / f"{kind}_cubes.bin" for kind in ("vs", "fs")]
    for control, pair in (("missing", (vs, target / "absent.bin")), ("swapped", (fs, vs))):
        cwd = target / control
        cwd.mkdir()
        args = [binary, *pair, *device]
        result = log.call(f"{prefix}-{control}", args, cwd, expected=(3,), timeout=30)
        require(not list(cwd.iterdir()), f"unexpected output in {control} control")
        facts["controls"][control] = result["exit_code"]
    cwd = target / "draw"
    cwd.mkdir()
    for path in (vs, fs):
        shutil.copyfile(path, cwd / path.name)
    flags = ["--cycles"] if cycles else []
    result = log.call(prefix + "-run", [binary, vs.name, fs.name, *device, *flags], cwd, timeout=120)
    for kind, expected in [("vs", vs), ("fs", fs)]:
        actual = cwd / ("loaded-" + kind + ".bin")
        require(actual.read_bytes() == expected.read_bytes(), f"{kind}: input bytes changed")
        profile(actual.read_bytes(), "dxil" if os.name == "nt" else "spirv", kind)
        facts["shaders"][kind] = digest(actual)
    facts["captures"] = {p: file_id(cwd / p) for p in ("before.tga", "after.tga")}
    facts["elapsed_s"] = result["elapsed_s"]
    facts["device_request"] = device
    facts["observations"] = (log.logs / (prefix + "-run.log")).read_text(encoding="utf-8", errors="replace").splitlines()
    require("verified_captures=2 shutdown=clean" in facts["observations"], "missing shutdown marker")
    if cycles:
        facts["index_buffer_lifetime"] = check_cycles(facts["observations"], 100)
    if diagnose:
        for mode in ("churn", "reuse"):
            cwd = target / mode
            cwd.mkdir()
            label = prefix + "-" + mode
            log.call(label, [binary, vs, fs, *device, "--" + mode], cwd, timeout=300)
            lines = (log.logs / (label + ".log")).read_text(encoding="utf-8", errors="replace").splitlines()
            require("verified_captures=2 shutdown=clean" in lines, "incomplete lifetime diagnostic")
            facts[mode] = {"warmup_frames": 1000, "frames_per_buffer": 1000 if mode == "reuse" else 1,
                           "samples": check_cycles(lines, 1000)}
    write_json(target / "result.json", facts)
    print(name, "verified both shader byte streams, captures and shutdown", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("run", "source", "libs", "shaders"):
        parser.add_argument("--" + flag, type=Path, required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--dependency-libs", type=Path, help="separate bimg and bx library directory for direct builds")
    parser.add_argument("--device", nargs=2, help="expected native vendor/device in hex")
    parser.add_argument("--software", action="store_true", help="Linux llvmpipe validation only")
    parser.add_argument("--cycles", action="store_true", help="run 1000 create, submit and destroy cycles")
    parser.add_argument("--diagnose", action="store_true", help="compare 10000 frames with and without index churn")
    parser.add_argument("--standard", type=int, choices=(20, 23), default=20)
    parser.add_argument("--config", choices=("Debug", "Release"), default="Release")
    args = parser.parse_args()
    require(re.fullmatch("[A-Za-z0-9_-]+", args.name), "unsafe test name")
    require(bool(args.software) != bool(args.device), "select one native device or --software")
    exercise(Log(args.run.resolve()), args.name, args.source.resolve(), args.libs.resolve(),
             args.shaders.resolve(), args.config, args.standard, args.device or ["--software"], args.cycles,
             args.dependency_libs, args.diagnose)
