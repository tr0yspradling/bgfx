"""FRAME-03 tests. A screenshot alone or a successful blit cannot prove linear HDR."""

import math
import struct
import unittest

from hdr_cases import check_read, check_sample


class LinearChecks(unittest.TestCase):
    def test_clamping_early_access_and_double_transfer_are_failures(self):
        for value, stored, display in [(0.18, 0x31c3, 109), (1, 0x3c00, 188), (4, 0x4400, 231)]:
            raw = struct.pack("<4H", stored, stored, stored, 0x3c00)
            bgra = bytes([display]*3+[255])
            check_sample(value, raw, bgra)
            for channel in range(4):
                for bad in (math.nan, math.inf, -1, 0, 0.975, 1.02):
                    fault = bytearray(raw)
                    struct.pack_into("<e", fault, channel*2, bad)
                    with self.assertRaises(ValueError):
                        check_sample(value, fault, bgra)
                fault = bytearray(bgra)
                fault[channel] -= 3
                with self.assertRaises(ValueError):
                    check_sample(value, raw, fault)
            with self.assertRaises(ValueError):
                check_sample(value, raw, bytes([237 if display != 231 else 244]*3+[255]))
        with self.assertRaises(ValueError):
            check_sample(4, struct.pack("<4e", 4, 1, 4, 1), bytes([231]*3+[255]))

    def test_complete_mip_separate_staging_and_frame_fence(self):
        case = dict(source=2, staging=6, region=[0, 0, 0, 0, 3440, 1440], bytes=39628800,
                    view=25, ready=9, accessed=10, blits=1)
        check_read(case, 3440, 2, 7, list(range(4, 13)))
        for bad in (dict(source=3), dict(staging=2), dict(staging=65535), dict(bytes=39628799),
                    dict(region=[0, 1, 0, 0, 3440, 1440]), dict(region=[0, 0, 0, 0, 3439, 1440]),
                    dict(view=23), dict(ready=7), dict(ready=0), dict(ready=11), dict(accessed=8),
                    dict(accessed=13), dict(blits=0), dict(blits=True), dict(ready=None)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_read(dict(case, **bad), 3440, 2, 7, list(range(4, 13)))


if __name__ == "__main__":
    unittest.main()
