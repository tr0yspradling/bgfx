"""Replay the archived M0 consumer against M1-T11 archives on macOS arm64."""

import argparse
import json
from pathlib import Path
import re
import sys
import zipfile

from build_macos import BGFX, MODES, OUTPUT, command
from check_macos import listing
from link_map import archive_definitions
from run import sha256

sys.path.insert(0, str(BGFX / "tests/pbr/common"))
from dev_macos import shaderc
sys.path.pop(0)

M0 = BGFX / ".build/m0/mac01"
COUNTERS = ("DynamicIndexBuffers", "DynamicVertexBuffers", "FrameBuffers", "IndexBuffers",
            "OcclusionQueries", "Programs", "Shaders", "Textures", "Uniforms", "VertexBuffers",
            "VertexLayouts")
ROUTES = {"ordinary": ("dbg", "ref"), "generated": ("adbg", "amg"), "direct": ("adbg", "direct")}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def observe(log, instrumented):
    live = {}
    events = []
    for line in log.splitlines():
        if line.startswith("live "):
            _, name, *values = line.split()
            require(name not in live and all(v.isdecimal() for v in values), line)
            live[name] = dict(zip(COUNTERS, map(int, values), strict=True))
        elif line.startswith(("init_ms=", "shader_program_record_ms=")) or " submit_to_return_ms=" in line:
            continue
        elif "): BGFX " in line:
            message = line.split("): BGFX ", 1)[1]
            if re.fullmatch(r'WARN 0x[\da-f]+ RefCount is \d+ \(expected 2\). Label: "\?!"\.', message):
                continue  # Variable stock Metal warning remains in raw logs and summary.
            events.append(message)
        else:
            events.append(line)
    if instrumented:
        require(list(live) == ["init", "before", "after", "retired"], "incomplete live snapshots")
        require(live["init"] == live["retired"] and live["before"] == live["after"], live)
        for name in ("Programs", "VertexBuffers"):
            require(live["before"][name] == live["init"][name] + 1, live)
    else:
        require(not live, "unexpected instrumentation")
    return dict(events=events, live=live)


def compare(reference, actual):
    for key in reference:
        if reference[key] != actual[key]:
            raise ValueError(f"changed {key}, compare pristine and candidate draw.log")


def replace_once(text, old, new):
    require(text.count(old) == 1, f"changed M0 source near {old}")
    return text.replace(old, new)


def instrument(source):
    sample = """
static void live(const char* phase)
{
    const auto& s = *bgfx::getStats();
    std::printf("live %s%s\\n", phase, %s);
}

""" % ("%s", " %u" * len(COUNTERS), ", ".join("unsigned(s.num" + name + ")" for name in COUNTERS))
    source = replace_once(source, "static bool draw(", sample + "static bool draw(")
    source = replace_once(source, "return surface.check(swap)", "live(name);\n    return surface.check(swap)")
    for anchor, phase in (("const bool ok = render(", "init"), ("bgfx::shutdown();", "retired")):
        source = replace_once(source, anchor, 'for (int i=0; i<8; ++i) bgfx::frame();\n'
                              f'        live("{phase}");\n        ' + anchor)
    return source


def shaders(tool, archive, out):
    manifest = json.loads(archive.read("evidence/M0/shader-smoke/manifest.json"))
    for path, item in manifest["inputs"].items():
        require(sha256(BGFX / path) == item["sha256"], path)
    folder = out / "shader-smoke"
    folder.mkdir()
    for stem, stage in (("vs_cubes", "vertex"), ("fs_cubes", "fragment")):
        target = folder / (stem + ".bin")
        command(BGFX, folder / (stem + ".log"), tool, "-f", f"examples/01-cubes/{stem}.sc",
                "-o", target, "--platform", "osx", "--type", stage, "-p", "metal",
                "--varyingdef", "examples/01-cubes/varying.def.sc", "-i", "src")
        require(sha256(target) == manifest["outputs"][target.name]["sha256"], target)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return {k: v["sha256"] for k, v in manifest["outputs"].items()}


def replay(out, root, deps, mode, row, original, script, stock, expected, enabled):
    out.mkdir()
    lib = root / "bgfx" / OUTPUT / f"libbgfx{mode}.a"
    members = listing(out / "members.txt", "ar", "-t", lib)
    symbols = listing(out / "symbols.txt", "nm", "-U", lib)
    amalgamated = row not in ("ref", "dbg")
    archive_definitions(members, symbols, amalgamated=amalgamated, enabled=enabled)
    # Adapt only the archived driver's build locations and configuration.
    for old, value in (("BGFX = RUN.parents[2]", BGFX), ("row = RUN / args.row", root),
                       ('deps = RUN/"ord" if args.row == "direct" else row', deps)):
        script = replace_once(script, old, old.split(" = ")[0] + f" = Path({str(value)!r})")
    script = replace_once(script, 'mode = "Debug" if args.row.endswith("dbg") else "Release"',
                          f"mode = {mode!r}")
    result = {}
    for label, source in (("original", original), ("stats", instrument(original))):
        # Keep each input alongside the audit referring to it.
        folder = out / label
        folder.mkdir()
        (folder / "main.mm").write_text(source)
        driver = folder / "replay.py"
        driver.write_text(replace_once(script, 'BASE.parent/"shader-smoke"', 'BASE.parents[1]/"shader-smoke"'))
        command(folder, folder / "replay.log", sys.executable, "-B", driver, row, "run")
        run = folder / "run"
        audit = json.loads((run / "audit.json").read_text())
        require(audit["status"] == "pass" and audit["captures"] == stock["captures"], run)
        require(audit["core_unit"] == stock["core_unit"], "unexpected archive owner")
        if root.parent == M0:
            for path, digest in audit["inputs"].items():
                if path.endswith(".a"):
                    require(stock["inputs"][path] == digest, path)
        link = (run / "consumer.map").read_text(errors="surrogateescape")
        require("(pbr.o)" not in link and (enabled and amalgamated or "4bgfx3pbr" not in link),
                "unexpected PBR extraction")
        log = (run / "draw.log").read_text()
        actual = observe(log, label == "stats")
        compare(dict(events=expected), actual)
        result[label] = dict(**actual, captures=audit["captures"], source=sha256(folder / "main.mm"),
                             audit=sha256(run / "audit.json"), link=sha256(run / "consumer.map"),
                             warnings=re.findall(r"BGFX WARN .*", log))
    return result


def matrix(root, out, report, archive, pristine_only=False):
    report["shaders"] = shaders(shaderc(), archive, out)
    original, script = [archive.read("evidence/M0/consumer/" + name).decode()
                        for name in ("main.mm", "replay.py")]
    baseline = {}
    for route, rows in ROUTES.items():
        for mode, row in zip(MODES, rows, strict=True):
            prefix = "evidence/M0/consumer/" + row + "01/"
            stock = json.loads(archive.read(prefix + "audit.json"))
            expected = observe(archive.read(prefix + "draw.log").decode(), False)["events"]
            if row not in baseline:
                print("Pristine", row, flush=True)
                deps = M0 / ("ord" if row == "direct" else row)
                baseline[row] = replay(out / row, M0 / row, deps, mode, row, original, script,
                                       stock, expected, False)
            if pristine_only:
                continue
            for switch in ("off", "on"):
                name = f"{route}-{switch}"
                key = f"{name}-{mode}"
                print(key, flush=True)
                deps = root / (f"ordinary-{switch}" if route == "direct" else name)
                actual = replay(out / key, root / name, deps, mode, row, original, script,
                                stock, expected, switch == "on")
                for label in actual:
                    ref = baseline[row][label]
                    compare({k: ref[k] for k in ("events", "live", "captures", "source")}, actual[label])
                report["rows"][key] = dict(baseline=row, **actual)
    report["pristine"] = baseline


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    args = parser.parse_args()
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,40}", args.run), "invalid run ID")
    root = BGFX / ".build/m1" / args.run
    out = root / "evidence/M1/consumer"
    out.mkdir()
    report = dict(status="failed", rows={}, runner=sha256(__file__))
    try:
        with zipfile.ZipFile(M0 / "M0-mac01.zip") as archive:
            matrix(root, out, report, archive)
        require(len(report["rows"]) == 12, "incomplete comparison")
        report["status"] = "pass"
    finally:
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
