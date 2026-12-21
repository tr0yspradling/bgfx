"""FRAME-03. Target evidence must distinguish preflight, rollback and reuse."""

import unittest

from targets_macos import validate_targets


def fixture():
    old, new = [6, 7, 1], [8, 9, 2]
    small, wide = [2560, 1440, 1], [3440, 1440, 1]
    rows = []

    def add(name, status, color=wide, depth=wide, events=None, active=old):
        rows.append(dict(name=name, color=color, depth=depth, status=status,
                         events=events or [], active=active))

    add("initial", "ok", small, small, ["color:6", "depth:7", "valid", "framebuffer:1"])
    add("width", "size", depth=[3441, 1440, 1])
    add("height", "size", depth=[3440, 1439, 1])
    add("zero", "suspended", [0, 1440, 1], [0, 1440, 1])
    add("over-limit", "size", [16385, 1440, 1], [16385, 1440, 1])
    add("mixed-samples", "samples", depth=[3440, 1440, 2])
    add("unsupported-samples", "samples", [3440, 1440, 3], [3440, 1440, 3])
    add("multisampled", "samples", [3440, 1440, 2], [3440, 1440, 2])
    add("no-sampling", "unsupported-color")
    add("no-rendering", "unsupported-color")
    add("no-depth", "unsupported-depth")
    add("first-allocation", "color-failed", events=["color:failed"])
    add("invalid-pair", "incompatible", events=["color:8", "depth:9", "invalid", "-depth:9", "-color:8"])
    add("framebuffer-allocation", "framebuffer-failed",
        events=["color:10", "depth:11", "valid", "framebuffer:failed", "-depth:11", "-color:10"])
    add("second-allocation", "depth-failed", events=["color:12", "depth:failed", "-color:12"])
    add("replacement", "ok", events=["color:8", "depth:9", "valid", "framebuffer:2",
                                     "-framebuffer:1", "-depth:7", "-color:6"], active=new)

    def measure(active, size, clear, level):
        return dict(active=active, extent=size[:2], red=clear, pixel_bgra=[level]*3 + [255],
                    attached=active[:2], counts=[6, 2])

    return dict(caps=dict(limits=dict(maxTextureSize=16384, maxFBAttachments=8),
                          formats=dict(RGBA16F=0x1001, D24S8=0x1000)),
                targets=dict(texture_checks=dict(sampling=True, color_rt=True, depth_rt=True),
                             cases=rows, baseline=[4, 1], settled=[4, 1],
                             samples=[measure(old, small, 1, 32), measure(old, small, 4, 128),
                                      measure(new, wide, 2, 64)],
                             teardown=["-framebuffer:2", "-depth:9", "-color:8"]))


class TargetTests(unittest.TestCase):
    def test_complete(self):
        validate_targets(fixture())

    def test_missing_or_false_evidence(self):
        for path, value in (
            ("caps.formats.RGBA16F", 1), ("caps.formats.RGBA16F", 4096),
            ("caps.formats.D24S8", 1), ("caps.limits.maxFBAttachments", 0),
            ("caps.limits.maxTextureSize", 2048),
            ("targets.texture_checks.sampling", False), ("targets.texture_checks.color_rt", False),
            ("targets.texture_checks.depth_rt", False), ("targets.texture_checks.depth_rt", 1),
            ("targets.cases", []), ("targets.cases.0.active", [6, 6, 1]),
            ("targets.cases.0.events", ["color:6", "depth:7", "framebuffer:1"]),
            ("targets.cases.1.depth", [3440, 1440, 1]), ("targets.cases.2.status", "ok"),
            ("targets.cases.3.events", ["color:17"]), ("targets.cases.4.status", "ok"),
            ("targets.cases.5.depth", [3440, 1440, 1]), ("targets.cases.6.status", "ok"),
            ("targets.cases.7.name", "mixed-samples"), ("targets.cases.8.status", "ok"),
            ("targets.cases.9.status", "ok"), ("targets.cases.10.status", "ok"),
            ("targets.cases.11.events", []), ("targets.cases.12.events.2", "valid"),
            ("targets.cases.13.events.4", "-depth:7"), ("targets.cases.14.events", []),
            ("targets.cases.14.events.2", "-color:6"), ("targets.cases.14.active", [12, 7, 1]),
            ("targets.cases.14.events", ["color:12", "depth:failed", "-color:12", "-color:12"]),
            ("targets.cases.14.events", ["color:6", "depth:failed", "-color:6"]),
            ("targets.cases.15.events.4", "-depth:7"), ("targets.samples", []),
            ("targets.samples.0.pixel_bgra", [0, 0, 0, 255]),
            ("targets.samples.1.active", [8, 9, 2]), ("targets.samples.1.red", 1),
            ("targets.samples.1.pixel_bgra", [32, 32, 32, 255]),
            ("targets.samples.1.attached", [6, 9]), ("targets.samples.1.counts", [7, 2]),
            ("targets.samples.2.extent", [2560, 1440]), ("targets.settled", [5, 1]),
            ("targets.teardown", ["-color:8", "-depth:9", "-framebuffer:2"]),
        ):
            row = fixture()
            keys = path.split(".")
            obj = row
            for key in keys[:-1]:
                obj = obj[int(key) if key.isdigit() else key]
            obj[int(keys[-1]) if keys[-1].isdigit() else keys[-1]] = value
            with self.subTest(path=path, value=value), self.assertRaises(ValueError):
                validate_targets(row)


if __name__ == "__main__":
    unittest.main()
