"""FRAME-04. Native measurements, independent of host pass/fail and presentation."""

import csv
import math
import struct

from renderer_macos import require
from targets_macos import integers


PHASES = [(2560, 1440, 2), (1280, 720, 1), (3440, 1440, 2)]
CONTROLS = ("duplicate", "foreign", "stale", "late", "missing_variant", "second_allocation",
            "rollback", "suspended", "minimized", "restored", "borrowed", "partial_pair", "target_generation", "destroyed")
HEADER = ("cycle epoch width height points_w points_h scale metal_width metal_height color depth framebuffer"
          " submitted ready accessed gray white bright").split() + list(CONTROLS)


def check_phase(phase, index, frames):
    w, h, scale = PHASES[index]
    for key, expected in (("size", [w, h]), ("points", [w//scale, h//scale]),
                          ("drawable", [w, h]), ("stats", [w, h])):
        require(integers(phase[key], 2) and phase[key] == expected, f"{key} mismatch at width {w}")
    require(phase["scale"] == scale and phase["backing"] == 2
            and type(phase["scale"]) in (int, float), "invalid drawable scale")
    target = phase["handles"]
    require(integers(target, 3, 65535) and target[0] != target[1]
            and integers(phase["bound"], 2) and phase["bound"] == target[:2], "attachment mismatch")
    submitted, ready, accessed = phase["read"]
    require(integers(phase["read"], 3, 1 << 32) and submitted in frames and ready in frames
            and accessed in frames and submitted < ready <= accessed, "incomplete read")
    views = [21, 20] if index == 2 else [20, 21]
    expected = [[v, 0 if v == 25 else 2, 1] for v in (*views, 23, 25, 30, 40, 50)]
    require(phase["profile"] == expected and all(integers(v, 3) for v in phase["profile"]),
            "expected mixed views and a separate blit")
    require(len(phase["linear"]) == 3 and len(phase["display"]) == 7, "missing samples")
    actual = []
    for words, value in zip(phase["linear"], (0.18, 1, 4)):
        require(integers(words, 4), "invalid half-float data")
        pixel = struct.unpack("<4e", struct.pack("<4H", *words))
        for channel, ref in zip(pixel, (value, value, value, 1)):
            require(math.isfinite(channel) and abs(channel-ref) <= max(0.001, 0.002*ref), "linear patch")
        actual.append(pixel[0])
    # BGRA. Gray patches, near rose, green over amber or behind it, UI cross, untouched corner.
    expected = [[v]*3 for v in (109, 188, 231)] + [[140, 70, 228],
                [25, 153, 209] if index == 2 else [0, 201, 0], [255]*3, [0, 255, 0]]
    for pixel, want in zip(phase["display"], expected):
        require(integers(pixel, 4, 256) and pixel[3] == 255
                and all(abs(a-b) <= 1 for a, b in zip(pixel, want)), f"display {pixel} vs {want}")
    return [w, h, *phase["points"], scale, *phase["stats"], *target, submitted, ready, accessed, *actual]


def validate_cycles(doc, count):
    require(type(count) is int and count > 0 and len(doc.get("cycles", [])) == count,
            "missing lifecycle sequence")
    ids = doc["frame_ids"]
    require(integers(ids, len(ids), 1 << 32) and ids and ids == list(range(ids[0], ids[0]+len(ids))),
            "hidden or missing frame")
    require(integers(doc["baseline"], 11) and integers(doc["settled"], 11)
            and doc["baseline"] == doc["settled"], "leaked resources")
    require(integers(doc["host"], 11), "invalid host resources")
    rows, epochs, last = [], set(), -1
    for i, cycle in enumerate(doc["cycles"]):
        epoch = cycle["epoch"]
        require(type(epoch) is int and epoch > 0 and epoch not in epochs, "repeated context epoch")
        epochs.add(epoch)
        require(cycle["index"] == i and integers(cycle["settled"], 11)
                and cycle["settled"] == doc["host"], f"cycle {i} did not settle")
        for key, state, mini in (("mini_event", "mini_window", True), ("restore_event", "restore_window", False)):
            event = cycle.get(key)
            require(integers(event, 2) and event[0] > 0 and event[1] == 1,
                    f"cycle {i} missing window notification {key}")
            window = cycle.get(state)
            require(isinstance(window, dict) and window.get("miniaturized") is mini
                    and window.get("visible") is (not mini) and type(window.get("active_space")) is bool
                    and (mini or window["active_space"])
                    and type(window.get("disabled_checks")) is int and window["disabled_checks"] >= 0,
                    f"cycle {i} invalid AppKit window state {state}")
        for key in CONTROLS:
            require(cycle.get(key) is True, f"cycle {i} failed {key}")
        require(len(cycle["phases"]) == len(PHASES), "missing phase")
        for j, phase in enumerate(cycle["phases"]):
            token = phase.get("target_ref")
            require(integers(token, 2, 1 << 64) and token == [epoch, j+1], "target generation")
            values = check_phase(phase, j, ids)
            require(phase["read"][0] > last, "reused capture")
            last = phase["read"][2]
            rows.append([i, epoch, *values, *(cycle[k] for k in CONTROLS)])
    return rows


def save_cycles(doc, count, destination):
    require(count >= 100, "FRAME-04 requires at least 100 cycles")
    rows = validate_cycles(doc, count)
    with destination.open("x", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(HEADER)
        writer.writerows(rows)
