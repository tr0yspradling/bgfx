"""Independent small grids for the M3-T03 stored-radiance checks."""
import json
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np

from cube_oracle import check_chain


def latitude_grid(offset=0):
    # Two panorama rows, values 0 and 1. Side faces depend only on row
    # and distance to the vertical centerline. Only polar corners escape
    # the clamp. An offset of -.5 simulates integer-grid sampling.
    y, x = np.mgrid[:4, :4] / 2 + (.5 + offset) / 2 - 1
    side = .5 + 2 * np.arctan(y / np.sqrt(1 + x*x)) / math.pi
    pole = np.maximum(0, 2 * np.arctan(np.hypot(x, y)) / math.pi - .5)
    base = np.array([side, side, pole, 1-pole, side, side])
    # Frozen quadrant means using rectangle antiderivative
    # atan(x*y/sqrt(1+x*x+y*y)), with each quadrant covering pi/6.
    s, p = .2672548196054482, .0029145683270467453
    half = np.broadcast_to(np.array([[s, 1-s], [s, 1-s], [p, p],
                                     [1-p, 1-p], [s, 1-s], [s, 1-s]])[..., None], (6, 2, 2))
    return base, half, half.mean(axis=(1, 2))


class CubeOracle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.blob = Path(tmp.name) / 'cube.bin'
        self.source = np.zeros((2, 4, 3), dtype=np.float32)
        self.source[1] = 1

    def write(self, *levels):
        values = np.concatenate([level.ravel() for level in levels])
        self.blob.write_bytes(np.repeat(values, 3).astype('<f4').tobytes())

    def test_grid(self):
        self.write(*latitude_grid())
        rows = check_chain(self.blob, self.source, 4)
        json.dumps(rows, allow_nan=False)
        self.assertEqual([row['size'] for row in rows], [4, 2, 1])
        for row in rows:
            self.assertAlmostEqual(row['solid_angle_sum'], 4*math.pi, places=12)
            self.assertLess(row['max_absolute'], 1e-7)
            self.assertLess(row['max_relative'], 1e-7)
            np.testing.assert_allclose(row['energy'], [2*math.pi]*3, atol=1e-6)
            self.assertLess(row['max_relative_drift'], 1e-7)

    def test_reject_wrong_grids(self):
        base, half, end = latitude_grid()
        flip = base.copy()
        flip[5] = flip[5, ::-1].copy()
        box = base.reshape(6, 2, 2, 2, 2).mean(axis=(2, 4))
        for levels, level in [((flip, half, end), 0), (latitude_grid(-.5), 0),
                              ((base, box, end), 1), ((base, half, end[::-1].copy()+.01), 2)]:
            self.write(*levels)
            with self.assertRaisesRegex(ValueError, f'level {level}'):
                check_chain(self.blob, self.source, 4)

    def test_axis_centers(self):
        self.source += np.array([0, 2, 4, 8])[:, None]
        self.write(np.array([6.5, 1.5, 3, 4, 3.5, 4.5]))
        check_chain(self.blob, self.source, 1)

    def test_dimensions_and_values(self):
        for bad in (np.nan, np.inf, -.1):
            self.write(np.full(6, bad))
            with self.assertRaises(ValueError):
                check_chain(self.blob, self.source, 1)
            source = self.source.copy()
            source[0, 0, 0] = bad
            self.write(np.array([.5, .5, 0, 1, .5, .5]))
            with self.assertRaises(ValueError):
                check_chain(self.blob, source, 1)
        for source in (self.source[:, :-1], self.source[:, :, 0], self.source[:, :, :2],
                       self.source[:0, :0]):
            with self.assertRaises(ValueError):
                check_chain(self.blob, source, 1)
        for size in (0, 3, 4):
            with self.assertRaises(ValueError):
                check_chain(self.blob, self.source, size)
        self.blob.write_bytes(self.blob.read_bytes()+b'x')
        with self.assertRaises(ValueError):
            check_chain(self.blob, self.source, 1)
