"""Check that an inverted, delayed or stepped strip is detected."""
import unittest
import numpy as np
from run_strip import check_range, check_bytes


class Strip(unittest.TestCase):
    def test_region(self):
        phase=np.linspace(-1,1,30)
        ref=np.stack([2+phase,1+.5*phase,.6+.1*phase],axis=1)
        check_range(ref*1.001,ref)
        for bad in [ref[::-1],ref*.93,np.roll(ref,1,axis=0),ref[1:],ref[:,::-1]]:
            self.assertRaises(ValueError,check_range,bad,ref)
        bad=ref.copy()
        bad[5,0]+=.18
        self.assertRaises(ValueError,check_range,bad,ref)

    def test_display(self):
        colors=np.array([[45,175,80],[60,25,10]],np.uint8)
        check_bytes(colors+1,colors)
        for wrong in [colors[:,::-1],colors-3,colors[:1]]:
            self.assertRaises(ValueError,check_bytes,wrong,colors)


if __name__=='__main__':
    unittest.main()
