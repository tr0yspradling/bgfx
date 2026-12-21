"""FRAME-03. Independent probes of native linear and display captures."""

import csv
import math
import struct
import zlib

from frame_cases import CASES
from renderer_macos import require
from run import sha256
from targets_macos import integers


def patches(width, distance):
    # Reverse between depth settings to make stale copies observable.
    levels = (0.18, 1, 4) if distance == 3 else (4, 1, 0.18)
    return [(width//2 + i*96 + dx, y, value) for i, value in zip((-1, 0, 1), levels)
            for dx in (-32, 0, 32) for y in (80, 104, 128)]


def check_sample(value, raw, bgra):
    require(len(raw) == 8 and len(bgra) == 4, "incomplete pixel")
    rgba = struct.unpack("<4e", raw)
    for actual, expected in zip(rgba, (value, value, value, 1)):
        require(math.isfinite(actual) and abs(actual-expected) <= max(0.001, 0.002*expected),
                f"expected linear {expected}, got {actual}")
    display = {0.18: 109, 1: 188, 4: 231}[value]
    require(bgra[3] == 255 and max(abs(byte-display) for byte in bgra[:3]) <= 1,
            f"expected neutral {display}, got {list(bgra)}")
    return rgba


def check_read(entry, width, color, submitted, frames):
    require(entry and all(type(entry.get(k)) is int for k in
            ("source", "staging", "bytes", "view", "ready", "accessed", "blits")),
            "missing or invalid read observation")
    require(entry["source"] == color and 0 <= entry["staging"] < 65535 and entry["staging"] != color
            and integers(entry["region"], 6) and entry["region"] == [0, 0, 0, 0, width, 1440]
            and entry["bytes"] == 8*width*1440 and entry["view"] == 25 and entry["blits"] == 1,
            "wrong source, staging texture, region or view")
    require(submitted in frames and entry["ready"] in frames and entry["accessed"] in frames
            and submitted < entry["ready"] <= entry["accessed"], "missing completion or early access")


def readbacks(evidence, cwd, width, row, report):
    ids = row["frame_ids"]
    require(integers(ids, row["frames"], 1 << 32) and ids == list(range(ids[0], ids[0]+len(ids))),
            "host frame gap")
    require(len(row["draws"]) == 4, "incomplete mixed draws")
    records, handles, hashes = [], set(), {}
    for draw, (name, (distance, world)) in zip(row["draws"], CASES.items()):
        read = draw.get("read")
        check_read(read, width, row["attachments"][0], draw["frame_id"], ids)
        # ViewStatsType::Blit=0, Draw=2. Check the executed order, not just the request.
        profile = [[v, 0 if v == 25 else 2, 1] for v in [*world, 23, 25, 30, 40, 50]]
        require(draw["case"] == name and draw["distance"] == distance and draw["frame_id"] == ids[5+len(handles)]
                and draw["registry_id"] == row["adapter"]["registry_id"]
                and draw["submissions"] == 6 and draw["profile"] == profile
                and all(integers(entry, 3) for entry in draw["profile"]),
                f"{name} unexpected mixed profile or device")
        require(read["staging"] not in handles and read["staging"] not in row["bound_textures"],
                "reused an outstanding staging texture")
        handles.add(read["staging"])
        data = (cwd / (name+".rgba16f")).read_bytes()
        display = (cwd / (name+".bgra")).read_bytes()
        require(len(data) == read["bytes"] == len(display)*2, "truncated capture")
        # Preserve the exact mip, independently of the native host's observation.
        dest = evidence / f"linear-{width}-{name}.rgba16f.z"
        dest.write_bytes(zlib.compress(data, 2))
        digest = sha256(dest)
        require(hashes.setdefault(distance, digest) == digest, "linear result changed with view order")
        report["captures"][str(width)][name].update(linear=dest.name, linear_sha256=digest)
        for x, y, value in patches(width, distance):
            i = y*width+x
            bgra = display[4*i:4*i+4]
            rgba = check_sample(value, data[8*i:8*i+8], bgra)
            records.append([width, name, x, y, value, *rgba, max(abs(c-value) for c in rgba[:3]),
                            max(0.001, 0.002*value), *bgra, draw["frame_id"], read["ready"], read["accessed"]])
        # The white display cross must not be part of the scene-linear target.
        for dx, want in [(180, (1, 20/255, 86/255)), (572, (0, 1, 0) if distance == 3 else (4/255, 9/255, 18/255))]:
            actual = struct.unpack_from("<4e", data, 8*(772*width+width//2+dx))
            require(all(abs(a-b) <= 0.001 for a, b in zip(actual, (*want, 1))), "mixed HDR depth or UI leak")
    with (evidence/"hdr-readback.csv").open("a", newline="") as file:
        writer = csv.writer(file)
        if file.tell() == 0:
            writer.writerow("width case x y reference r g b a max_error bound display_b display_g display_r display_a submitted ready accessed".split())
        writer.writerows(records)
