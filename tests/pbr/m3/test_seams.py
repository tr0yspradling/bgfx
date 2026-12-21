import unittest
import numpy as np
from seams import compare,query,probes

class MatchedDirections(unittest.TestCase):
    def setUp(self):
        self.rays=query(3)[:,1:]
        c=.5+.45*self.rays/np.linalg.norm(self.rays,axis=1)[:,None]
        self.data=np.column_stack([c,c])

    def test_complete(self):
        keys=probes()
        self.assertEqual([sum(k==what for k,_,_ in keys) for what in ('center','edge','corner')],[6,12,8])
        self.assertEqual(len({label for _,label,_ in keys}),26)
        rows=compare('gradient',self.data,3)
        self.assertEqual(len(rows),130)

    def test_corrupt(self):
        for idx in (0,6,-1):
            wrong=self.data.copy().reshape(5,-1,6)
            wrong[:,idx,2]+=.05
            with self.assertRaises(ValueError):
                compare('gradient',wrong.reshape(-1,6),3)
        for key in ('mip','source','nan'):
            wrong=self.data.copy().reshape(5,-1,6)
            if key=='mip':
                wrong[1,:,:3]*=.95
            elif key=='source':
                wrong[:,:,4]=1-wrong[:,:,4]
            else:
                wrong[0,0,1]=np.nan
            with self.assertRaises(ValueError):
                compare('gradient',wrong.reshape(-1,6),3)

if __name__=='__main__':
    unittest.main()
