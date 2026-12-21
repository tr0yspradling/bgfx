import unittest
import numpy as np
from diffuse_cases import accept,analytical,directions,IDS

class Diffuse(unittest.TestCase):
    def test_cases(self):
        n=directions()
        self.assertEqual(n.shape,(6144,3))
        self.assertEqual(len(set(IDS)),96)
        np.testing.assert_allclose(n[0],np.array([32,31,31])/np.sqrt(32**2+2*31**2))
        np.testing.assert_allclose(n[5*1024+31],np.array([-31,31,-32])/np.sqrt(32**2+2*31**2))
        for k in ['color','white','gradient']:
            a=analytical(k)
            accept(k,a,a)
            for bad in [a*np.pi,a/np.pi,a*.98,np.zeros_like(a),np.full_like(a,np.nan)]:
                with self.assertRaises(ValueError):
                    accept(k,a,bad)
        g=analytical('gradient')
        for bad in [g[:,::-1],g[::-1],.5+.45*n]:
            with self.assertRaises(ValueError):
                accept('gradient',g,bad)

if __name__=='__main__':
    unittest.main()
