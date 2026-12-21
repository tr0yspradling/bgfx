"""Sensitivity checks for the bimg audit, independent of the linked library."""
import unittest

import numpy as np

from bimg_filter import centered, compare
from skies import fields, panorama


class FilterChecks(unittest.TestCase):
    def test_saturation(self):
        base=np.array([.02,1.,128.])
        self.assertEqual(compare("control",0,base*2,base*2,"")["status"],"pass")
        row=compare("control",0,base*2,np.minimum(base*2,192.),"")
        self.assertEqual((row["status"],row["maximum"],row["relative"]),("fail",64.,.25))

    def test_coordinates(self):
        a=panorama(fields()["gradient"],66)
        cube=centered(a)
        np.testing.assert_allclose(cube[:,16,16],.5+.45*np.repeat(np.eye(3),2,axis=0)
                                   *np.array([1,-1]*3)[:,None],atol=.012)
        shifted=np.roll(cube,1,axis=2)
        self.assertEqual(compare("shift",0,cube,shifted,"")["status"],"fail")
        a[:]=0
        a[:,0]=8
        a[:,-1]=2
        np.testing.assert_allclose(centered(a)[5,16,16],5.)

    def test_nonfinite(self):
        with self.assertRaises(ValueError):
            compare("invalid",0,np.ones(3),np.array([1.,1.,np.nan]),"")


if __name__=="__main__":
    unittest.main()
