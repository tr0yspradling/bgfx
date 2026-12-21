"""FRAME-02. Frozen top-left pixel observations, independent of the mesh builder."""

import math
import struct
import zlib

# BGRA8 capture, RGB expectations after T06 luminance compression and sRGB.
PANEL = (33, 52, 74)
WHITE = (188, 188, 188)
MINT = (89, 197, 157)
BLACK = (0, 0, 0)
GLYPHS = {
    "A": (-675, 405, (224, 98, 65),  ["01110", "10001", "10001", "11111", "10001", "10001", "10001"]),
    "B": (675, 405, (47, 186, 203),  ["11110", "10001", "10001", "11110", "10001", "10001", "11110"]),
    "C": (-675, -405, (203, 167, 28), ["01111", "10000", "10000", "10000", "10000", "10000", "01111"]),
    "D": (675, -405, (155, 84, 232), ["11110", "10001", "10001", "10001", "10001", "10001", "11110"]),
}


def expected(width, reflected):
    # 90 degree vertical FoV, square pixels. 720 px per unit at distance 1.
    # Plane at -8, corners (+/-9, +/-6), label centres (+/-7.5, +/-4.5).
    if width not in (2560, 3440):
        raise ValueError("unexpected width")

    def screen(x, y):
        return [width // 2 + (-x if reflected else x), 720 - y]

    samples = {}

    def sample(name, x, y, rgb):
        samples[name] = dict(xy=screen(x, y), rgb=rgb)

    for name, (x, y, color, rows) in GLYPHS.items():
        sample(name, x - 90, y + 90, color)
        for j, row in enumerate(rows):
            for i, bit in enumerate(row):
                sample(f"{name}-{i}-{j}", x + 18*(i-2), y - 18*(j-3), BLACK if bit == "1" else color)

    # Near triangle (0,-180),(180,270),(360,-180) precedes far
    # (180,-270),(360,180),(540,-270). Both cover (270,-90).
    sample("near", 135, 0, (228, 70, 140))
    sample("overlap", 270, -90, (228, 70, 140))
    sample("far", 405, -90, (209, 153, 25))
    sample("front", -180, 405, WHITE)
    sample("reverse", 180, 405, PANEL)
    sample("tip", 945, 0, WHITE)
    sample("tail", -945, 0, BLACK)
    # Near = 1, far = 10. At d=0.9, -0.12346 passes an erroneous [-1,1] test.
    for x, distance, color in [(-450, 0.9, BLACK), (-150, 1.1, WHITE),
                               (150, 9, WHITE), (450, 11, BLACK)]:
        sample(f"clip-{distance}", x, -630, color)
    return dict(width=width, height=1440, reflected=reflected, samples=samples,
                center=screen(-360, 0), diameter=360, tolerance_px=1, tolerance_rgb=1)


def measure(data, width, reflected):
    plan = expected(width, reflected)
    if len(data) != width * 1440 * 4:
        raise ValueError("wrong BGRA capture length")

    def rgba(x, y):
        offset = (y * width + x) * 4
        b, g, r, a = data[offset:offset+4]
        return r, g, b, a

    def matches(pixel, color):
        return pixel[3] == 255 and max(abs(a-b) for a, b in zip(pixel, color)) <= 1

    failures, observed = [], {}
    for name, case in plan["samples"].items():
        pixel = rgba(*case["xy"])
        observed[name] = pixel
        if not matches(pixel, case["rgb"]):
            failures.append(f"{name} {case['xy']} expected {case['rgb']}, got {pixel}")

    # Sweep a full turn. Check the entire radius, including background beyond
    # the rim, to reject holes, an ellipse, a square or a displaced disk.
    cx, cy = plan["center"]
    radii = []
    for i in range(64):
        angle = i * math.tau / 64
        radius = 0
        for d in range(201):
            x = math.floor(cx + d * math.cos(angle))
            y = math.floor(cy + d * math.sin(angle))
            inside = matches(rgba(x, y), MINT)
            if inside:
                radius = d
            if (d <= 178 and not inside) or (d >= 182 and inside):
                failures.append(f"circle ray {i} at {x},{y}")
                break
        radii.append(radius)
    diameters = []
    for dx, dy in [(1, 0), (0, 1)]:
        diameters.append(sum(matches(rgba(cx + dx*i, cy + dy*i), MINT) for i in range(-200, 200)))
    if max(abs(v - 360) for v in diameters) > 1 or abs(diameters[0] - diameters[1]) > 1:
        failures.append(f"circle diameters {diameters}")
    if failures:
        raise ValueError("\n".join(failures))
    return dict(samples_rgba=observed, diameters=diameters, last_inside_px=radii)


def save_png(path, data, width):
    """Store callback bytes losslessly without an external image library."""
    def chunk(tag, payload):
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload))

    stride = width * 4
    rows = bytearray()
    for start in range(0, len(data), stride):
        row = bytearray(data[start:start+stride])
        row[0::4], row[2::4] = row[2::4], row[0::4]
        rows.append(0)
        rows.extend(row)
    header = struct.pack(">IIBBBBB", width, 1440, 8, 6, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
