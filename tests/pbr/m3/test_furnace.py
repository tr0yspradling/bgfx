import unittest
import numpy as np
from furnace_cases import ROWS,WIDTH,SKIES,MODES,cases,combine,validate,relative


class Furnace(unittest.TestCase):
    def test_inputs(self):
        data=np.asarray(cases())
        self.assertEqual(data.shape,(2*ROWS*WIDTH,21))
        np.testing.assert_array_equal(data[:,0],np.arange(len(data)))
        for i in (6,9,12):
            np.testing.assert_allclose(np.linalg.norm(data[:,i:i+3],axis=1),1,atol=1.e-12)

    def test_reject_omissions(self):
        a=np.zeros((len(MODES),ROWS,WIDTH,3))
        for enabled in (True,False):
            with self.assertRaises(ValueError):
                validate(a,SKIES[0],enabled)
        a[0,0,0]=1
        with self.assertRaisesRegex(ValueError,'add up'):
            validate(a,SKIES[0],True)

    def test_numerical_controls(self):
        a=np.array([0,.03,2.])
        self.assertAlmostEqual(relative(a*1.125,a),.125)
        with self.assertRaises(ValueError):
            relative(a,np.array([np.nan]*3))
        self.assertEqual(combine([1,2,4,8,16,32]),(63,7,4,3,1,2,56,32,8,16,24))

    def test_lost_absorption(self):
        a=np.zeros((6,ROWS,WIDTH,3))
        a[3,:,:-2]=1
        with self.assertRaisesRegex(ValueError,'absorption'):
            validate(np.stack(combine(a)),SKIES[0],True)


if __name__=='__main__':
    unittest.main()
