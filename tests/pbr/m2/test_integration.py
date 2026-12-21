"""BRDF-02 reader controls for the independent integration record."""
import unittest
from run_integration import convergence, check_lobes


class Integration(unittest.TestCase):
    def test_two_refinements_and_independent_partitions(self):
        h = [(262144,.4,.4),(524288,.400001,.4),(1048576,.4,.4)]
        self.assertLess(convergence(h),.00001)
        for bad in (h[:2], h[1:], h[1:]+h[:1], [h[0],h[0],h[-1]],
                    [(262144,.45,.45),*h[1:]], [(n,a,b+0.1) for n,a,b in h],
                    [h[0],(524288,float('inf'),.4),h[2]]):
            with self.subTest(history=bad), self.assertRaises(ValueError):
                convergence(bad)

    def test_crosscheck_energy(self):
        check_lobes(1,1,True,.5,.5,0,1)
        check_lobes(.25,.4,False,.05,0,.1,.15)
        for bad in [(1,1,True,.7,.4,0,1.1), (1,1,True,.7,0,0,.7), (.5,1,True,1,0,0,1),
                    (.4,0,True,.3,-.1,.2,.4),(.4,1,True,.1,.1,.1,.3),
                    (1,0,False,.8,.1,.1,1), (.1,.5,False,.05,0,.1,.2)]:
            with self.subTest(values=bad), self.assertRaises(ValueError):
                check_lobes(*bad)
