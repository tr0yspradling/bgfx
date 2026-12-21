"""Display, HDR and layer controls. All frames use top-left image coordinates."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import numpy as np
from run_stills import read_display, check_encode, check_layers, check_view, panorama
from images import write_png
from grid_cases import display_bytes


class Stills(unittest.TestCase):
    def test_display(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.png'
            rgb=np.arange(120,dtype='u1').reshape(4,10,3)
            write_png(path,rgb)
            np.testing.assert_array_equal(read_display(path,10,4),rgb)
            self.assertRaises(ValueError,read_display,path,4,10)
            data=path.read_bytes()
            for bad in (data[:-3],data[:31]+b'\x7f'+data[32:],data[:40],data+data):
                path.write_bytes(bad)
                self.assertRaises(ValueError,read_display,path,10,4)

    def test_encoded(self):
        hdr=np.ones((3,20,4),float)
        hdr[:,:,:3]=np.linspace(0,4,20)[None,:,None]*[.8,.2,1.]
        rgb=display_bytes(hdr[:,:,:3]).astype('u1')
        self.assertEqual(check_encode(hdr,rgb,False),0)
        for bad in (rgb[:,:,::-1],rgb+3,display_bytes(rgb/255.,True),display_bytes(hdr[:,:,:3],True)):
            self.assertRaises(ValueError,check_encode,hdr,bad,False)
        hdr[:,:,3]=0.
        self.assertRaises(ValueError,check_encode,hdr,rgb,False)

    def test_panorama(self):
        expected=panorama('studio',90)
        check_view(expected,expected)
        for bad in (panorama('studio',-90),panorama('outdoor',90),expected[:,::-1],np.zeros_like(expected)):
            self.assertRaises(ValueError,check_view,bad,expected)

    def test_layers(self):
        direct=np.full((4,10,4),.3)
        env=np.full_like(direct,.2)
        total=direct+env
        double=env*2
        for a in (direct,env,total,double):
            a[:,:,3]=1
        rows=dict(combined=total,direct=direct,environment=env,diffuse=env,specular=direct,
                  zero=direct,double=double)
        check_layers(rows)
        for bad in (dict(zero=env),dict(double=total),dict(direct=total),dict(diffuse=total)):
            self.assertRaises(ValueError,check_layers,dict(rows,**bad))


if __name__=='__main__':
    unittest.main()
