"""Independent expectations for the bimg host input path."""
import unittest
import numpy as np

from bimg_decode import compare,validate_info,rgbe_fixture

class Decode(unittest.TestCase):
    def test_pixel_loss(self):
        p=np.array([[[0.,1.,4.,.5],[1.,2.,.5,1.]]])
        self.assertEqual(compare('exact',p,p.copy(),0,'test')['status'],'pass')
        for faulty in (np.minimum(p,1),p*2,p[:,::-1],p[...,::-1]):
            self.assertEqual(compare('fault',p,faulty,.01,'test')['status'],'fail')
        for invalid in (p[...,0:3],np.full_like(p,np.nan)):
            with self.assertRaises(ValueError):
                compare('broken',p,invalid,.01,'test')

    def test_decode_contract(self):
        valid=dict(width=64,height=32,format='rgba32f',transfer='linear',
                   primaries='bt709',srgb=False,cube=False,layers=1,levels=1,source='exr')
        validate_info(valid,(32,64,4),'exr','bt709')
        for k,v in dict(width=1,height=3,format='rgba16f',transfer='srgb',primaries='unknown',
                        cube=True,srgb=True,layers=0,levels=6,source='hdr').items():
            with self.assertRaises(ValueError):
                validate_info(dict(valid,**{k:v}),(32,64,4),'exr','bt709')

    def test_exponents(self):
        raw,expected=rgbe_fixture(0)
        double,bright=rgbe_fixture(1)
        self.assertEqual(raw[-4:],bytes([128,64,32,131]))
        np.testing.assert_array_equal(expected[-1,-1],[4.015625,2.015625,1.015625,1.])
        self.assertNotEqual(raw,double)
        previous=expected.copy()
        previous[-1,-1]=[4.,2.,1.,1.]
        self.assertEqual(compare('lower bound',expected,previous,.01,'test')['status'],'fail')
        np.testing.assert_array_equal(expected[...,:3]*2,bright[...,:3])
        np.testing.assert_array_equal(bright[...,3],1.)

if __name__=='__main__':
    unittest.main()
