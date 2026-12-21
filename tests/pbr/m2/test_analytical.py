"""Cross-check exact simple cases before trusting high-precision angular predictions."""
import math
import unittest

from run_analytical import predictions, compare


class Analytical(unittest.TestCase):
    def test_normal_white(self):
        for multi in (True, False):
            # E_v=.75, E_l=.5, E_avg=.75. Unit F gives K=1 or K=0.
            ss, ms, diffuse = predictions(1, 1, 1, 1, multi, (0,0,1), (0,0,1),
                                          (0.70,0.05), (0.40,0.10), (0.73,0.02))
            self.assertAlmostEqual(ss, 1/(4*math.pi), places=14)
            self.assertAlmostEqual(ms, (0.5/math.pi if multi else 0), places=14)
            self.assertEqual(diffuse, 0)

    def test_dielectric(self):
        # Identical angular basis with B=0 at all angles. F0=.04 and R=.02.
        ss, ms, d = predictions(1, 0, 1, 0.18, False, (0,0,1), (0,0,1),
                               (0.5,0), (0.5,0), (0.5,0))
        self.assertAlmostEqual(ss, 0.04/(4*math.pi), places=14)
        self.assertAlmostEqual(d, .18*.98/math.pi, places=14)
        self.assertEqual(ms, 0)

    def test_gate(self):
        values=[[2,3,4],[0,0.18,1]]
        self.assertEqual(compare(values,values)["maximum_absolute"],0)
        for bad in ([],values[::-1],values[:1],values+values,[[2,3,4],[0,0.18]],
                    [[2,3,4],[0,-1,1]],[[2,3,4],[float('nan'),0.18,1]]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                compare(values,bad)
