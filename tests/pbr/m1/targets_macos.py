"""Independent checks for FRAME-03 target requests, ownership and sampled pixels."""

from renderer_macos import require


def integers(values, count, bound=65536):
    return (isinstance(values, list) and len(values) == count
            and all(type(v) is int and 0 <= v < bound for v in values))


def releases(handles):
    color, depth, fb = handles
    return [f"-framebuffer:{fb}", f"-depth:{depth}", f"-color:{color}"]


def check_events(events, status, old, active):
    """Verify each acquired reference is either published or released once."""
    if status == "ok":
        c, d, fb = active
        require(integers(active, 3, 65535) and c != d, "invalid target handles")
        expected = [f"color:{c}", f"depth:{d}", "valid", f"framebuffer:{fb}"]
        if old:
            require(not set(old[:2]).intersection(active[:2]) and fb != old[2],
                    "recycled a live handle")
            expected += releases(old)
    else:
        require(active == old, "lost the original target")
        expected = []
        if status == "color-failed":
            expected = ["color:failed"]
        elif status in ("depth-failed", "incompatible", "framebuffer-failed"):
            def temporary(index):
                handle = int(events[index].split(":")[1])
                require(0 <= handle < 65535 and handle not in old[:2], "invalid temporary handle")
                return handle

            c = temporary(0)
            expected = [f"color:{c}"]
            if status == "depth-failed":
                expected += ["depth:failed"]
            else:
                d = temporary(1)
                require(c != d, "duplicate temporary handle")
                expected += [f"depth:{d}"]
                expected += ["invalid"] if status == "incompatible" else ["valid", "framebuffer:failed"]
                expected += [f"-depth:{d}"]
            expected += [f"-color:{c}"]
    require(events == expected, f"{status} expected {expected}, got {events}")


def check_cases(cases, limit):
    small, wide = [2560, 1440, 1], [3440, 1440, 1]
    zero, over = [0, 1440, 1], [limit + 1, 1440, 1]
    two, three = [3440, 1440, 2], [3440, 1440, 3]
    expected = [
        ("initial", "ok", small, small),
        ("width", "size", wide, [3441, 1440, 1]),
        ("height", "size", wide, [3440, 1439, 1]),
        ("zero", "suspended", zero, zero),
        ("over-limit", "size", over, over),
        ("mixed-samples", "samples", wide, two),
        ("unsupported-samples", "samples", three, three),
        ("multisampled", "samples", two, two),
        ("no-sampling", "unsupported-color", wide, wide),
        ("no-rendering", "unsupported-color", wide, wide),
        ("no-depth", "unsupported-depth", wide, wide),
        ("first-allocation", "color-failed", wide, wide),
        ("invalid-pair", "incompatible", wide, wide),
        ("framebuffer-allocation", "framebuffer-failed", wide, wide),
        ("second-allocation", "depth-failed", wide, wide),
        ("replacement", "ok", wide, wide),
    ]
    require(len(cases) == len(expected), "incomplete case list")
    old = None
    for (name, status, color, depth), case in zip(expected, cases):
        require((case["name"], case["status"], case["color"], case["depth"]) ==
                (name, status, color, depth) and integers(case["color"], 3, 2**32)
                and integers(case["depth"], 3, 2**32) and integers(case["active"], 3, 65535),
                f"incorrect {name} request, result or handles")
        check_events(case["events"], status, old, case["active"])
        old = case["active"]
    return cases[0]["active"], old


def validate_targets(row):
    try:
        formats, limits = row["caps"]["formats"], row["caps"]["limits"]
        # Native 2D sampling (0x1) and framebuffer (0x1000) at the reviewed pin.
        require(formats["RGBA16F"] & 0x1001 == 0x1001 and formats["D24S8"] & 0x1000
                and limits["maxTextureSize"] >= 3440 and limits["maxFBAttachments"] > 0,
                "insufficient target capabilities")
        data = row["targets"]
        require(all(data["texture_checks"][key] is True for key in ("sampling", "color_rt", "depth_rt")),
                "missing texture validation")
        first, last = check_cases(data["cases"], limits["maxTextureSize"])
        require(data["teardown"] == releases(last), "incorrect final release order")
        baseline = data["baseline"]
        require(integers(baseline, 2) and integers(data["settled"], 2) and data["settled"] == baseline,
                "target handles did not settle")
        live = [baseline[0] + 2, baseline[1] + 1]
        expected = [(first, 2560, 1), (first, 2560, 4), (last, 3440, 2)]
        for (handles, width, red), sample in zip(expected, data["samples"], strict=True):
            require(integers(sample["active"], 3) and sample["active"] == handles
                    and integers(sample["attached"], 2) and sample["attached"] == handles[:2]
                    and sample["extent"] == [width, 1440] and integers(sample["counts"], 2)
                    and sample["counts"] == live, "wrong live attachments or resource counts")
            require(type(sample["red"]) in (int, float) and sample["red"] == red
                    and integers(sample["pixel_bgra"], 4, 256)
                    and sample["pixel_bgra"] == [32 * red] * 3 + [255], f"sampling failed at red={red}")
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise ValueError(f"incomplete target evidence: {exc}") from exc
