"""Compare isolated Windows repetitions without asserting binary identity."""
from collections import Counter
import hashlib
import json
import re
import struct
import sys

from baseline import Log, digest, output, require, run_dir, write_json
from windows import BIN, PROJECTS


def objects(data):
    """Read ordinary x64 COFF members from the pinned MSVC static archives."""
    require(data.startswith(b"!<arch>\n"), "not a static archive")
    offset, names = 8, b""
    while offset < len(data):
        header = data[offset:offset + 60]
        require(header[58:] == b"\x60\n", "invalid member header")
        key = header[:16].rstrip()
        size = int(header[48:58])
        start = offset + 60
        obj = data[start:start + size]
        require(len(obj) == size, "truncated member")
        offset = start + size + (size & 1)
        if key == b"//":
            names = obj
        elif key != b"/":
            require(obj[:2] == b"\x64\x86" and obj[16:18] == b"\0\0", "expected AMD64 COFF")
            name = names[int(key[1:]):].split(b"\0")[0] if key.startswith(b"/") else key.rstrip(b"/")
            yield name, obj


def sections(obj):
    for i in range(struct.unpack_from("<H", obj, 2)[0]):
        pos = 20 + 40 * i
        kind = obj[pos:pos + 8].rstrip(b"\0")
        size, ptr, reloc, _, count = struct.unpack_from("<IIIIH", obj, pos + 16)
        require(ptr + size <= len(obj) or ptr == 0, "truncated section")
        require(count < 65535 and reloc + 10 * count <= len(obj), "unsupported relocations")
        yield kind, obj[ptr:ptr + size] if ptr else b"", obj[reloc:reloc + 10 * count]


def compare_archives(left, right, rows=("ref", "ord")):
    """Check code and relocation payloads, inventory the remaining section changes."""
    code = hashlib.sha256()
    members, text_count, changed = 0, 0, Counter()
    for (a, first), (b, second) in zip(objects(left.read_bytes()), objects(right.read_bytes()), strict=True):
        require(a == b, "member name/order changed")
        members += 1
        for (kind, x, rx), (other, y, ry) in zip(sections(first), sections(second), strict=True):
            require(kind == other, "COFF section ordering changed")
            if kind.startswith(b".text"):
                code.update(struct.pack("<II", len(x), len(rx)) + x + rx)
                text_count += 1
            if (x, rx) == (y, ry):
                continue
            if kind.startswith(b".debug") or kind == b".chks64":
                changed[kind.decode()] += 1
                continue
            require(kind == b".rdata" and rx == ry, f"unexpected section change in {a} {kind}")
            if x.replace(*(b"\\" + name.encode() + b"\\" for name in rows)) == y:
                changed["path"] += 1
            else:
                pattern = rb"Date: [A-Za-z]{3} [ 0-9]\d \d{4}, Time: \d\d:\d\d:\d\d"
                require(a.endswith((b"\\bx.obj", b"\\amalgamated.obj")) and re.search(pattern, x)
                        and re.sub(pattern, b"", x) == re.sub(pattern, b"", y), "unexplained read-only data")
                changed["build date/time"] += 1
    require(members > 0 and text_count > 0, "archive contains no code")
    return {"members": members, "text_sections": text_count, "text_and_relocations_sha256": code.hexdigest(),
            "changed_sections": changed, "raw_equal": digest(left) == digest(right)}


def pixels(a, b):
    first, second = a.read_bytes(), b.read_bytes()
    width, height = struct.unpack_from("<HH", first, 12)
    require(first[:18] == second[:18] and first[2] == 2 and first[16] == 32 and
            len(first) == len(second) == 18 + width * height * 4, "incompatible TGA captures")
    count = peak = 0
    xmin, xmax, ymin, ymax = width, -1, height, -1
    for i in range(18, len(first), 4):
        if first[i:i + 3] == second[i:i + 3]:
            continue
        y, x = divmod((i - 18) // 4, width)
        if not first[17] & 32:
            y = height - 1 - y
        count += 1
        peak = max(peak, *(abs(first[i + k] - second[i + k]) for k in range(3)))
        xmin, ymin, xmax, ymax = min(xmin, x), min(ymin, y), max(xmax, x), max(ymax, y)
    return {"size": [width, height], "byte_identical": first == second, "changed_rgb_pixels": count,
            "max_channel_delta": peak, "bounds": [xmin, ymin, xmax, ymax] if count else None}


def compare(log, debug):
    one, two = [log.root / name / "bgfx" for name in ("ref", "ord")]
    projects = [{p.name: digest(p) for p in (src / PROJECTS).glob("*.vcxproj")} for src in (one, two)]
    require(projects[0] == projects[1] and "bgfx.vcxproj" in projects[0], "generation drift")
    warnings = []
    tools = {}
    for row in ("ref", "ord", "fulldbg"):
        lines = (log.logs / f"{row}-build.log").read_text(encoding="utf-8", errors="replace").splitlines()
        warnings.append(Counter(line.replace("\\" + row + "\\", "\\BUILD\\") for line in lines if "warning " in line))
        cfg = "Debug" if row == "fulldbg" else "Release"
        folder = log.root / row / "bgfx" / BIN
        tools[row] = {tool: output(folder / (tool + cfg + ".exe"), "--version", cwd=folder)
                      for tool in ("geometryc", "texturec", "shaderc")}
    require(warnings[0] == warnings[1], "different Release warnings")
    require(tools["ord"] == tools["ref"] == tools["fulldbg"], "different host tool versions")
    libs, amg = {}, {}
    for name in ("bgfxRelease.lib", "bxRelease.lib", "bimgRelease.lib"):
        libs[name] = compare_archives(one / BIN / name, two / BIN / name)
        pair = ("amg", "minimal")
        project = name.removesuffix("Release.lib") + ".vcxproj"
        src = [log.root / label / "bgfx" for label in pair]
        require(digest(src[0] / PROJECTS / project) == digest(src[1] / PROJECTS / project),
                f"amalgamated {project} differs")
        amg[name] = compare_archives(src[0] / BIN / name, src[1] / BIN / name, pair)
    captures = {}
    for first, second in (("ref", "ord"), ("ref", "amg"), (debug, "adbg"), (debug, "ref")):
        captures[first + "/" + second] = {
            example: pixels(*(log.ev / "captures" / row / example / "frame.tga" for row in (first, second)))
            for example in ("01-cubes", "18-ibl", "25-c99")}
    review = []
    for pair, examples in captures.items():
        for example, metric in examples.items():
            if not metric["byte_identical"]:
                review.append([pair, example])
    shaders = {}
    for row in ("ref", "ord"):
        path = log.ev / "shader-smoke" / row
        manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        shaders[row] = {p: digest(path / p) for p in manifest["shaders"]}
        require(len(shaders[row]) == 4 and all(manifest["shaders"][p]["sha256"] == value
                for p, value in shaders[row].items()), "shader output mismatch")
    require(shaders["ref"] == shaders["ord"], "fresh shader bytes differ")
    write_json(log.ev / "reproduction.json", {"identical_projects": projects[0], "release_warnings_equal": True,
               "warning_counts": [sum(w.values()) for w in warnings], "tool_versions": tools["ref"],
               "static_libraries": libs, "amalgamated_libraries": amg,
               "captures": captures, "requires_image_review": review, "shaders": shaders["ref"]})
    if review:
        print("Non-identical captures require a recorded review:", review)


if __name__ == "__main__":
    compare(Log(run_dir(sys.argv[1])), sys.argv[2] if len(sys.argv) == 3 else "dbg")
