"""ENV-03. Independent irradiance controls in linear RGB."""
import math
import unittest

import numpy as np

from diffuse_oracle import irradiance
from skies import fields


def probes():
    # Include a sweep through the outdoor sun's horizon.
    axis = np.array([.58, .38, .72])
    axis /= np.linalg.norm(axis)
    tangent = np.cross(axis, [0, 1, 0])
    tangent /= np.linalg.norm(tangent)
    angles = np.linspace(-.06, .06, 21)[:, None]
    return np.vstack((np.eye(3), -np.eye(3), axis, -axis,
                      np.cos(angles)*tangent + np.sin(angles)*axis))


class DiffuseOracle(unittest.TestCase):
    def test_affine_and_normalization_control(self):
        sky = fields()["color"]
        normals = probes()
        flat = irradiance(sky, normals, 32)
        self.assertEqual(flat.dtype, np.float64)
        np.testing.assert_array_equal(flat, np.tile(sky["base"], (len(normals), 1)))
        self.assertFalse(np.allclose(flat*math.pi, flat))
        sky["slope"] = [[0, 0, .08], [.4, 0, 0], [0, -.6, 0]]
        expected = np.array(sky["base"]) + normals[:, [2, 0, 1]] * [.08, .4, -.6] * (2/3)
        np.testing.assert_allclose(irradiance(sky, normals, 32), expected, atol=1e-15)

    def test_delta_and_backface(self):
        sky = fields()["sun"]
        sky["base"] = [0]*3
        source = sky["lobes"][0]
        for k in (24000., 1e10):
            # Rescale to deposit fixed energy onto a perpendicular plane.
            energy = np.array([1, 4, 10])
            source.update(sharpness=k, rgb=energy*k/(math.tau*(1-1/k)))
            values = irradiance(sky, [[0, 0, -1], [0, 0, 1], [.6, 0, -.8]], 64)
            np.testing.assert_allclose(values, np.outer([1, 0, .8], energy/math.pi),
                                       rtol=1e-12, atol=1e-15)

    def test_polar_panel(self):
        # Two wrapped triangular longitude windows partition a full circle.
        # Vertical profile is 1-|y|. Integral at +Y is 2 ∫₀¹ y(1-y)dy.
        sky = fields()["white"]
        sky["base"] = [0]*3
        sky["panels"] = [dict(phi=phi, half_phi=math.pi/2, soft_phi=math.pi/2,
                              y=0., half_y=.5, soft_y=.5, rgb=[1, 2, 3])
                         for phi in (0., math.pi)]
        result = irradiance(sky, np.eye(3), 32)
        side = 1 - 4/(3*math.pi)
        np.testing.assert_allclose(result, np.outer([side, 1/3, side], [1, 2, 3]), atol=1e-13,
                                   rtol=1e-13)

    def test_wrapped_panel_antipodes(self):
        # max(y,0) - max(-y,0) = y. The ramped rectangle has area
        # 4*half_phi*half_y and its y centroid is the panel center.
        sky = fields()["white"]
        panel = dict(phi=3.1, half_phi=.41, soft_phi=.15,
                     y=-.19, half_y=.32, soft_y=.08, rgb=[1, 4, 7])
        sky["panels"] = [panel]
        up, down = irradiance(sky, [[0, 1, 0], [0, -1, 0]], 64)
        expected = 4*.41*.32*(-.19)/math.pi * np.array(panel["rgb"])
        np.testing.assert_allclose(up-down, expected, rtol=1e-13)

    def test_convergence(self):
        for name in ("studio", "outdoor", "axes", "sun"):
            sky = fields()[name]
            low, mid, high = [irradiance(sky, probes(), n) for n in (32, 64, 128)]
            np.testing.assert_allclose(low, high, rtol=1e-7, atol=1e-9, err_msg=name)
            np.testing.assert_allclose(mid, high, rtol=1e-11, atol=1e-12, err_msg=name)


if __name__ == "__main__":
    unittest.main()
