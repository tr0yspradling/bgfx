import math
import unittest
import numpy as np

from stability import half_storage, positive
from metal_test import VARIANTS


class Stability(unittest.TestCase):
    def test_reject_nonfinite(self):
        for value in (float("nan"),float("inf"),-1):
            image = np.ones((1,1,4))
            image[0,0,2] = value
            with self.assertRaises(ValueError):
                positive(image)

    def test_unscaled_and_dark(self):
        hdr = np.array([[[11/(4*math.pi*.06**4),.001,.0002,1.]]])
        with np.errstate(over="ignore"):
            clipped = hdr.astype(np.float16).astype(float)
        with self.assertRaises(ValueError):
            half_storage(hdr,clipped,1.)
        stored = hdr.copy()
        stored[:,:,:3] *= .5
        half_storage(hdr,stored.astype(np.float16).astype(float),.5)
        stored[0,0,1] = 0
        with self.assertRaises(ValueError):
            half_storage(hdr,stored,.5)

    def test_floor_controls(self):
        self.assertIn("narrow",VARIANTS)
