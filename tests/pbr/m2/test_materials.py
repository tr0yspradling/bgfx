"""Known decoded samples and reader mutations for M2-T03."""
from copy import deepcopy
import unittest
from run_materials import compare, expected


class MaterialProducts(unittest.TestCase):
    def test_channels(self):
        records=expected()
        self.assertEqual(compare(records),0)
        self.assertAlmostEqual(records["boundary"][0],0.003035269835488375)
        self.assertAlmostEqual(records["boundary"][1],0.003346535763899161)
        for label,idx,x in (("mapped",0,.5),("mixed",3,.0031),("mixed",4,.208),("mixed",5,.425),
                            ("at",7,.06),("low",5,.06),("above",6,.06),("large",10,0.0),
                            ("mapped",6,float("nan")),("swapped",4,.68)):
            bad=deepcopy(records)
            bad[label][idx]=x
            with self.subTest(name=label,i=idx), self.assertRaises(ValueError):
                compare(bad)
        del records["factor"]
        with self.assertRaises(ValueError):
            compare(records)
