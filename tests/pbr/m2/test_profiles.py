"""Offline tests for angular coverage, width interpolation and negative controls."""

import math
import unittest

import numpy as np
from profiles import angles, compare, profile, reference


class Highlights(unittest.TestCase):
    def test_endpoints(self):
        self.assertAlmostEqual(reference(0,0),1/(4*.06**4))
        self.assertEqual(reference(.06,0),reference(0,0))
        self.assertAlmostEqual(reference(.5,0),4)
        self.assertAlmostEqual(reference(1,89.99),.25)
        self.assertEqual(reference(1,90),0)
        self.assertEqual(reference(.2,-102),0)

    def test_interpolation(self):
        data = profile([-2,-1,0,1,2],[0,3,4,1,0])
        self.assertAlmostEqual(data["width"],2)
        self.assertAlmostEqual(data["left"],-4/3)
        self.assertAlmostEqual(data["right"],2/3)
        self.assertEqual(data["location"],0)

    def test_boundary(self):
        for r in (.9,1):
            x = angles()
            data = profile(x,[reference(r,t) for t in x])
            self.assertIsNone(data["width"])
            self.assertEqual(data["boundary"],"both")
        x = [-90,-60,0,60,90]
        self.assertEqual(profile(x,[0,3,4,1,0])["boundary"],"left")

    def test_controls(self):
        x = angles()
        y = np.array([reference(.5,t) for t in x])
        self.assertFalse(compare(x,y,y)["failures"])
        for error,bad in [
            ("peak",.9*y),
            ("width",np.array([reference(.5,t*1.2) for t in x])),
            ("location",np.array([reference(.5,t-3) for t in x])),
            ("peak",np.array([reference(math.sqrt(.5),t) for t in x])),
            ("width",np.array([reference(math.sqrt(.5),t) for t in x])),
        ]:
            self.assertIn(error,compare(x,bad,y)["failures"])
        self.assertIn("flat",compare(x,y,np.array([reference(1,t) for t in x]))["failures"])


if __name__ == "__main__":
    unittest.main()
