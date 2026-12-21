"""Analytical controls for fractional specular measurements."""
import math
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

import numpy as np

from prefilter_plot import curves, _stitched, _moments, _width


class Profiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.blob = Path(tmp.name) / 'spec.bin'
        self.path = Path(tmp.name) / 'sun.svg'

    def measure(self, a, b):
        with self.blob.open('wb') as stream:
            for signal in (a, b):
                rgb = np.ones((*signal.shape, 3), dtype='<f4')
                rgb[..., 0] = signal + .025
                rgb.tofile(stream)
        return curves(self.blob, (8, 4), (.06, 1.), self.path)

    def test_profiles(self):
        a, b = np.zeros((6, 8, 8)), np.zeros((6, 4, 4))
        a[5, :, 3:5] = 4.
        b[5] = 1.
        b[0, :, -1] = b[1, :, 0] = 1.
        rows = self.measure(a, b)
        self.assertEqual(len(rows), 9)
        self.assertEqual(rows[4]['level'], .5)
        self.assertAlmostEqual(rows[4]['roughness'], .53)
        self.assertAlmostEqual(rows[4]['peak'], 2.5, places=6)
        self.assertAlmostEqual(rows[0]['width_deg'], 2*math.degrees(math.atan(.25)))
        self.assertAlmostEqual(rows[4]['width_deg'], 2*math.degrees(math.atan(.28125)), places=5)
        self.assertAlmostEqual(rows[-1]['width_deg'], 180-2*math.degrees(math.atan(.5)))
        self.assertAlmostEqual(rows[4]['energy'], .5*(rows[0]['energy']+rows[-1]['energy']))
        self.assertLess(rows[4]['variance'], .5*(rows[0]['variance']+rows[-1]['variance']))
        self.assertEqual(ET.parse(self.path).getroot().tag, '{http://www.w3.org/2000/svg}svg')
        doubled = self.measure(2*a, 2*b)
        for row, other in zip(rows, doubled):
            for key, scale in [('peak', 2), ('energy', 2), ('variance', 4), ('width_deg', 1)]:
                self.assertAlmostEqual(other[key]/row[key], scale, places=5)

    def test_area_and_stitching(self):
        a = np.ones((6, 8, 8))
        b = np.ones((6, 4, 4))*2
        energy, second = _moments([_stitched(a), _stitched(b)])
        np.testing.assert_allclose(energy, np.array([1., 2.])*4*math.pi, rtol=1e-8)
        np.testing.assert_allclose(second, np.array([[1, 2], [2, 4]])*4*math.pi, rtol=1e-8)
        a[0] = 3
        a[2] = 5
        padded = _stitched(a)
        self.assertEqual(padded[5, 0, 0], 3)
        self.assertEqual(padded[0, 0, -1], 3)
        self.assertEqual(padded[2, 1, -1], 4)
        np.testing.assert_array_equal(padded[0, :, -1], padded[5, :, 0])

    def test_ambiguous_crossings(self):
        q = np.linspace(-2, 2, 9)
        for problem, values in [
                ('plateau', [0, 1, 1, 2, 2, 2, 1, 0, 0]),
                ('unbounded', [2, 2, 2, 2, 2, 2, 1, 0, 0]),
                ('disconnected', [0, 2, 0, 2, 2, 2, 1, 0, 0])]:
            with self.assertRaisesRegex(ValueError, problem):
                _width(q, np.array(values))

    def test_bad_profiles(self):
        for value in (0., 1., np.inf, -.5):
            with self.assertRaises(ValueError):
                self.measure(np.full((6, 8, 8), value), np.ones((6, 4, 4)))
        a, b = np.zeros((6, 8, 8)), np.zeros((6, 4, 4))
        a[4] = b[4] = 1.
        with self.assertRaises(ValueError):
            self.measure(a, b)
        with self.assertRaises(ValueError):
            curves(self.blob, (8, 4), (.06, .06), self.path)
        with self.assertRaises(ValueError):
            curves(self.blob, (8, 4, 2), (.06, .5, 1.), self.path)
