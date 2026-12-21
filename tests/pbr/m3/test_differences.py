"""Failure gates for isolated full-sphere comparisons, including dark terms and peak-local errors."""
import unittest
import numpy as np

from integral_cases import patches,AREA
from differences import certify,measure_region,group,slabs


class Checks(unittest.TestCase):
    def test_peak_local(self):
        region=patches('studio')[0]
        rgb=np.ones((AREA,3))
        changed=rgb.copy()
        changed[AREA//2,0]=1.32
        rows=measure_region(region,'single',changed,rgb,.05)
        bad=[(entry['mask'],entry['channel']) for entry in rows if not entry['passed']]
        self.assertEqual(bad,[('core','R')])
        miss=next(x for x in rows if not x['passed'])
        self.assertAlmostEqual(miss['max'],.32)
        self.assertEqual(miss['xy'],[4,4])
        self.assertAlmostEqual(miss['mean'],.32/9)

    def test_dark_and_shape(self):
        p=patches('outdoor')[-1]
        zeros=np.zeros((AREA,3))
        rows=measure_region(p,'multiple',zeros+.0011,zeros,.10)
        self.assertTrue(all(not r['passed'] and r['dark_max']==.0011 for r in rows))
        for wrong in (zeros*.0-1,zeros+np.nan,zeros+np.inf,zeros[:-1]):
            self.assertRaises(ValueError,measure_region,p,'multiple',wrong,zeros,.10)

    def test_replica_and_second_method(self):
        a=np.full((4,AREA,19),.25)
        b=np.full((3,AREA,12),.25)
        patch=patches('studio')[0]
        certify(patch,a,b,.05)
        for i in range(3):
            bad=b.copy()
            bad[i,0,11]+=.02
            self.assertRaises(ValueError,certify,patch,a,bad,.05)
        bad=b.copy()
        bad[...,3]+=.005
        self.assertRaises(ValueError,certify,patch,a,bad,.05)
        a[-1,3,15]+=.02
        self.assertRaises(ValueError,certify,patch,a,b,.05)

    def test_capture_map(self):
        for sky in ['studio','outdoor']:
            items=patches(sky)
            groups=group(items)
            self.assertEqual((len(items),len(groups)),(23,7))
            normals,frames,mapping=slabs(sky,items)
            self.assertEqual(len(normals),7*AREA)
            self.assertEqual(len(frames),7*9)
            for r in items:
                start,row,frame=mapping[r.name]
                self.assertGreaterEqual(row,0)
                self.assertLess(row,7)
                np.testing.assert_array_equal(normals[start:start+AREA],r.normals)
                np.testing.assert_array_equal(frames[frame]['view'],r.view)
                self.assertEqual(frames[frame]['sky'],sky)


if __name__=='__main__':
    unittest.main()
