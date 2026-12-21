"""Frozen analytical cases for the source fields and direction oracle."""
import math
import unittest

import numpy as np

from skies import fields, panorama, radiance
from sky_cases import check_axes, check_face, integrate_panorama, measure

AXES = np.array([[1,0,0],[-1,0,0],[0,1,0],[0,-1,0],[0,0,1],[0,0,-1]],float)
COLORS = np.array([[9,1,1],[1,7,7],[1,9,1],[7,1,7],[1,1,9],[7,7,1]],float)


class Sources(unittest.TestCase):
    def test_inventory(self):
        self.assertEqual(set(fields()),{'white','color','gradient','axes','sun','studio','outdoor'})
        np.testing.assert_array_equal(radiance(fields()['white'],AXES),np.ones((6,3)))
        np.testing.assert_array_equal(radiance(fields()['color'],AXES),np.tile([.125,.5,2],(6,1)))

    def test_centers(self):
        rows = panorama(fields()['gradient'],4)
        self.assertEqual(rows.shape,(4,8,3))
        for i,j in ((0,0),(1,4),(3,7)):
            t=math.pi*(i+.5)/4
            a=math.pi*((j+.5)/4-1)
            d=np.array([math.sin(t)*math.sin(a),math.cos(t),math.sin(t)*math.cos(a)])
            np.testing.assert_allclose(rows[i,j],.5+.45*d,atol=5e-8,rtol=0)
        with self.assertRaises(ValueError):
            panorama(fields()['gradient'],0)

    def test_axis_oracle(self):
        colors=radiance(fields()['axes'],AXES)
        np.testing.assert_allclose(colors,COLORS+.5+.25*AXES,atol=2e-5,rtol=0)
        check_axes(colors)
        for wrong in (colors[::-1],colors[:,::-1],colors*.95):
            with self.assertRaises(ValueError):
                check_axes(wrong)
        c=np.array([[.45,.04,-1],[.12,.23,-1],[-.32,.65,-1]])
        c=c/np.linalg.norm(c,axis=-1,keepdims=True)
        screen=radiance(fields()['gradient'],c)
        check_face(c,screen)
        with self.assertRaises(ValueError):
            check_face(c,radiance(fields()['gradient'],c*[-1,1,1]))

    def test_bad_field(self):
        clean=fields()['white']
        for invalid in [[0,0,0],[0,0,1.001],[1,np.nan,0],[0,-np.inf,0]]:
            with self.assertRaises(ValueError):
                radiance(clean,np.array([invalid]))
        for extra in [{'base':[-1,0,0]},{'base':[0,np.inf,0]},
                      {'lobes':[dict(axis=[0,1,0],sharpness=-1,rgb=[1,2,3])]}]:
            with self.assertRaises(ValueError):
                radiance(dict(clean,**extra),AXES)

    def test_linear_and_seam(self):
        source=fields()['sun']
        points=np.array([[1e-7,0,-1],[-1e-7,0,-1]])
        peak=radiance(source,points)
        self.assertGreater(peak.min(),40)
        self.assertLess(np.max(abs(peak[0]-peak[1])),.001)
        for name in ['studio','outdoor']:
            spec=fields()[name]
            pix=panorama(spec,256)
            self.assertGreater(pix.max()/pix.min(),25)
            self.assertTrue(np.isfinite(pix).all() and pix.min()>=0)
        self.assertGreater(panorama(fields()['outdoor'],512).max(),50)

    def test_integral(self):
        base=panorama(fields()['color'],128)
        actual=integrate_panorama(base)
        np.testing.assert_allclose(actual[0],4*math.pi*np.array([.125,.5,2]),rtol=1e-10)
        np.testing.assert_allclose(actual[1:],0,atol=1e-12)
        grad=integrate_panorama(panorama(fields()['gradient'],128))
        np.testing.assert_allclose(grad[1:],np.eye(3)*(.45*4*math.pi/3),atol=1.1e-4)
        measure(grad,grad)
        for wrong in [grad*math.pi,grad[[0,3,2,1]],np.full_like(grad,np.nan)]:
            with self.assertRaises(ValueError):
                measure(grad,wrong)
        with self.assertRaises(ValueError):
            integrate_panorama(base[:-1])
        base[10,11,1]=-1
        with self.assertRaises(ValueError):
            integrate_panorama(base)

if __name__=='__main__':
    unittest.main()
