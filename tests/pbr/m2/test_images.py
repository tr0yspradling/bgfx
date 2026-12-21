"""Controls for the evidence writer and per-channel region measurements."""
import json
import math
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

import numpy as np

from images import metrics, read_exr, write_exr, write_png


class ImageChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.exr"

    def test_top_down_full_float(self):
        for n in (3, 4):
            pixels = np.arange(6*n).reshape(2, 3, n)[:, ::-1] * 70000.25 - 1
            write_exr(self.path, pixels)
            actual = read_exr(self.path)
            self.assertEqual(actual.dtype, np.float32)
            np.testing.assert_array_equal(actual, pixels.astype(np.float32))
            # The last scanline ends with the red plane in both layouts.
            self.assertTrue(self.path.read_bytes().endswith(pixels[-1, :, 0].astype("<f4").tobytes()))

    def test_corruption(self):
        write_exr(self.path, np.ones((2, 3, 3)))
        data = self.path.read_bytes()
        for index in (0, 15, data.index(b'channels'), -96, -80, -1):
            damaged = bytearray(data)
            damaged[index] ^= 1
            self.path.write_bytes(damaged)
            with self.assertRaises(ValueError):
                read_exr(self.path)
        for damaged in (data[:5], data[:-1], data + b'x'):
            self.path.write_bytes(damaged)
            with self.assertRaises(ValueError):
                read_exr(self.path)

    def test_png_bytes(self):
        for n in (3, 4):
            pixels = np.arange(6*n, dtype=np.uint8).reshape(2, 3, n)[:, ::-1]
            write_png(self.path, pixels)
            data = self.path.read_bytes()
            self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n')
            self.assertEqual(struct.unpack_from(">IIBB", data, 16), (3, 2, 8, 2 if n == 3 else 6))
            self.assertEqual(zlib.decompress(data[41:]), b''.join(b'\0' + row.tobytes() for row in pixels))

    def test_invalid(self):
        with self.assertRaises(ValueError):
            write_png(self.path, np.zeros((1, 1, 3)))
        for bad in (np.zeros((0, 1, 3)), np.zeros((2, 2)), np.ones((1, 2, 2)),
                    np.full((1, 2, 3), np.nan), np.full((1, 2, 3), 1e100)):
            with self.assertRaises(ValueError):
                write_exr(self.path, bad)

    def test_masked_channels(self):
        ref = np.zeros((3, 11, 3))
        ref[..., 0] = 2
        ref[..., 2] = -.01
        mask = np.zeros((3, 11), dtype=bool)
        mask[1:, 1:] = True
        obs = ref.copy()
        obs[~mask] = 999
        obs[mask, 0] -= np.arange(1, 21)
        obs[1, 4, 1] = -.005
        result = metrics(obs, ref, mask)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result["R"], dict(count=20, dark_count=0, dark_max=0.,
                         mean=-10.5, max=20., p95=19., xy=[10, 2], nrms=math.sqrt(2870/20)/2))
        self.assertEqual(result["G"]["dark_count"], 20)
        self.assertEqual(result["G"]["dark_max"], .005)
        self.assertAlmostEqual(result["G"]["nrms"], .5/math.sqrt(20))
        self.assertEqual(result["G"]["xy"], [4, 1])
        self.assertEqual(result["B"]["dark_count"], 0)
        self.assertEqual(metrics(ref, ref)["R"]["count"], 33)

    def test_invalid_region(self):
        ref = np.ones((2, 3, 3))
        for mask in (np.zeros((2, 3), bool), np.ones((3, 2), bool), np.ones((2, 3))):
            with self.assertRaises(ValueError):
                metrics(ref, ref, mask)
        for bad in (ref[0], ref[:, :1], ref * np.inf, ref * np.nan):
            with self.assertRaises(ValueError):
                metrics(ref, bad)
