"""Controls for the captured material study and its fixed camera and light."""
from copy import deepcopy
import unittest
import numpy as np
from review_cases import (poses,check_plan,check_sum,check_repeat,inspect_panorama,
                          check_sweep,box_masks,check_materials,OBJECTS,check_horizon)


class Study(unittest.TestCase):
    def test_poses(self):
        rows=poses()
        check_plan(rows)
        self.assertTrue(len(rows)>=50)
        check_plan(poses(True),True)
        for changed in (rows[1:],rows+rows[:1],rows[::-1]):
            self.assertRaises(ValueError,check_plan,changed)
        for change in [dict(angle=10),dict(mode=4),dict(intensity=0),dict(labels=False),
                       dict(orbit=True),dict(light=[1,0,0]),dict(eye=[0,0,-1]),dict(lux=[2,3,2])]:
            bad=deepcopy(rows)
            bad[0].update(change)
            self.assertRaises(ValueError,check_plan,bad)

    def test_sum(self):
        a=np.ones((20,10,4),float)
        a[4,1,:3]=0
        total=a.copy()
        total[:,:,:3]*=2
        check_sum(total,a,a)
        for value in (.0001,np.nan,1.,-1.):
            bad=total.copy()
            bad[4,1,0]=value
            self.assertRaises(ValueError,check_sum,bad,a,a)
        a[1,1,3]=.5
        self.assertRaises(ValueError,check_sum,total,a,a)

    def test_repeat(self):
        valid=[dict(display='a'*64,hdr='b'*64)]*10
        check_repeat(valid)
        for changed in (valid[1:],valid[:9]+[dict(valid[0],display='e'*64)],
                        valid[:9]+[dict(valid[0],hdr='f'*64)]):
            self.assertRaises(ValueError,check_repeat,changed)

    def test_horizon(self):
        normals=np.zeros((6,10,4))
        normals[:,:8]=[.5,.5,1,1]
        info=np.zeros((3,5,4))
        info[:,:4,3]=1
        info[2,3,2]=.125
        self.assertEqual(check_horizon(info,normals),1)
        for x in (0,.4,1.):
            bad=info.copy()
            bad[2,3,2]=x
            self.assertRaises(ValueError,check_horizon,bad,normals)
        # Values within half an ULP of the horizon lose their sign in
        # the display encoding. The diagnostic tests the raw direction.
        normals[1,2,:3]=[1,.5,.5]
        self.assertEqual(check_horizon(info,normals),1)
        changed=info.copy()
        changed[0,1,0]=.25
        self.assertRaises(ValueError,check_horizon,changed,normals)
        normals[1,2,:3]=[.5,.5,0]
        self.assertRaises(ValueError,check_horizon,info,normals)

    def test_strip(self):
        ramp=np.linspace(0.,1.,1100)
        data=np.array([np.ones_like(ramp),ramp,np.maximum(.06,ramp)**2,np.ones_like(ramp)]).T
        check_sweep(data)
        for bad in (data[::-1],np.roll(data,80,axis=0),np.round(data,1),data[:,[0,2,1,3]]):
            self.assertRaises(ValueError,check_sweep,bad)

    def test_materials(self):
        colors=np.zeros((1280,1920,4),np.float32)
        params=np.zeros_like(colors)
        for o in OBJECTS:
            r,m,*rgb=o['material']
            x0,y0,x1,y1=o['box']
            colors[y0:y1,x0:x1]=rgb+[1]
            params[y0:y1,x0:x1]=[m,r,r*r,1]
        masks=box_masks(colors)
        check_materials(colors,params,masks)
        self.assertRaises(ValueError,check_materials,params,colors,masks)
        self.assertRaises(ValueError,box_masks,np.zeros_like(colors))
        self.assertRaises(ValueError,inspect_panorama,np.zeros((1280,1920,3),np.uint8))


if __name__=='__main__':
    unittest.main()
