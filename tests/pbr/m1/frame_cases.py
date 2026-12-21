"""FRAME-02 mixed draws. Fixed screen coordinates and bgfx call expectations."""

from orientation_cases import BLACK, PANEL, expected, measure, save_png
from renderer_macos import require
from run import sha256
from targets_macos import integers


# Distance 3 crosses behind rose (2), in front of amber (4) and the panel (8).
# At 9 only the end beyond the arrow survives. Keep T07's probes untouched.
CASES = {
    "crossing-scene-first": (3, [20, 21]),
    "crossing-host-first": (3, [21, 20]),
    "behind-scene-first": (9, [20, 21]),
    "behind-host-first": (9, [21, 20]),
}
ROSE, AMBER = (228, 70, 140), (209, 153, 25)
GREEN, RAW_GREEN, WHITE = (0, 201, 0), (0, 255, 0), (255, 255, 255)


def mixed_cases(width):
    frames = {}
    for name, (distance, order) in CASES.items():
        x = width // 2
        crossing = distance == 3
        # A green strip spans dx [90,1120), y [750,795). Only the strip
        # passes through presentation. The opaque UI uses display endpoints.
        samples = {
            "rose-over-strip": (x+180, 772, ROSE),
            "amber-overlap": (x+405, 772, GREEN if crossing else AMBER),
            "panel-overlap": (x+680, 772, GREEN if crossing else PANEL),
            "exposed-end": (x+1110, 772, GREEN),
            "strip-limit": (x+1122, 772, BLACK),
            "uncovered-amber": (x+405, 810, AMBER),
            "overlay-center": (x+572, 772, WHITE),
            "overlay-top": (x+572, 737, WHITE),
            "overlay-bottom": (x+572, 807, WHITE),
            "overlay-left": (x+534, 772, WHITE),
            "overlay-right": (x+610, 772, WHITE),
            "overlay-gap": (x+600, 744, PANEL),
            "host-corner": (32, 28, RAW_GREEN),
            "host-opposite": (63, 43, RAW_GREEN),
            "outside-left": (31, 35, BLACK),
            "outside-right": (64, 35, BLACK),
            "outside-top": (48, 27, BLACK),
            "outside-bottom": (48, 44, BLACK),
        }
        frames[name] = dict(distance=distance, order=order + [30, 40, 50], samples=samples)
    return dict(scene=expected(width, False), frames=frames)


def sample_mixed(data, width, name):
    require(len(data) == width * 1440 * 4, "wrong BGRA capture length")
    values, errors = {}, []
    for tag, (x, y, rgb) in mixed_cases(width)["frames"][name]["samples"].items():
        i = 4 * (y * width + x)
        b, g, r, a = data[i:i+4]
        values[tag] = (r, g, b, a)
        if a != 255 or any(abs(c-v) > 1 for c, v in zip((r, g, b), rgb)):
            errors.append(f"{tag} at {x},{y} expected {rgb}, got {values[tag]}")
    require(not errors, "\n".join(errors))
    return values


def check_trace(row):
    # Four T04 selection frames, one creation, four mixed, three retirement.
    ids = row.get("frame_ids")
    require(integers(ids, 12, 1 << 32) and row["frames"] == len(ids)
            and ids == list(range(ids[0], ids[0] + 12)), "missing or extra host frame")
    require(len(row["draws"]) == 4, "expected four mixed frames")
    handles = row["attachments"]
    require(integers(handles, 3, 65535) and handles[0] != handles[1], "invalid shared attachments")
    color, depth, fb = handles
    require(integers(row["bound_textures"], 2) and row["bound_textures"] == [color, depth],
            "wrong HDR or depth attachment")
    atlas, strip, texture, present = row["resources"]
    require(integers(row["resources"], 4, 65535) and len({color, depth, atlas, strip}) == 4
            and texture != present, "aliased inputs or programs")
    # Per draw: vertex count, RGBA and depth/cull state, texture, program.
    # View 50 is preconfigured by the application and submitted before world
    # draws. It must still execute last, outside their scissor rectangles.
    inputs = {
        20: [417, 0x600000002f, atlas, texture],
        21: [6, 0x400000001f, strip, texture],
        30: [3, 15, color, present],
        40: [12, 15, atlas, texture],
        50: [3, 15, strip, texture],
    }
    for i, (name, (distance, world)) in enumerate(CASES.items()):
        draw = row["draws"][i]
        require(draw["case"] == name and draw["distance"] == distance
                and draw["frame_id"] == ids[i+5], f"{name}: wrong frame")
        require(draw["registry_id"] == row["adapter"]["registry_id"], f"{name}: device changed")
        order = world + [30, 40, 50]
        require(draw["submissions"] == 5 and draw["profile"] == [[v, 2, 1] for v in order]
                and all(integers(item, 3) for item in draw["profile"]),
                f"{name}: wrong executed views or draw counts")
        commands = draw["commands"]
        require([c["view"] for c in commands] == [50, *world, 30, 40], f"{name}: submission order")
        for command in commands:
            view = command["view"]
            require(all(type(command[k]) is int for k in
                        ("view", "fb", "clear", "discard", "vertices", "state", "texture", "program")),
                    f"{name}: non-integer command argument")
            require(command["fb"] == (fb if view in world else 65535), f"{name}: framebuffer")
            require(command["clear"] == (3 if view == world[0] else 0), f"{name}: clear")
            require(command["discard"] == 255 and command["scissor"] is (view == world[0])
                    and [command[k] for k in ("vertices", "state", "texture", "program")] == inputs[view],
                    f"{name}: draw state in view {view}")


def mixed_captures(evidence, cwd, width, report):
    images = report["captures"][str(width)] = {}
    errors, hashes = [], {}
    for name, (distance, _) in CASES.items():
        image = images[name] = {}
        try:
            data = (cwd / f"{name}.bgra").read_bytes()
            require(len(data) == width * 1440 * 4, "expected packed BGRA8")
            png = evidence / f"mixed-{width}-{name}.png"
            save_png(png, data, width)
            image.update(file=png.name, sha256=sha256(png))
            image["samples_rgba"] = sample_mixed(data, width, name)
            image["scene"] = measure(data, width, False)
            require(hashes.setdefault(distance, image["sha256"]) == image["sha256"],
                    "image changed with draw order")
        except (OSError, ValueError) as exc:
            image["error"] = str(exc)
            errors.append(f"{name}: {exc}")
    require(not errors, "\n".join(errors))
