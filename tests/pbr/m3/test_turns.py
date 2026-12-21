"""Negative controls for the two closed turns and their movie receipts."""
import unittest
from run_turns import check_angles, check_movie


class Turns(unittest.TestCase):
    def test_angles(self):
        correct=([i/4 for i in range(1440)]+[0])*2
        check_angles(correct)
        for wrong in [correct[:-1],correct[1:]+[0],correct[::-1],correct+correct[:1],
                      list(range(360))*2,correct[:1441]+[0]*1441]:
            self.assertRaises(ValueError,check_angles,wrong)

    def test_movie(self):
        valid=dict(width=1440,height=960,frames=1440,fps=60,duration_seconds=24,bytes=8000,
                   mean_abs_error=1.2,rmse=1.7,worst_frame_mae=3,max_abs_error=102)
        check_movie(valid,8000)
        for key,x in dict(width=1441,height=1440,frames=1439,fps=30,duration_seconds=14.99,
                          bytes=7999,mean_abs_error=4.,rmse=13.,worst_frame_mae=6.1,
                          max_abs_error=256).items():
            self.assertRaises(ValueError,check_movie,dict(valid,**{key:x}),8000)


if __name__=='__main__':
    unittest.main()
