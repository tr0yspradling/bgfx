"""Small offline controls. Does not launch examples, write into Git or require a GPU."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import baseline
import shader_check
import smoke
import windows


class Controls(unittest.TestCase):
    def test_commit_on_top_of_the_pin_may_only_add_the_harness(self):
        def query(*args):
            return "\n".join(delta) if args[0] == "diff" else ""
        delta = ["tests/pbr/m0/README.md", "tests/pbr/m0/consumer/main.cpp"]
        baseline.verify_revision("bgfx", "a" * 40, query)
        with self.assertRaises(RuntimeError):
            baseline.verify_revision("bx", "a" * 40, query)
        for path in ("src/bgfx.cpp", "tests/pbr/m00/file", "LICENSE"):
            delta = [path, "tests/pbr/m0/README.md"]
            with self.assertRaises(RuntimeError):
                baseline.verify_revision("bgfx", "a" * 40, query)

    def test_output_id(self):
        for value in ("", "../new", "..", r"a\b", "a:b", "foo/" + "bar", "a" * 25):
            with self.assertRaises(RuntimeError):
                baseline.run_dir(value)
        self.assertEqual(baseline.run_dir("test-1").name, "test-1")

    def test_gate_rejects_unreviewed_inputs(self):
        def fake(repo, *args):
            key = args[0]
            if key == "status":
                return change
            if key == "rev-parse":
                return {"--show-toplevel": str(baseline.ROOT / repo) + "\ntrue", "HEAD": revision,
                        "--is-shallow-repository": shallow}[args[1]]
            return ""

        with patch.object(baseline, "git", side_effect=fake):
            pin = baseline.PINS["bgfx"]
            for revision, shallow, change, reason in (
                    (pin, "true", "", "full history"),
                    ("1"*40, "false", "", "expected"),
                    (pin, "false", " M src/bgfx.cpp", "unexpected changes")):
                with self.assertRaisesRegex(RuntimeError, reason):
                    baseline.verify()

    def test_static_map_rejects_zero_and_two_definitions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.map"
            lines = [f" 0001:00000120 {symbol} 0000000000001234 f a.obj\n" for symbol in baseline.CORE]
            path.write_text("".join(lines))
            self.assertEqual(windows.check_map(path), dict.fromkeys(baseline.CORE, 1))
            for bad in (lines[1:], lines + lines[:1]):
                path.write_text("".join(bad))
                with self.assertRaises(RuntimeError):
                    windows.check_map(path)

    def test_cpp_map_excludes_debug_labels_and_checks_library(self):
        lines = [f" 0001:00000001 ?{name}@bgfx@@YAIXZ 0000000001234567 f   bgfxDebug:amalgamated.obj"
                 for name in ("init", "frame", "shutdown")]
        lines.append(" 0003:00000021 ?init@bgfx@@YAIXZ$rtcName 000000000123aaa0     bgfxDebug:amalgamated.obj")
        self.assertEqual(sorted(smoke.windows_symbols("\n".join(lines), "bgfxDebug")), ["frame", "init", "shutdown"])
        with self.assertRaises(RuntimeError):
            smoke.windows_symbols("\n".join(lines), "bgfxRelease")

    def test_shader_stage_inside_container(self):
        def shader(data):
            return b"VSH\x0e" + bytes(18) + struct.pack("<I", len(data)) + data + bytes(4)
        legacy = b"DXBC" + bytes(20) + struct.pack("<III", 48, 1, 36) + b"SHEX" + bytes(8)
        with self.assertRaises(RuntimeError):
            shader_check.profile(shader(legacy), "dxil", "vs")
        words = (0x07230203, 0x10000, 0, 8, 0, (5 << 16) | 15, 0, 2, 0x6e69616d, 0)
        self.assertEqual(shader_check.profile(shader(struct.pack("<10I", *words)), "spirv", "vs"),
                         "SPIR-V 1.0 vertex")
        for model in (4, 5):
            data = struct.pack("<10I", *words[:6], model, *words[7:])
            with self.assertRaises(RuntimeError):
                shader_check.profile(shader(data), "spirv", "vs")

    def test_count_growth_fails(self):
        lines = [f"cycles={i} live_indices=3 initial_indices=3" for i in range(0, 1001, 100)]
        self.assertEqual(len(smoke.check_cycles(lines, 100)), 11)
        with self.assertRaisesRegex(RuntimeError, "handle growth"):
            smoke.check_cycles(lines[:-1] + ["cycles=1000 live_indices=4 initial_indices=3"], 100)


if __name__ == "__main__":
    unittest.main()
