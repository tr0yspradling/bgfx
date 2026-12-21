"""The second method must represent every frozen direction, level and channel exactly once."""
import unittest
import numpy as np
from run_incident import parse


class IncidentRows(unittest.TestCase):
    def test_rows(self):
        raw=[f'{i} {j} {262144<<j} '+'1 2 4 '*4 for i in range(2) for j in range(3)]
        valid=parse('\n'.join(raw),2)
        self.assertEqual(valid.shape,(3,2,12))
        np.testing.assert_array_equal(valid[2,1,9:],[1,2,4])
        for changes in (raw[1:],raw+[raw[0]],raw[:1]+raw,raw[::-1],
                        [s.replace('524288','100000') for s in raw],
                        [s.replace('2 4','2 -4') for s in raw],
                        [s.replace('2 4','2 nan') for s in raw]):
            self.assertRaises(ValueError,parse,'\n'.join(changes),2)


if __name__=='__main__':
    unittest.main()
