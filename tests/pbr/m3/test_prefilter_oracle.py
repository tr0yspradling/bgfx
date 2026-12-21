"""ENV-02. Independent checks of the normalized reflection filter."""
import math
import unittest

import numpy as np

from prefilter_oracle import _rings, _scaled_i0, gradient, sun
from skies import fields


class PrefilterOracle(unittest.TestCase):
    def test_ring_mean(self):
        # Direct azimuth integration including arguments beyond exp overflow.
        angles = np.arange(8192)*math.tau/8192
        x = np.array([0., 12., 63.9, 64., 80., 1000., 24000.])
        reference = np.exp(np.outer(-2*x, np.sin(angles/2)**2)).mean(axis=1)
        np.testing.assert_allclose(_scaled_i0(x), reference, rtol=1e-13)

    def test_measure(self):
        # Integrating 2q*u/(1+q-(1-q)*u)^2 from u=0..1 gives the mass.
        for r in (.06, .08, .3, .5, .9, 1.):
            q = r**4
            expected = .25 if r == 1 else 1/(1-q) - 2*q*math.log((1+q)/(2*q))/(1-q)**2
            _, w = _rings(r, 64)
            self.assertAlmostEqual(w.sum(), expected, delta=2e-14)

    def test_rough_limit(self):
        # At unit roughness D is constant, leaving cosine irradiance / pi.
        skies = fields()
        n = np.vstack((np.eye(3), -np.eye(3)))
        np.testing.assert_allclose(gradient(skies["gradient"], n, 1., 64),
                                   .5 + .3*n, atol=1e-14, rtol=0)
        sky = skies["sun"]
        light = sky["lobes"][0]
        k = light["sharpness"]
        expected = np.array(sky["base"]) + np.outer(
            [2*(k-1+math.exp(-k))/k**2, 0], light["rgb"])
        np.testing.assert_allclose(sun(sky, [1, -1], 1., 64), expected, atol=1e-14, rtol=0)

    def test_constant_and_delta(self):
        sky = fields()["sun"]
        axis = [1., .5, 0., -1.]
        light = sky["lobes"][0]
        light["sharpness"] = 1e-16
        expected = np.tile(np.add(sky["base"], light["rgb"]), (4, 1))
        np.testing.assert_allclose(sun(sky, axis, .06, 64), expected, rtol=1e-14)
        light["sharpness"] = 24000.
        value = sun(sky, [1.], .0001, 64)
        np.testing.assert_allclose(value, expected[:1], rtol=1e-8)

    def test_convergence(self):
        skies = fields()
        theta = np.r_[0., .001, .006, .01, .03, .06, .2, .6, 1.4,
                      math.pi/2-.002, math.pi/2, math.pi/2+.002, 2., math.pi]
        mu = np.cos(theta)
        normals = np.column_stack((np.sin(theta), np.zeros_like(mu), -mu))
        for r in (.06, .08, .2, .5, .8, 1.):
            for f, name, arg in ((sun, "sun", mu), (gradient, "gradient", normals)):
                a, b, c = (f(skies[name], arg, r, n) for n in (32, 64, 128))
                self.assertEqual(a.dtype, np.float64)
                np.testing.assert_allclose(a, c, rtol=1e-9, atol=1e-12)
                np.testing.assert_allclose(b, c, rtol=1e-12, atol=1e-13)


if __name__ == "__main__":
    unittest.main()
