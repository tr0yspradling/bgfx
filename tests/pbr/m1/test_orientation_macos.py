"""Offline FRAME-02 controls. Native evidence requires run_orientation_macos.py."""

from pathlib import Path
import unittest

from orientation_cases import expected, measure
from run_orientation_macos import check_run


class OrientationChecks(unittest.TestCase):
    def test_shift_and_reflection(self):
        for w, flip, center, overlap in [
                (2560, False, 920, 1550), (2560, True, 1640, 1010),
                (3440, False, 1360, 1990), (3440, True, 2080, 1450)]:
            plan = expected(w, flip)
            self.assertEqual(plan["center"], [center, 720])
            self.assertEqual(plan["samples"]["overlap"]["xy"], [overlap, 810])

    def test_reader_rejects_missing_or_corrupt_samples(self):
        w = 2560
        plan = expected(w, False)
        data = bytearray(w * 1440 * 4)

        def index(x, y):
            return 4 * (y*w + x)

        for sample in plan["samples"].values():
            i = index(*sample["xy"])
            data[i:i+4] = bytes([*reversed(sample["rgb"]), 255])
        for y in range(-180, 180):
            for x in range(-180, 180):
                if (2*x+1)**2 + (2*y+1)**2 < 360**2:
                    i = index(x+920, y+720)
                    data[i:i+4] = bytes([157, 197, 89, 255])
        self.assertEqual(measure(data, w, False)["diameters"], [360, 360])
        with self.assertRaisesRegex(ValueError, "length"):
            measure(data[:-4], w, False)
        with self.assertRaisesRegex(ValueError, "A "):
            measure(data, w, True)
        for name in ("A-0-0", "B", "C", "D", "near", "far", "overlap", "front",
                     "reverse", "tip", "clip-0.9", "clip-1.1", "clip-9", "clip-11"):
            i = index(*plan["samples"][name]["xy"])
            data[i] ^= 8
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, name):
                measure(data, w, False)
            data[i] ^= 8
        # A hole off both diameter axes must also fail.
        i = index(990, 790)
        data[i:i+4] = bytes(4)
        with self.assertRaisesRegex(ValueError, "circle ray"):
            measure(data, w, False)

    def test_reject_wrong_convention_or_stale_draw(self):
        metal = [0, 5/9, 1, -10/81, 10/99, 80/81, 100/99]
        homogeneous = [-1, 1/9, 1, -101/81, -79/99, 79/81, 101/99]
        conventions = {"00": metal + [0, 0, 2], "01": metal + [1, 1, -1],
                       "10": homogeneous + [0, 0, 2], "11": homogeneous + [1, 1, -1]}
        counts = [1, 0, 12, 10, 6]
        draws = [dict(reflected=False, submissions=2, object_triangles=139, depth_state=0x6000000020),
                 dict(reflected=True, submissions=2, object_triangles=139, depth_state=0x5000000020)]
        row = dict(pid=7, cwd="/stage", surface=dict(width=2560, height=1440,
                   actual_width=2560, actual_height=1440), frames=10, target=[2560, 1440, 1],
                   manifest_sha256="lock", loaded={}, baseline=counts, settled=counts,
                   conventions=conventions, draws=draws)
        args = (0, dict(surface={}), 2560, Path("/stage"), dict(manifest_sha256="lock", payloads={}))
        check_run(row, *args)
        for change in [dict(conventions=dict(conventions, **{"01": conventions["10"]})),
                       dict(conventions=dict(conventions, **{"00": [False, *conventions["00"][1:]]})),
                       dict(conventions=dict(conventions, **{"01": metal + [1, 1, 2]})),
                       dict(conventions=dict(conventions, **{"10": homogeneous[:3] + metal[3:] + [0, 0, 2]})),
                       dict(draws=[draws[0], dict(draws[1], depth_state=draws[0]["depth_state"])]),
                       dict(draws=[dict(draws[0], depth_state=0), draws[1]]),
                       dict(draws=[dict(draws[0], object_triangles=138), draws[1]]),
                       dict(draws=draws[:1]*2), dict(frames=9), dict(settled=[2, 0, 12, 10, 6]),
                       dict(target=[3440, 1440, 1]), dict(manifest_sha256="old")]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                check_run(dict(row, **change), *args)


if __name__ == "__main__":
    unittest.main()
