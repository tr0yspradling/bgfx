"""The table must cover both endpoints with directional RG and cosine average BA."""
from array import array
import unittest
from run_basis import interpolate, check_grid, error_row, SIZE


class BasisChecks(unittest.TestCase):
    def setUp(self):
        self.grid = array("d")
        # Integrate a linear test function of v. The last two terms are
        # the cosine means, deliberately distinct from normal incidence.
        for y in range(SIZE):
            b = (y+1)/1024
            for x in range(SIZE):
                self.grid.extend((x/(2*(SIZE-1)), b, 1/3, b))

    def test_coordinates(self):
        self.assertEqual(interpolate(self.grid,.06,0,"linear")[:2],(0,1/1024))
        self.assertEqual(interpolate(self.grid,1,1,"linear"),(.5,.25,1/3,.25))
        self.assertAlmostEqual(interpolate(self.grid,.4,.09,"linear")[0],.045)
        self.assertAlmostEqual(interpolate(self.grid,.4,.09,"sqrt")[0],.15)
        self.assertEqual(interpolate(self.grid,0.,1,"linear"),interpolate(self.grid,.06,1,"linear"))
        for v in (-.1,1.1,float("nan")):
            with self.assertRaises(ValueError):
                interpolate(self.grid,1,v,"sqrt")

    def test_domain_and_mean(self):
        check_grid(self.grid,"linear")
        for index, value in [(2,0),(55,-1),(2,float('nan')),(-4,.999)]:
            other = self.grid[:]
            other[index] = value
            with self.subTest(index=index), self.assertRaises(ValueError):
                check_grid(other,"linear")
        for start in range(2,len(self.grid),4):
            self.grid[start]=.5
        with self.assertRaises(ValueError):
            check_grid(self.grid,"linear")

    def test_packed_and_original(self):
        x=(.4,.2,.6,.3)
        self.assertEqual(max(error_row(x,x)),0)
        for bad in (x[::-1],x[:2],(.4,.2,.62,.3),(.4,float("nan"),.6,.3)):
            with self.subTest(values=bad), self.assertRaises(ValueError):
                error_row(x,bad)

    def test_vanishing_normal_deficit(self):
        with self.assertRaisesRegex(ValueError,"normal"):
            error_row((.99999,0,.8,.1),(1.,0,.8,.1),normal=True)
