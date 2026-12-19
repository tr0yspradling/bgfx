"""Reproduce the pinned M0 Linux builds. The script never installs packages or runs a GUI."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from baseline import (CORE, GENIE, PINS, ROOT, Log, digest, file_id, inventory, output,
                      require, run_dir, utc, verify, write_json)
sys.path.pop(0)

MAP = "LDFLAGS=-Wl,-Map,$(TARGET).map,--cref"
CLANG_COMPAT = "CFLAGS=-Wno-error=unknown-warning-option"
EXAMPLES = ["example-01-cubes", "example-25-c99", "example-18-ibl"]
COMBINED = ["examples", "example-17-drawstress", "example-25-c99", "example-50-headless"]
ROWS = ("ordinary", "amalgamated", "direct", "gcc", "clang")
ARCH = "x86_64-linux-gnu"
LLVM_KEY = "6084F3CF814B57C1CF12EFD515CF4D18AF4F7421"
LLVM_INDEX = "8a0e8e25adff657cca9169991c2f4357d45bb12edf6c44491a2bd7c10fda31df"


def fetch(log, dest, url):
    log.call("fetch-" + dest.name.split("_")[0], ["curl", "--fail", "--show-error", "--silent",
             "--retry", "2", "--output", dest, url], dest.parent)


def llvm20_sdk(scratch, log):
    """Extract only the Clang driver, built-in headers and libraries in this run."""
    root = scratch / "llvm"
    metadata = log.ev / "llvm20"
    metadata.mkdir()
    private = scratch / "gnupg"
    private.mkdir(mode=0o700)
    env = dict(os.environ, GNUPGHOME=str(private), LC_ALL="C")
    base = "https://apt.llvm.org/jammy/"
    release = base + "dists/llvm-toolchain-jammy-20/"
    fetch(log, metadata / "llvm.asc", "https://apt.llvm.org/llvm-snapshot.gpg.key")
    fetch(log, metadata / "InRelease", release + "InRelease")
    key = private / "llvm.gpg"
    log.call("llvm-key", ["gpg", "--batch", "--no-options", "--dearmor", "--output", key,
                          "llvm.asc"], metadata, env=env)
    log.call("llvm-signature", ["gpgv", "--keyring", key, "--status-fd", "1", "InRelease"],
             metadata, env=env)
    signature = (log.logs / "llvm-signature.log").read_text()
    require("[GNUPG:] VALIDSIG " + LLVM_KEY + " " in signature, "wrong LLVM signing key")
    index = "main/binary-amd64/Packages"
    hashes = (metadata / "InRelease").read_text().splitlines()
    require(any(line.split() == [LLVM_INDEX, "68738", index] for line in hashes),
            "expected LLVM 20 archive snapshot is unavailable")
    fetch(log, metadata / "Packages", release + index)
    require(digest(metadata / "Packages") == LLVM_INDEX, "wrong LLVM package index")
    packages = scratch / "llvm-debs"
    packages.mkdir()
    needed = {"clang-20", "libclang-common-20-dev", "libclang-cpp20", "libllvm20"}
    selected = {}
    for stanza in (metadata / "Packages").read_text().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in stanza.splitlines()
                      if ": " in line and not line.startswith(" "))
        name = fields.get("Package")
        if name in needed:
            url = base + fields["Filename"]
            package = packages / Path(url).name
            fetch(log, package, url)
            require(digest(package) == fields["SHA256"], f"wrong LLVM package {name}")
            log.call("extract-" + name, ["dpkg-deb", "-x", package, root], packages)
            selected[name] = dict(file_id(package), version=fields["Version"], url=url)
    require(set(selected) == needed, "incomplete Clang SDK")
    write_json(metadata / "packages.json", selected)


def jammy_sdk(scratch, log):
    """Only on explicit request, unpack hash-locked tools into private directories."""
    lock = HERE / "jammy.lock"
    packages = scratch / "packages"
    packages.mkdir()
    shutil.copyfile(lock, log.ev / lock.name)
    for line in lock.read_text().splitlines():
        sha, name, version, rel = line.split()
        package = packages / Path(rel).name
        fetch(log, package, "https://archive.ubuntu.com/ubuntu/" + rel)
        require(digest(package) == sha, f"unexpected package bytes for {name} {version}")
        area = "sdk"
        if name == "libc6":
            area = "runtime"
        elif name in {"cmake", "cmake-data", "libjsoncpp25", "librhash0"}:
            area = "cmake"
        log.call("extract-" + name, ["dpkg-deb", "-x", package, scratch / area], packages)
    # Ubuntu -dev packages contain unversioned links. Resolve them to the system's
    # existing runtime libraries, never to the newer generator-only C runtime.
    for link in (scratch / "sdk/usr/lib" / ARCH).glob("*.so"):
        if link.is_symlink() and not link.exists():
            soname = link.readlink()
            require(soname.name == str(soname), "unexpected link in development package")
            runtime = Path("/usr/lib") / ARCH / soname
            require(runtime.is_file(), f"missing runtime library {runtime}")
            (link.parent / soname).symlink_to(runtime)


def environment(scratch):
    env = os.environ.copy()
    for key in ("CFLAGS", "CPPFLAGS", "CXXFLAGS", "LDFLAGS", "CC", "CXX", "GENIE",
                "CPATH", "CPLUS_INCLUDE_PATH", "C_INCLUDE_PATH", "LIBRARY_PATH",
                "MAKEFLAGS", "MAKEFILES", "BX_DIR", "BIMG_DIR", "EXTRA_GENIE_ARGS"):
        env.pop(key, None)
    env.update(LC_ALL="C", XDG_CACHE_HOME=str(scratch / "cache"))
    if (scratch / "sdk").is_dir():
        env["PATH"] = "/usr/local/bin:/usr/bin:/bin"
    if (scratch / "llvm").is_dir():
        env["PATH"] = str(scratch / "llvm/usr/lib/llvm-20/bin") + os.pathsep + env["PATH"]
        env["LD_LIBRARY_PATH"] = str(scratch / "llvm/usr/lib" / ARCH)
    if (scratch / "sdk").is_dir():
        env.update(CPATH=str(scratch / "sdk/usr/include"),
                   LIBRARY_PATH=str(scratch / "sdk/usr/lib" / ARCH))
        rt = scratch / "runtime/usr/lib" / ARCH
        # Only the bx tool requires GLIBC_2.38. Leave the compiler and the
        # resulting libraries and examples on the host runtime.
        env["GENIE"] = f"{rt}/ld-linux-x86-64.so.2 --library-path {rt} ../bx/tools/bin/linux/genie"
    return env


def tool_inventory(env):
    tools = {}
    for tool in ("gcc", "g++", "clang", "clang++", "ld", "as", "ar", "nm", "objcopy",
                 "readelf", "strip", "make", "git", "ldd", "tar", "python3"):
        selected = shutil.which(tool, path=env["PATH"])
        require(selected, f"missing Linux build tool {tool}")
        path = Path(selected).resolve()
        banner = subprocess.check_output([selected, "--version"], env=env, text=True)
        tools[tool] = dict(file_id(path), selected=selected, path=str(path),
                           version=banner.splitlines()[0])
    for name in ("cc1", "cc1plus", "collect2"):
        program = subprocess.check_output(["g++", "-print-prog-name=" + name], env=env, text=True)
        path = Path(program.strip()).resolve()
        tools[name] = dict(file_id(path), path=str(path))
    for name in ("libc.so.6", "libm.so.6", "libstdc++.so.6", "libgcc_s.so.1", "libX11.so.6",
                 "libGL.so.1", "libvulkan.so.1"):
        library = subprocess.check_output(["g++", "-print-file-name=" + name], env=env, text=True)
        path = Path(library.strip())
        require(path.is_absolute() and path.is_file(), f"could not locate runtime library {name}")
        path = path.resolve()
        tools[name] = dict(file_id(path), path=str(path))
    return tools


def verify_tools(env, log, row):
    before = json.loads((log.ev / "toolchains.json").read_text())["tools"]
    after = tool_inventory(env)
    changed = sorted(k for k, value in after.items() if value != before[k])
    generator = before["GENie"]["argv"]
    if digest(generator[-1]) != before["GENie"]["sha256"]:
        changed.append("GENie")
    for lib, expected in before.get("private_runtime", {}).items():
        if file_id(Path(generator[2]) / lib) != expected:
            changed.append(lib)
    for lib, expected in before.get("clang_runtime", {}).items():
        if file_id(Path(lib)) != expected:
            changed.append(lib)
    write_json(log.ev / "tools" / (row + ".json"),
               {"utc": utc(), "changed": changed, "tools": after})
    require(not changed, f"host tools changed during {row}: {changed}. Use a new run.")


def package_notices(scratch, log):
    for area in ("runtime", "sdk", "cmake", "llvm"):
        docs = scratch / area / "usr/share/doc"
        for path in docs.glob("*/copyright"):
            target = log.ev / "licenses" / area / path.parent.name / "copyright"
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)


def toolchains(scratch, log, env):
    tools = tool_inventory(env)
    cmd = env.get("GENIE", "../bx/tools/bin/linux/genie").split()
    cmd[-1] = str(ROOT / "bx/tools/bin/linux/genie")
    require(digest(cmd[-1]) == GENIE["linux"], "GENie hash mismatch")
    record = log.call("genie-version", cmd + ["--version"], ROOT / "bgfx", env=env, expected=(0, 1))
    banner = (log.logs / "genie-version.log").read_text()
    require("version 1203 " in banner, "unexpected GENie version")
    tools["GENie"] = dict(file_id(Path(cmd[-1])), version=banner.strip(),
                          exit_code=record["exit_code"], argv=cmd)
    if len(cmd) > 1:
        log.call("genie-host", [cmd[-1], "--version"], ROOT / "bgfx", env=env, expected=(0, 1))
        log.call("genie-symbols", ["readelf", "-W", "--dyn-syms", cmd[-1]], ROOT / "bgfx", env=env)
        tools["private_runtime"] = {item: file_id(Path(cmd[2]) / item)
                                    for item in ("libc.so.6", "libm.so.6", "ld-linux-x86-64.so.2")}
    if (scratch / "llvm").is_dir():
        require("20.1.8" in tools["clang++"]["version"], "wrong Clang selected")
        log.call("clang-selector", ["clang++", "-v", "-E", "-x", "c++", "/dev/null"],
                 scratch, env=dict(env, LD_DEBUG="libs"))
        trace = (log.logs / "clang-selector.log").read_text()
        libs = set(re.findall(r"calling init: (/.+)", trace))
        require(any(str(scratch / "llvm") in p and "libLLVM.so.20" in p for p in libs),
                "wrong LLVM loader path")
        tools["clang_runtime"] = {p: file_id(Path(p)) for p in sorted(libs)}
    package_notices(scratch, log)
    write_json(log.ev / "toolchains.json", {
        "utc": utc(), "platform": platform.platform(), "source": PINS, "tools": tools,
        "build_environment": {k: env.get(k) for k in
                              ("CPATH", "LIBRARY_PATH", "GENIE", "LC_ALL", "LD_LIBRARY_PATH")},
    })


def archive_sources(scratch):
    archives = scratch / "archives"
    archives.mkdir()
    for repo, pin in PINS.items():
        path = archives / f"{repo}.tar"
        with path.open("xb") as out:
            subprocess.run(["git", "--no-optional-locks", "-C", ROOT / repo,
                            "archive", "--prefix=" + repo + "/", pin], stdout=out, check=True)
        with path.open("rb") as src:
            actual = subprocess.check_output(["git", "get-tar-commit-id"], stdin=src).decode().strip()
        require(actual == pin, f"unexpected archive revision for {repo}")


def archive_inventory(scratch, log):
    files = sorted((scratch / "archives").glob("*.tar"))
    hashes = [digest(file) + "  " + str(file.relative_to(scratch)) for file in files]
    (log.ev / "archives.sha256").write_text("\n".join(hashes) + "\n")


def unpack(scratch, row):
    base = scratch / row
    base.mkdir()
    for repo in PINS:
        subprocess.run(["tar", "-xf", scratch / "archives" / (repo + ".tar"),
                        "-C", base], check=True)
    require(digest(base / "bx/tools/bin/linux/genie") == GENIE["linux"], "wrong unpacked GENie")
    return base / "bgfx"


def gen_args(row, env):
    args = env.get("GENIE", "../bx/tools/bin/linux/genie").split()
    args += ["--with-examples", "--with-shared-lib"]
    if row == "amalgamated":
        args.append("--with-amalgamated")
    return args + ["--gcc=linux-gcc", "gmake"]


def compare_generation(scratch, log, env):
    source = unpack(scratch, "repeat")
    log.call("repeat-gen", gen_args("ordinary", env), source, env=env)
    files = {}
    for row in ("ordinary", "repeat"):
        projects = scratch / row / "bgfx/.build/projects/gmake-linux-gcc"
        files[row] = {p.name: digest(p) for p in sorted(projects.iterdir())
                      if p.name == "Makefile" or p.suffix == ".make"}
    equal = bool(files["ordinary"]) and files["ordinary"] == files["repeat"]
    write_json(log.ev / "generation.json", {**files, "equal": equal})
    require(equal, "ordinary regeneration differs")


def compare_release(scratch, log, env, *, mixed_compiler=False):
    """Explain, without changing the originals, separate GCC builds' raw byte differences."""
    targets = ("libbgfxRelease.a", "libbimgRelease.a", "libbxRelease.a",
               "libbgfx-shared-libRelease.so", "example-25-c99Release")
    stamp = rb"Date: [A-Z][a-z]{2} [ 0-9][0-9] [0-9]{4}, Time: [0-9]{2}:[0-9]{2}:[0-9]{2}"
    flags = ["--strip-debug", "--remove-section=.note.gnu.build-id", "--remove-section=.gnu_debuglink"]
    if mixed_compiler:
        flags.append("--remove-section=.comment")
    details = {}
    folder = scratch / "comparison"
    folder.mkdir()
    for name in targets:
        builds = {}
        for row in ("ordinary", "gcc"):
            src = paths(scratch, row)[1] / name
            dest = folder / (row + "-" + name)
            log.call("compare-" + row + "-" + name, ["objcopy", *flags, src, dest], folder, env=env)
            data = dest.read_bytes()
            timestamps = [value.decode() for value in re.findall(stamp, data)]
            masked = re.sub(stamp, b"<bx build time>", data)
            builds[row] = {"raw": file_id(src), "diagnostic_copy": file_id(dest),
                           "bx_build_times": timestamps,
                           "masked_sha256": hashlib.sha256(masked).hexdigest()}
        builds["match_after_masking"] = builds["ordinary"]["masked_sha256"] == builds["gcc"]["masked_sha256"]
        details[name] = builds
    write_json(log.ev / "release-comparison.json", {
        "objcopy_flags": flags, "timestamp_source": "bx/src/bx.cpp:48-49", "files": details,
    })
    require(all(row["match_after_masking"] for row in details.values()), "unexplained GCC differences")


def paths(scratch, row):
    compiler, suffix = ("clang", "Debug") if row.startswith("clang") else ("gcc", "Release")
    root = scratch / row / "bgfx"
    out = root / ".build" / ("linux64_" + compiler) / "bin"
    return root, out, suffix


def direct(scratch, log, env):
    root, out, _ = paths(scratch, "direct")
    out.mkdir(parents=True)
    flags = ["-std=c++20", "-O3", "-g", "-m64", "-msse4.2", "-fno-exceptions", "-fno-rtti",
             "-DNDEBUG", "-DBX_CONFIG_DEBUG=0", "-D__STDC_CONSTANT_MACROS", "-D__STDC_LIMIT_MACROS",
             "-D__STDC_FORMAT_MACROS", "-I../bx/include/compat/linux", "-I3rdparty",
             "-I../bimg/include", "-I../bx/include", "-I3rdparty/directx-headers/include/directx",
             "-I3rdparty/directx-headers/include", "-I3rdparty/directx-headers/include/wsl/stubs",
             "-I3rdparty/khronos", "-Iinclude"]
    obj = out / "amalgamated.o"
    log.call("direct-compile", ["g++", *flags, "-c", "src/amalgamated.cpp", "-o", obj], root, env=env)
    log.call("direct-archive", ["ar", "rcs", out / "libbgfxRelease.a", obj], root, env=env)


def static_probe(scratch, row, log, env):
    root, out, suffix = paths(scratch, row)
    deps = paths(scratch, "ordinary")[1] if row == "direct" else out
    cc, cxx = ("clang", "clang++") if row.startswith("clang") else ("gcc", "g++")
    obj, exe = out / "static.o", out / "static-probe"
    library = out / f"libbgfx{suffix}.a"
    members = output("ar", "t", library).splitlines()
    if row in ("direct", "amalgamated"):
        require(members == ["amalgamated.o"], f"{row} contains {members}")
    else:
        require("amalgamated.o" not in members and "bgfx.o" in members, f"{row}: wrong mode")
    audit = log.ev / "exports" / row
    audit.mkdir(parents=True)
    (audit / "members.txt").write_text("\n".join(members) + "\n")
    log.call(row + "-c99", [cc, "-std=c99", "-pedantic-errors", "-Wall", "-Wextra", "-H",
                            "-Iinclude", "-I../bx/include", "-c", HERE.parent / "static.c", "-o", obj],
             root, env=env)
    map_file = audit / "static.map"
    log.call(row + "-link", [cxx, "-o", exe, obj, library, deps / f"libbimg{suffix}.a",
                             deps / f"libbx{suffix}.a", "-lX11", "-lGL", "-lpthread", "-lrt", "-ldl",
                             f"-Wl,-Map,{map_file},--cref"], root, env=env)
    log.call(row + "-probe", [exe], out, env=env)
    files = [exe]
    if row != "direct":
        files.append(out / f"libbgfx-shared-lib{suffix}.so")
    for file in files:
        symbols = output("nm", "-g", "--defined-only", file)
        (audit / (file.name + ".nm")).write_text(symbols + "\n")
        names = [line.split()[-1] for line in symbols.splitlines() if line.split()]
        for core in CORE:
            require(names.count(core) == 1, f"{file} has {names.count(core)} definitions of {core}")


def core_counts(text):
    """Only match the GNU linker's address definitions, excluding cross-references."""
    symbols = re.findall(r"^[ \t]*0x[0-9a-f]+[ \t]+(bgfx_\w+)$", text, re.MULTILINE)
    counts = {name: symbols.count(name) for name in CORE}
    cpp = re.findall(r"^[ \t]*0x[0-9a-f]+[ \t]+(bgfx::\w+)\([^()\n]*\)$", text, re.MULTILINE)
    counts.update({name: cpp.count(name) for name in ("bgfx::init", "bgfx::frame", "bgfx::shutdown")})
    return counts


def audit_links(scratch, row, log, *, partial=False):
    """Check actual definitions even when the executable itself has been stripped."""
    _, out, suffix = paths(scratch, row)
    audit = log.ev / "exports" / row
    maps = [audit / "static.map"]
    if row != "direct":
        examples = EXAMPLES if row in ("ordinary", "amalgamated") else COMBINED
        maps += [out / (exe + suffix + ".map") for exe in examples]
        maps.append(out / f"libbgfx-shared-lib{suffix}.so.map")
        if partial:
            require(row == "clang-compat", "only the failed diagnostic row is partial")
            maps = [item for item in maps if item.is_file()]
            require(len(maps) == 4, "partial Clang row needs C99, examples, probe and shared maps")
        elif examples is COMBINED:
            maps += [out / (viewer + suffix + ".map") for viewer in ("geometryv", "texturev")]
    results = {}
    for item in maps:
        text = item.read_text(errors="replace")
        counts = core_counts(text)
        require(all(n == 1 for n in counts.values()), f"wrong definition count in {item}: {counts}")
        require("libbxRelease.a(base64.o)" not in text or row != "amalgamated",
                "unexpected separate base64 object linked with amalgamated bx")
        record = {"counts": counts, "map": file_id(item)}
        if item.name != "static.map":
            record["binary"] = file_id(item.with_suffix(""))
            shutil.copyfile(item, audit / item.name)
        results[item.name] = record
    write_json(audit / "link-check.json", results)


def bx_diagnostics(scratch, row, log, env):
    """Reproduce an inherited archive issue separately from conventional links."""
    root, out, _ = paths(scratch, row)
    library = out / "libbxRelease.a"
    symbols = output("nm", "-A", "-g", "--defined-only", library)
    counts = Counter(line.split()[-1] for line in symbols.splitlines() if " T " in line)
    duplicates = sorted(name for name, count in counts.items() if count > 1)
    label = row + "-bx-whole-archive"
    result = log.call(label, ["ld", "-r", "-o", out / "whole-bx.o", "--whole-archive", library,
                     "--no-whole-archive"], root, env=env, expected=(0, 1))
    write_json(log.ev / "exports" / row / "bx-archive.json", {
        "archive": file_id(library), "members": output("ar", "t", library).splitlines(),
        "duplicate_strong_text_symbols": duplicates, "whole_archive_exit": result["exit_code"],
    })
    if row == "amalgamated":
        trace = (log.logs / (label + ".log")).read_text()
        require(len(duplicates) == 13 and all("Base64" in symbol for symbol in duplicates)
                and result["exit_code"] != 0
                and "multiple definition" in trace and "base64.o" in trace,
                "unexpected amalgamated bx archive result, review diagnostics")
    else:
        require(not duplicates and result["exit_code"] == 0, "unexpected ordinary bx duplication")


def shaders(scratch, log, env, row="gcc"):
    root, out, suffix = paths(scratch, row)
    compiler = out / ("shaderc" + suffix)
    dest = log.ev / "shader-smoke"
    label = "shaderc-"
    if row == "clang":
        dest /= "clang"
        label = "shaderc-debug-"
    dest.mkdir(exist_ok=True, parents=True)
    log.call(label + "version", [compiler, "--version"], root, env=env)
    require("1.19.178" in (log.logs / (label + "version.log")).read_text(), "unexpected shaderc")
    source = Path("examples/01-cubes")
    varying = source / "varying.def.sc"
    manifest = {"compiler": file_id(compiler), "varying": file_id(root / varying),
                "profile": "spirv", "platform": "linux", "sha": PINS["bgfx"], "stages": {}}
    for stage, prefix in (("vertex", "vs"), ("fragment", "fs")):
        name = prefix + "_cubes"
        sc, binary = source / (name + ".sc"), dest / (name + ".bin")
        require(not binary.exists(), "preexisting shader")
        trace_env = dict(env, LD_DEBUG="libs")
        log.call(label + stage, [compiler, "-f", sc, "-o", binary, "--type", stage,
                 "--platform", "linux", "-p", "spirv", "-i", "src", "--varyingdef", varying,
                 "--depends", "--disasm"], root, env=trace_env)
        data = binary.read_bytes()
        require(data[:4] == prefix.upper().encode() + b"H\x0e" and b"\x03\x02\x23\x07" in data,
                f"{stage} is not a format 14 SPIR-V container")
        deps = dest / (binary.name + ".d")
        inputs = {sc, varying}
        for line in deps.read_text().splitlines()[1:]:
            include = line.strip().rstrip("\\").strip()
            if include:
                inputs.add((root / include).resolve().relative_to(root))
        trace = (log.logs / (label + stage + ".log")).read_text()
        shared = re.findall(r"calling init: (/.+)", trace)
        require(shared, "shaderc runtime dependency trace missing")
        manifest["stages"][stage] = {
            "inputs": {str(f): digest(root / f) for f in sorted(inputs)},
            "binary": file_id(binary), "LD_DEBUG": "libs",
            "loaded_libraries": {f: file_id(Path(f)) for f in sorted(set(shared))},
        }
    write_json(dest / "manifest.json", manifest)


def compare_shaders(log):
    dest = log.ev / "shader-smoke"
    checks = {}
    for name in ("vs_cubes.bin", "fs_cubes.bin"):
        a, b = dest / name, dest / "clang" / name
        checks[name] = {"gcc_release": digest(a), "clang_debug": digest(b),
                        "equal": a.read_bytes() == b.read_bytes()}
    write_json(dest / "comparison.json", checks)
    require(all(p["equal"] for p in checks.values()), "investigate differing SPIR-V outputs")


def build_clang(scratch, log, source, env, common, diagnose):
    """Preserve the default result. Never retry a different compilation failure."""
    target = [*common, "linux-clang-debug64"]
    result = log.call("clang-debug-default", target, source, env=env, expected=(0, 2) if diagnose else (0,))
    if result["exit_code"] == 0:
        return
    trace = (log.logs / "clang-debug-default.log").read_text(errors="replace")
    errors = [line for line in trace.splitlines() if "error:" in line]
    issue = "error: unknown warning option '-Wno-nan-infinity-disabled'"
    require(errors and all(issue in line for line in errors),
            "unexpected default Clang failure, see clang-debug-default.log")
    source = unpack(scratch, "clang-compat")
    projects = ".build/projects/gmake-linux-clang"
    log.call("clang-compat-gen", ["make", projects], source, env=env)
    log.call("clang-compatible-core", [*common, CLANG_COMPAT, "-R", "-C", projects, "config=debug64",
             "bgfx", "bgfx-shared-lib", "example-25-c99", "examples"], source, env=env)
    static_probe(scratch, "clang-compat", log, env)
    audit_links(scratch, "clang-compat", log, partial=True)
    log.call("clang-full", [*target, CLANG_COMPAT], source, env=env, expected=(0, 2))
    raise RuntimeError("stock Clang build failed. See clang-debug-default and diagnostic logs")


def record_tools(scratch, row, log, env):
    source, out, suffix = paths(scratch, row)
    tools = {}
    for tool, expected in (("shaderc", "1.19.178"), ("geometryc", "1.0.178"), ("texturec", "1.18.7")):
        exe = out / (tool + suffix)
        label = row + "-" + tool + "-version"
        log.call(label, [exe, "--version"], source, env=env)
        banner = (log.logs / (label + ".log")).read_text().strip()
        require(expected in banner, f"unexpected {tool} version")
        tools[tool] = dict(file_id(exe), path=str(exe), version=banner)
    path = log.ev / "toolchains.json"
    data = json.loads(path.read_text())
    data.setdefault("built_tools", {})[row] = tools
    write_json(path, data)


def row_record(scratch, row, log, labels):
    """Keep failed attempts and warning counts visible next to the linked artifacts."""
    _, out, suffix = paths(scratch, row)
    commands = []
    for label in labels:
        record = json.loads((log.logs / (label + ".json")).read_text())
        trace = (log.logs / (label + ".log")).read_text(errors="replace")
        record.update(warnings=trace.count("warning:"), errors=trace.count("error:"))
        record["warning_groups"] = dict(Counter(re.findall(r"warning: [^\n]*?\[(-W[^\]]+)\]", trace)))
        commands.append(record)
    files = [f for f in out.iterdir() if f.name.endswith((".a", ".so", suffix, "static-probe"))]
    return {"configuration": suffix, "commands": commands,
            "artifacts": {f.name: file_id(f) for f in sorted(files)},
            "link_audit": f"exports/{row}/link-check.json",
            "static_c99": f"logs/{row}-probe.log",
            "workaround": CLANG_COMPAT if row == "clang-compat" else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", help="new ID under .build/m0")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--jammy-sdk", action="store_true",
                        help="download and unpack the explicitly pinned private Ubuntu x86_64 SDK")
    parser.add_argument("--llvm20-sdk", action="store_true",
                        help="verify and extract LLVM's Jammy Clang 20 snapshot in the run only")
    parser.add_argument("--diagnose-clang14", action="store_true",
                        help="isolate the known Clang 14 warning issue while retaining a failing result")
    args = parser.parse_args()
    require(sys.platform == "linux" and platform.machine() == "x86_64", "Linux x86_64 required")
    require(args.jobs >= 1, "a positive job count is required")
    root = run_dir(args.run)
    require(not root.exists(), "use a fresh run ID")
    facts = verify()
    log = Log(root)
    inventory(log.ev, facts)
    scratch = Path(tempfile.mkdtemp(prefix="bgfx-m0-linux.", dir="/var/tmp"))
    (root / "scratch.txt").write_text(str(scratch) + "\n")
    if args.jammy_sdk:
        jammy_sdk(scratch, log)
    if args.llvm20_sdk:
        llvm20_sdk(scratch, log)
    env = environment(scratch)
    toolchains(scratch, log, env)
    archive_sources(scratch)
    archive_inventory(scratch, log)
    matrix = {}
    for row in ROWS:
        source = unpack(scratch, row)
        common = ["make", "-j" + str(args.jobs), "verbose=1", MAP]
        if row == "direct":
            direct(scratch, log, env)
            labels = ["direct-compile", "direct-archive"]
        elif row in ("ordinary", "amalgamated"):
            log.call(row + "-gen", gen_args(row, env), source, env=env)
            log.call(row, [*common, "-R", "-C", ".build/projects/gmake-linux-gcc", "config=release64",
                           "bgfx", "bgfx-shared-lib", *EXAMPLES], source, env=env)
            labels = [row + "-gen", row]
        elif row == "clang":
            build_clang(scratch, log, source, env, common, args.diagnose_clang14)
            labels = ["clang-debug-default"]
        else:
            log.call("gcc-release", [*common, "linux-gcc-release64"], source, env=env)
            labels = ["gcc-release"]
        static_probe(scratch, row, log, env)
        audit_links(scratch, row, log)
        if row == "ordinary":
            compare_generation(scratch, log, env)
        if row in {"ordinary", "amalgamated"}:
            bx_diagnostics(scratch, row, log, env)
        if row in {"gcc", "clang"}:
            record_tools(scratch, row, log, env)
        verify_tools(env, log, row)
        matrix[row] = row_record(scratch, row, log, labels)
        write_json(log.ev / "build-matrix.json", matrix)
        if row == "gcc":
            shaders(scratch, log, env)
            compare_release(scratch, log, env)
        elif row == "clang":
            shaders(scratch, log, env, row)
            compare_shaders(log)


if __name__ == "__main__":
    main()
