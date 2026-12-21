"""Synthetic controls for the review's fixed camera and top-down 2x2 resolve."""
import unittest
import numpy as np
import review_integral as review
from integral_cases import MATERIALS, terms


class Review(unittest.TestCase):
    def setUp(self):
        y,x=np.mgrid[:96,:96]
        x,y=(x-47.5)/46,(47.5-y)/46
        z=np.sqrt(np.maximum(1-x*x-y*y,0))
        self.data=np.stack((.5+.5*x,.5+.5*y,.5+.5*z,np.ones_like(z)),axis=-1).astype('<f4')
        self.data[z==0]=0
        self.box=[0,0,48,48]

    def test_selection(self):
        xy,n=review.select(self.data,self.box)
        self.assertEqual(len(set(map(tuple,xy))),20)
        self.assertTrue((n[:,:,2]>=.15).all())
        self.assertLess(n[:,:,2].min(),.3)
        for i,(x,y) in enumerate(xy):
            raw=self.data[2*y:2*y+2,2*x:2*x+2,:3].reshape(4,3)*2-1
            np.testing.assert_allclose(n[i],raw,atol=1e-6)
        self.assertLess(xy[:4,0].mean(),24)
        self.assertGreater(xy[4:8,0].mean(),24)
        self.assertLess(xy[:8,1].mean(),24)
        np.testing.assert_array_equal(xy,review.select(self.data,self.box)[0])

    def test_missing(self):
        self.data[::2,::2]=0
        with self.assertRaisesRegex(ValueError,'coverage'):
            review.select(self.data,self.box)

    def test_orientation(self):
        xy,_=review.select(self.data,self.box)
        image=self.data[:,:,:3].reshape(48,2,48,2,3).mean(axis=(1,3))
        expected=image[xy[:,1],xy[:,0]]
        def rows(obs):
            return review.measure('studio','sphere',xy,obs[xy[:,1],xy[:,0]],expected)
        self.assertTrue(all(q['passed'] for q in rows(image)))
        failed=[q for q in rows(image[::-1]) if not q['passed']]
        self.assertTrue(failed)
        self.assertEqual({q['channel'] for q in failed},{'G'})
        self.assertIn(failed[0]['xy'],xy.tolist())

    def test_glint_only(self):
        xy,_=review.select(self.data,self.box)
        expected=np.ones((20,3))
        observed=expected.copy()
        observed[4,2]+=.30
        rows=review.measure('outdoor','chrome',xy,observed,expected)
        self.assertEqual([q['group'] for q in rows if not q['passed']],['bright'])

    def test_material_and_resolve(self):
        raw=np.random.default_rng(171).uniform(.01,.41,(4,80,19))
        for key,material in MATERIALS.items():
            actual=review.response(raw,material)
            expected=terms(raw,key)['sky'].reshape(4,20,4,3).mean(axis=2)
            np.testing.assert_allclose(actual,expected,rtol=1e-13)


if __name__=='__main__':
    unittest.main()
