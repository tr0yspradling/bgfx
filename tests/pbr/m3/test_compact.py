import unittest
import numpy as np
from compact_cases import SIZE,check_energy,reconstruct,require_curve


class Interpolation(unittest.TestCase):
    def test_old_peak_is_rejected(self):
        for stored,truth in [(97.2173096,124.0796774),(26.0326908,5.0975298),(float('nan'),5.10)]:
            with self.assertRaises(ValueError):
                require_curve(stored,truth)

    def test_unresolved_energy(self):
        with self.assertRaises(ValueError):
            check_energy(dict(energy=.066),24000,250)

    def test_coordinates(self):
        x=np.linspace(0,1,SIZE[1])[None,:]
        y=np.linspace(0,1,SIZE[0])[:,None]
        t=.25*x+.5*y
        y0=np.array([0,.015,.4,.75,1.])
        beta=2*np.arcsin(y0*y0)
        for frac in (0,.145,.423,1):
            got=reconstruct(t,beta,.06*(1/.06)**frac)
            np.testing.assert_allclose(got,.25*y0+.5*frac,atol=1.e-12)

    def test_bad_table(self):
        for t in (np.zeros((127,512)),np.full(SIZE,np.nan),np.full(SIZE,1.001),np.full(SIZE,-.1)):
            with self.assertRaises(ValueError):
                reconstruct(t,np.array([0.]),.06)


if __name__=='__main__':
    unittest.main()
