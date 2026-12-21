"""ENV-01. Check whole-sphere moments without any bake or image code."""
import math
import unittest

import numpy as np

from sky_moments import moments


def sky(**fields):
    return dict({"base": [0] * 3, "slope": [[0] * 3] * 3,
                 "lobes": [], "panels": []}, **fields)


def panel_reference(panel):
    # Independent quadrature in longitude and colatitude, split at all
    # trapezoid knots. Wrapping in the integrand tests seam crossings.
    nodes, weights = np.polynomial.legendre.leggauss(20)

    def samples(coord, low, high, transform):
        half, soft = panel["half_" + coord], panel["soft_" + coord]
        offsets = np.array([-half-soft, -half+soft, half-soft, half+soft])
        cuts = transform(low, high, panel[coord] + offsets)
        center = (cuts[1:] + cuts[:-1]) / 2
        scale = np.diff(cuts) / 2
        x = (center[:, None] + np.outer(scale, nodes)).ravel()
        delta = x - panel[coord] if coord == "phi" else np.cos(x) - panel[coord]
        if coord == "phi":
            delta = np.angle(np.exp(1j * delta))
        mask = np.clip(.5 + (half - abs(delta)) / (2 * soft), 0, 1)
        return x, mask * np.outer(scale, weights).ravel()

    def longitude(lo, hi, knots):
        return np.sort(np.r_[lo, hi, (knots + math.pi) % math.tau - math.pi])

    phi, wp = samples("phi", -math.pi, math.pi, longitude)
    theta, wt = samples("y", -1, 1, lambda a, b, v: np.arccos(np.clip(v, a, b))[::-1])
    measure = np.outer(wt * np.sin(theta), wp)
    x = np.outer(np.sin(theta), np.sin(phi))
    z = np.outer(np.sin(theta), np.cos(phi))
    return np.outer([(measure * component).sum()
                     for component in (1, x, np.cos(theta)[:, None], z)], panel["rgb"])


class SkyMoments(unittest.TestCase):
    def test_gradient_and_controls(self):
        result = moments(sky(base=[2, 3, 4], slope=[[0, 0, 1], [-2, 0, 0], [0, .5, 0]]))
        self.assertEqual(result.dtype, np.float64)
        expected = 4 * math.pi * np.array([[2, 3, 4], [0, -2/3, 0],
                                           [0, 0, 1/6], [1/3, 0, 0]])
        np.testing.assert_allclose(result, expected)
        self.assertFalse(np.allclose(result / math.pi, expected))
        self.assertFalse(np.allclose(result * np.array([[1], [-1], [1], [1]]), expected))

    def test_lobe_limits(self):
        for k, mass, first in [(1e-14, 2, 2e-14/3), (1e12, 1e-12, (1-1e-12)*1e-12)]:
            lobe = dict(axis=[0, -3, 4], sharpness=k, rgb=[1, 3, 9])
            expected = math.tau * np.outer([mass, 0, -.6*first, .8*first], lobe["rgb"])
            np.testing.assert_allclose(moments(sky(lobes=[lobe])), expected, rtol=2e-14)

    def test_lobe_quadrature(self):
        mu, w = np.polynomial.legendre.leggauss(64)
        for k in (.0001, .1, 1, 7, 100):
            lobe = dict(axis=[-2, 0, 0], sharpness=k, rgb=[1, 2, 3])
            f = w * np.exp(k * (mu - 1))
            expected = math.tau * np.outer([f.sum(), -mu @ f, 0, 0], lobe["rgb"])
            np.testing.assert_allclose(moments(sky(lobes=[lobe])), expected, rtol=2e-12)

    def test_panels(self):
        for phi, y, h, s in [(3.1, .625, .25, .125), (-3, -.75, .125, .125),
                             (1.7, -.19, .32, .03), (0, 0, .5, .5)]:
            panel = dict(phi=phi, y=y, half_phi=.6, soft_phi=.2,
                         half_y=h, soft_y=s, rgb=[.25, 1, 128])
            np.testing.assert_allclose(moments(sky(panels=[panel])), panel_reference(panel),
                                       rtol=1e-12, atol=1e-13)


if __name__ == "__main__":
    unittest.main()
