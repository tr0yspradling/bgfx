"""Controls for the additional ENV-03 directional sweep."""
import unittest
import numpy as np
from holdout_cases import cases, convergence
from integral_cases import AREA, limits, patches, sky_inputs
from differences import measure_region


class Holdout(unittest.TestCase):
    def test_distinct_visible(self):
        for sky in limits:
            def rays(items):
                return {tuple(np.round([*n,*v],10)) for item in items
                        for normals,v in [sky_inputs(item)] for n in normals}
            items=cases(sky)
            self.assertTrue(300<=len(items)*AREA<=650)
            self.assertEqual(len(rays(items)),len(items)*AREA)
            self.assertFalse(rays(items)&rays(patches(sky)))
            for p in items:
                self.assertGreater((p.normals@p.view).min(),0)
                np.testing.assert_allclose(np.linalg.norm(p.normals,axis=1),1)

    def test_isolated_glint(self):
        expected=np.ones((AREA,3))
        actual=expected.copy()
        actual[AREA//2,1]=1.35
        rows=measure_region(cases('studio')[0],'single',actual,expected,.05)
        self.assertEqual([r['mask'] for r in rows if not r['passed']],['core'])

    def test_unresolved(self):
        for trial in range(4):
            data=np.full((4,AREA,19),.2)
            data[trial,0,0]=.23
            with self.assertRaisesRegex(ValueError,'unresolved'):
                convergence(cases('outdoor')[0],data,.1)


if __name__=='__main__':
    unittest.main()
