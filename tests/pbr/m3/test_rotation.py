"""Controls for the rotation oracle, independent of Metal or the shader package."""
import unittest
import numpy as np
from rotation_cases import AXIS,VIEW,MARKERS,turn,probes,check_markers,check_linear,check_seams,check_additive


class Rotation(unittest.TestCase):
    def test_sign(self):
        np.testing.assert_allclose(AXIS[0]@turn('y',90)[0],AXIS[4],atol=1.e-15)
        np.testing.assert_allclose(AXIS[3]@turn('x',90)[0],AXIS[4],atol=1.e-15)
        np.testing.assert_allclose(AXIS[2]@turn('z',90)[0],AXIS[0],atol=1.e-15)
        for axis in 'xyz':
            np.testing.assert_allclose(turn(axis,90)[0]@turn(axis,-90)[0],np.eye(3),atol=1.e-15)

    def test_axes(self):
        n,groups,sun=probes()
        np.testing.assert_allclose(2*(n[6:12]@VIEW)[:,None]*n[6:12]-VIEW,AXIS,atol=1e-12)
        rgb=MARKERS[[5,4,2,3,0,1]]
        # Positive yaw sends the blue +Z label to +X.
        check_markers(MARKERS[[4,5,2,3,1,0]],AXIS@turn('y',90)[0])
        for wrong in (MARKERS,rgb,MARKERS[::-1],np.zeros_like(rgb)):
            self.assertRaises(ValueError,check_markers,wrong,AXIS@turn('y',90)[0])

    def test_cracks(self):
        n,groups,_=probes()
        self.assertEqual(len(groups),12*9+8)
        self.assertEqual(sum(len(g)==3 for g in groups.values()),8)
        gradient=.5+.45*n
        check_seams(gradient,groups)
        for group in groups.values():
            bad=gradient.copy()
            bad[group[0]]=1-bad[group[0]]
            self.assertRaises(ValueError,check_seams,bad,groups)
        wrong=gradient.copy()
        wrong[5,0]=np.nan
        self.assertRaises(ValueError,check_linear,wrong,gradient,.01)

    def test_terms(self):
        parts={2:1,3:2,12:3,13:4,14:5,15:9,1:3,11:12,0:15,19:4,20:11}
        values={k:np.full((3,4,3),float(v)) for k,v in parts.items()}
        check_additive(values)
        for mode in values:
            bad=values.copy()
            bad[mode]=values[mode]*2
            self.assertRaises(ValueError,check_additive,bad)
        self.assertRaises(ValueError,check_linear,values[11],2*values[11],.01)


if __name__=='__main__':
    unittest.main()
