"""Synthetic host controls and optional compile-only smoke test. Never opens a window."""

import copy
import json
from pathlib import Path
import sys
import unittest

from sample_macos import build_sample, validate_host


IDENTITY = dict(build_id="a"*64, commit="b"*40, compatibility="pbr-1/bgfx-178/shader-14/environment-0/asset-0")
REPORT = dict(package=IDENTITY, hardware=dict(model="Apple M3 Max"),
              inventory=dict(default=dict(registry_id=100)))
HOST = dict(**IDENTITY, requested="Metal", actual="Metal", supported=["Noop", "Metal"],
            fallback=False, device="Apple M3 Max", registry=100, vendor=0x106b, family=1004,
            init_count=1, shutdown_count=1, frame_ids=[1, 2, 3], device_healthy=True,
            success=True, flags=0, color_space=5,
            caps=dict(supported=1, max_views=51, max_texture=8192, max_samplers=16,
                      rgba16f=0x1001, rgba32f=1, d24s8=0x1000, origin_bottom=False,
                      homogeneous=False, format=80))


class HostTests(unittest.TestCase):
    def test_valid(self):
        validate_host(HOST, REPORT)

    def test_missing_fields(self):
        for key in HOST:
            doc = HOST.copy()
            del doc[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_host(doc, REPORT)

    def test_host_controls(self):
        mutations = dict(build_id="0"*64, commit="0"*40, compatibility="pbr-0",
                         requested="Noop", actual="Noop", supported=["Noop"], fallback=0,
                         device="Other", registry=101, vendor=0, family=1003, init_count=True,
                         shutdown_count=2, success=False, device_healthy=False, flags=1, color_space=2)
        for key, value in mutations.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_host({**HOST, key: value}, REPORT)

    def test_bad_frames(self):
        for ids in (None, [], [False], [0, 2], [1, 1], [-1], [1 << 32]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                validate_host({**HOST, "frame_ids": ids}, REPORT)

    def test_bad_caps(self):
        for key, value in dict(supported=0, max_views=50, max_texture=0, max_samplers=0,
                               rgba16f=1, d24s8=1, rgba32f=-1, origin_bottom=True,
                               homogeneous=0, format=81).items():
            bad = copy.deepcopy(HOST)
            bad["caps"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_host(bad, REPORT)


class CompileTests(unittest.TestCase):
    args = None

    def test_spaces(self):
        if not self.args:
            self.skipTest("supply package and a fresh evidence folder")
        package, root = self.args
        root.mkdir(parents=True)
        source = root / "test host.mm"
        host = Path(__file__).resolve().parents[3] / "examples/pbr-common/metal_host.h"
        source.write_text(f'#include "{host}"\n'
                          'static_assert(sizeof(SAMPLE_LABEL) == sizeof("two words"));\n'
                          'int main() { MetalHost host; return host.identify() ? 0 : 1; }\n')
        report = {}
        probe = build_sample(root / "sample build", package, source, report, {"SAMPLE_LABEL": "two words"})
        (root / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        self.assertTrue(probe.is_file())
        self.assertEqual(len(report["probe_sha256"]), 64)
        for suffix in ("test host.mm", "metal_host.h", "bgfx/bgfx.h", "bgfx/pbr.h"):
            self.assertTrue(any(name.endswith(suffix) for name in report["source_sha256"]), suffix)
        with self.assertRaises(ValueError):
            build_sample(root / "spoof", package, source, {}, {"PBR_EXPECT_BUILD": "wrong"})


if __name__ == "__main__":
    if len(sys.argv) > 2 and not sys.argv[1].startswith("-"):
        CompileTests.args = [Path(sys.argv.pop(1)) for _ in range(2)]
    unittest.main()
