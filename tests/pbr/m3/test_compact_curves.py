"""Closed-form radial controls for the compact-source plot."""
import json
import math
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

import numpy as np

from compact_curves import curves


class CompactProfiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'profiles.svg'
        self.x = np.linspace(0., 1., 512)
        self.y = np.linspace(0., 1., 128)[:, None]

    def test_log_amplitude(self):
        # A uniform sphere has mean x = 4/5 and mean x² = 2/3.
        table = (1-self.x)*(1-.75*self.y)
        rows = curves(table, [250, 130, 52], self.path)
        self.assertEqual(len(rows), 49)
        json.dumps(rows, allow_nan=False)
        for i, row in enumerate(rows):
            r = .06+.94*i/48
            peak = 250*(1-.75*math.log(r/.06)/math.log(1/.06))
            self.assertEqual(row['level'], i/8)
            self.assertAlmostEqual(row['roughness'], r)
            self.assertAlmostEqual(row['peak'], peak)
            self.assertAlmostEqual(row['energy'], 4*math.pi*peak/5)
            self.assertAlmostEqual(row['variance'], peak**2*(2/3-(4/5)**2))
            self.assertAlmostEqual(row['width_deg'], 4*math.degrees(math.asin(.25)))
        self.assertEqual(ET.parse(self.path).getroot().tag, '{http://www.w3.org/2000/svg}svg')

    def test_finite_support(self):
        # Ramp falling to zero exactly at a knot. Relative to the full
        # ramp, only the cap area changes, by a factor of radius^4.
        radius = 7/511
        table = np.maximum(1-self.x/radius, 0.)*(1+0*self.y)
        row = curves(table, [2, 0, 0], self.path)[0]
        self.assertTrue(math.isclose(row['energy'], 8*math.pi*radius**4/5, rel_tol=1e-12))
        self.assertTrue(math.isclose(row['width_deg'], 4*math.degrees(math.asin((radius/2)**2)),
                                     rel_tol=1e-12))

    def test_widening(self):
        table = 1-self.x*(1-.3*self.y)
        rows = curves(table, [1, 2, 3], self.path)
        for row in rows:
            y = math.log(row['roughness']/.06)/math.log(1/.06)
            theta = math.asin((.5/(1-.3*y))**2)
            self.assertAlmostEqual(row['width_deg'], 4*math.degrees(theta))

    def test_bad_data(self):
        table = np.tile(1-self.x, (128, 1))
        for value in (np.nan, np.inf, -.01, 1.1, .9):
            damaged = table.copy()
            damaged[0, -3] = value
            with self.assertRaises(ValueError):
                curves(damaged, [1, 2, 3], self.path)
        for bad in (table.T, table[:-1], table[:, ::-1], table*0, np.ones_like(table)):
            with self.assertRaises(ValueError):
                curves(bad, [1, 2, 3], self.path)
        for rgb in ([0, 1, 1], [1, 2], [1, np.nan, 1], [1, 1, -1]):
            with self.assertRaises(ValueError):
                curves(table, rgb, self.path)
        self.assertFalse(self.path.exists())
