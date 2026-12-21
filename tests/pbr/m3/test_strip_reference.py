"""Directional and energy controls for the quarter-degree studio sweep."""
import unittest
from io import StringIO
import numpy as np
import run_strip_reference as strip


class StripTests(unittest.TestCase):
    def test_coverage(self):
        want=[i/4 for a,b in [(22,28),(41,47),(60,65),(132,158),(292,296),(315,320)]
              for i in range(4*a,4*b+1)]
        self.assertEqual(list(strip.YAWS),want)

    def test_inverse_rotation(self):
        rows=np.loadtxt(StringIO(strip.directions([0,90,180,270])))
        np.testing.assert_equal(rows[:,0],np.arange(4))
        np.testing.assert_equal(rows[:,1],.06)
        np.testing.assert_allclose(rows[:,2:5],[[0,0,1],[-1,0,0],[0,0,-1],[1,0,0]],atol=1e-15)
        np.testing.assert_equal(rows[:,2:5],rows[:,5:])

    def test_material(self):
        x=np.zeros((4,1,19))
        x[...,0:3]=[1,2,3]
        x[...,3:6]=.03
        x[...,9:12]=100  # no diffuse for metal
        x[...,12:15]=2
        x[...,15:]=[.7,.1,.55,.05]
        avg=19.4/21
        expected=.92*np.arange(1,4)+.03+2*.2*avg**2*.6/(1-avg*.4)
        np.testing.assert_allclose(strip.response(x),np.tile(expected,(4,1,1)))

    def test_unresolved(self):
        for level in range(4):
            samples=np.ones((4,2,19))*.25
            samples[level,1,0]=.27
            with self.assertRaises(ValueError):
                strip.resolve(samples)

    def test_panel_control(self):
        rgb=np.array([2.6,1.72,.84])
        baseline=np.ones((5,3))
        signal=baseline+np.outer([0,.46,.92,.46,0],rgb)
        strip.check_panel(signal,baseline)
        for wrong in (baseline,signal[:,::-1],np.roll(signal,1,axis=0)):
            with self.assertRaises(ValueError):
                strip.check_panel(wrong,baseline)


if __name__=='__main__':
    unittest.main()
