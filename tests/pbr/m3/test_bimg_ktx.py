"""Controls for the fixed M3-T02 marker layout, independent of bimg."""
import unittest
import bimg_ktx as ktx


class LayoutTests(unittest.TestCase):
    def test_controls(self):
        for case in ktx.CASES:
            blob = ktx.fixture(*case)
            self.assertEqual([], ktx.differences(blob, *case))
            self.assertIn("length", ktx.differences(blob[:-1], *case))
            changed = bytearray(blob)
            changed[56] += 1
            self.assertIn("levels", ktx.differences(changed, *case))
            changed = bytearray(blob)
            changed[16:28] = bytes(4) + bytes([1, 0, 0, 0]) + bytes(4)
            self.assertEqual(["type", "type_size", "format"], ktx.differences(changed, *case))
            if case[2] == 6:
                size = case[0]**2 * 8
                swapped = bytearray(blob)
                swapped[68:68+2*size] = blob[68+size:68+2*size] + blob[68:68+size]
                self.assertIn("payload", ktx.differences(swapped, *case))
            if case[1] > 1:
                changed = bytearray(blob)
                offset = 68 + size*6 + 4
                changed[offset:offset+8] = blob[68:76]
                self.assertIn("payload", ktx.differences(changed, *case))
