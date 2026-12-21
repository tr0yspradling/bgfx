import unittest
from pathlib import Path
import tempfile
import numpy as np
from specular_cases import directions,quality,scaling,sun_probes,unpack,ENERGY

class Specular(unittest.TestCase):
    def test_curve(self):
        rows=[dict(level=i/8,roughness=.06+.94*i/48,width_deg=i+1,
                   peak=12/(i+1),energy=ENERGY,variance=2/(i+1)) for i in range(49)]
        quality(rows)
        for k,v in dict(width_deg=1,peak=40,variance=20,energy=ENERGY*.8,roughness=.08,level=7).items():
            bad=[r.copy() for r in rows]
            bad[23][k]=v
            with self.assertRaises(ValueError):
                quality(bad)
        with self.assertRaises(ValueError):
            quality(rows[:-1])

    def test_scaling(self):
        a=np.array([1.,.125,128.])
        self.assertEqual(scaling(a,a*2),0)
        for broken in [a*a,np.clip(a*2,0,128),2*a/(1+a)]:
            with self.assertRaises(ValueError):
                scaling(a,broken)

    def test_readback(self):
        n=8
        d=directions(n)
        np.testing.assert_allclose(d[5,0,0],np.array([7,7,-8])/np.sqrt(162))
        self.assertTrue(sun_probes(n).all())
        with tempfile.TemporaryDirectory() as work:
            file=Path(work)/'grid'
            a=(d+1).astype('f4')
            a.tofile(file)
            self.assertTrue(np.array_equal(unpack(file,[8])[0],a))
            for bad in [a[:-1],-a,np.full_like(a,np.nan)]:
                bad.tofile(file)
                with self.assertRaises(ValueError):
                    unpack(file,[8])

if __name__=='__main__':
    unittest.main()
