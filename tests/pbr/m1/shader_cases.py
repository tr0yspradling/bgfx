"""FRAME-01 acceptance cases for the staged native executable."""

import json
from pathlib import Path

from renderer_macos import require
from targets_macos import integers


# Linear half floats 0, 1/512, 1/64, 1/16, 1/4, 1/2, 1, 4.
# Neutral luminance compression, then one sRGB transfer into BGRA8Unorm.
RAMP = [0, 6, 33, 69, 124, 156, 188, 231]


def corruptions():
    """Each case changes a fresh copy of the same working pack."""
    return {
        "missing": "manifest",
        "profile": "profile",
        "build": "build",
        "stage": "vertex.stage",
        "variant": "present.variant",
        "varying": "textured.varying",
        "path": "present.file",
        "digest": "present.digest",
        "missing-file": "textured.payload",
        "truncated": "vertex.payload",
        "binary-stage": "vertex.stage",
        "format": "present.format",
        "binary-varying": "present.varying",
        "swap-fragments": "manifest.identity",
    }


def corrupt(folder, case):
    manifest = folder / "manifest.json"
    doc = json.loads(manifest.read_bytes())
    vertex, texture, present = (doc["entries"][key] for key in ("vertex", "textured", "present"))
    if case == "missing":
        manifest.unlink()
        return
    if case == "profile":
        doc["profile"] = "wrong"
    elif case == "build":
        doc["build_id"] = "0" * 64
    elif case == "stage":
        vertex["stage"] = "fragment"
    elif case == "variant":
        present["variant"] = texture["variant"]
    elif case == "varying":
        texture["varying_sha256"] = "0" * 64
    elif case == "path":
        present["file"] = "../present.bin"
    elif case == "digest":
        present["sha256"] = "0" * 64
    elif case == "missing-file":
        (folder / texture["file"]).unlink()
    elif case == "truncated":
        (folder / vertex["file"]).write_bytes(b"VSH")
    elif case == "binary-stage":
        (folder / vertex["file"]).write_bytes((folder / texture["file"]).read_bytes())
    elif case in ("format", "binary-varying"):
        path = folder / present["file"]
        data = bytearray(path.read_bytes())
        data[3 if case == "format" else 4] ^= 1
        path.write_bytes(data)
    elif case == "swap-fragments":
        # Even with matching stage, interface AND updated file digests,
        # an exchanged fragment must fail the independent pack lock.
        a, b = folder / texture["file"], folder / present["file"]
        first, second = a.read_bytes(), b.read_bytes()
        a.write_bytes(second)
        b.write_bytes(first)
        for key in ("sha256", "bytes", "msl_sha256", "msl_bytes"):
            texture[key], present[key] = present[key], texture[key]
    else:
        raise ValueError(case)
    manifest.write_text(json.dumps(doc, indent=2) + "\n")


def check_rejection(row, code, stderr, reason):
    message = "ShaderLoadError: " + reason
    require(code == 21 and row["diagnostic"] == message and message in stderr.splitlines(),
            f"missing diagnostic {message}, exit {code}")
    require(row["actual"] is None and "draws" not in row
            and all(type(row[k]) is int and row[k] == 0 for k in ("init_count", "frames", "shutdown_count")),
            "invalid shader reached initialization")


def check_draw(row, code, reference, pack, lock, cwd):
    require(code == 0 and "draws" in row, "missing packaged draws")
    for key, value in reference.items():
        if key not in ("pid", "frames"):
            require(json.dumps(row[key], sort_keys=True) == json.dumps(value, sort_keys=True),
                    f"strict Metal observation differs from T04: {key}")
    require(Path(row["cwd"]) == cwd and row["manifest_sha256"] == lock,
            "wrong runtime directory or manifest")
    require(row["loaded"] == {role: entry["sha256"] for role, entry in pack["entries"].items()},
            "runtime shader payload mismatch")
    require(row["target"] == [2560, 1440, 1] and row["frames"] == reference["frames"] + 6
            and integers(row["baseline"], 5) and row["baseline"] == row["settled"],
            "target, frame count or teardown mismatch")
    times = [row["load_ns"], row["create_commands_ns"], row["creation_frame_ns"]]
    times.extend(draw["frame_ns"] for draw in row["draws"])
    require(all(type(n) is int and n > 0 for n in times), "invalid shader or frame timing")
    require(len(row["draws"]) == 2, "expected first and warm draws")
    for draw, ramp in zip(row["draws"], (RAMP, RAMP[::-1])):
        require(draw["submissions"] == 2 and len(draw["bgra"]) == len(ramp),
                "expected textured and presentation passes")
        for pixel, value in zip(draw["bgra"], ramp):
            require(len(pixel) == 4 and pixel[3] == 255 and
                    all(type(c) is int and abs(c - value) <= 1 for c in pixel[:3]),
                    f"expected neutral {value} ± 1, got {pixel}")
