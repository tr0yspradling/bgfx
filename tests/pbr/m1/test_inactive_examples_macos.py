"""Offline negative controls for M1-T11 stock example replay."""

import unittest

from inactive_examples_macos import check_image, check_session, compare_trace, counter


class ExampleControls(unittest.TestCase):
    def test_strict_device(self):
        fields = dict(supported=[0, 5], requested=5, fallback=0, renderer=5,
                      vendor=0x106b, device=1009, shutdown=1, init=1, exit=0)
        check_session(fields, 1009)
        for field, bad in dict(supported=[0], requested=11, fallback=1, renderer=0,
                               vendor=0, device=1008, shutdown=0, init=2, exit=1).items():
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_session({**fields, field: bad}, 1009)

    def test_trace(self):
        old = "2026-12-19 12:34:56.123 example-01-cubesDebug[2:3] ../../../src/bgfx.cpp (123): BGFX Shutdown complete.\n"
        new = old.replace("[2:3]", "[4:5]")
        compare_trace(old, new)
        compare_trace(old, new.replace(".123 ", ".123456-0500 ") + "\n")
        for actual in ("", new + new, new + "device lost", new.replace("complete", "failed")):
            with self.subTest(actual=actual), self.assertRaises(ValueError):
                compare_trace(old, actual)
        with self.assertRaises(ValueError):
            compare_trace("", "hidden initialization")

    def test_only_known_metal_cache_message(self):
        warning = "flock failed to lock list file (/var/folders/test/com.apple.metal/1/functions.list): errno = 35"
        self.assertEqual(compare_trace("", warning), 1)
        extra = {}
        numbered = warning.replace("functions.", "functions1.")
        self.assertEqual(compare_trace("", warning + "\n" + numbered, extra), 1)
        self.assertEqual(extra, {"functions1.list": 1})
        for invalid in (numbered.replace("35", "5"), warning.replace("functions.", "functionsOther.")):
            with self.assertRaises(ValueError):
                compare_trace("", invalid, {})
        with self.assertRaises(ValueError):
            compare_trace("", warning.replace("35", "5"))

    def test_unknown_glyph_is_not_masked(self):
        with self.assertRaisesRegex(ValueError, "unrecognized GPU memory glyph"):
            counter(bytes(1280*720*4 + 18), "18-ibl")

    def test_changed_image(self):
        with self.assertRaises(ValueError):
            check_image("00" * 32, "11" * 32)


if __name__ == "__main__":
    unittest.main()
