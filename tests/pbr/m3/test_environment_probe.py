"""Offline controls for the swatch stream and strict native readbacks."""
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from environment_probe import encode, pixels, stage_sky


class ProbeTests(unittest.TestCase):
    normals = [[0,0,1],[0,-1,0]]
    materials = [[.5,0,1,.25,0]]
    frame = dict(sky='studio', mode=20, rotation=[0,0,0,1], intensity=2,
                 view=[1,0,0], light=[0,1,0], lux=[3,4,5], compensated=True, scale=.5)

    def test_layout(self):
        frames = [self.frame,dict(self.frame,sky='axes'),self.frame]
        names,data = encode(self.normals,self.materials,frames)
        self.assertEqual(names,['studio','axes'])
        self.assertEqual(len(data),12+24+20+72*3)
        self.assertEqual(struct.unpack_from('<3I11f',data),
                         (2,1,3,0,0,1,0,-1,0,.5,0,1,.25,0))
        for i,sky in enumerate((0,1,0)):
            self.assertEqual(struct.unpack_from('<3I15f',data,56+72*i),
                             (sky,20,1,1,0,0,0,1,0,3,4,5,.5,0,0,0,1,2))

    def test_opposing_endpoint_normals(self):
        _,data = encode(self.normals,self.materials,[self.frame],cancellation=True)
        self.assertEqual(struct.unpack_from('<3I',data),(0x80000002,1,1))
        with self.assertRaises(ValueError):
            encode(self.normals[:1],self.materials,[self.frame],cancellation=True)

    def test_camera_roll(self):
        _,data = encode(self.normals,self.materials,[self.frame],rolled=True)
        self.assertEqual(struct.unpack_from('<3I',data),(0x40000002,1,1))
        _,data = encode(self.normals,self.materials,[self.frame],tiny=True)
        self.assertEqual(struct.unpack_from('<3I',data),(0x20000002,1,1))
        for args in (dict(rolled=1),dict(tiny=1),dict(rolled=True,tiny=True)):
            with self.assertRaises(ValueError):
                encode(self.normals,self.materials,[self.frame],**args)

    def test_dimensions(self):
        for w,h,f in [(0,1,1),(1,0,1),(1,1,0),(16385,1,1),(1,257,1),(16384,65,1),(1,1,4097)]:
            with self.subTest(w=w,h=h,f=f), self.assertRaises(ValueError):
                encode([self.normals[0]]*w,self.materials*h,[self.frame]*f)
        encode([self.normals[0]]*16384,self.materials*64,[self.frame])

    def test_invalid_vectors(self):
        for n,m in [([[0,0,0]],self.materials),([[1,0]],self.materials),
                    ([[0,0,float('nan')]],self.materials),(self.normals,[[1,0,0,0]]),
                    (self.normals,[[1,0,-.01,0,0]])]:
            with self.assertRaises(ValueError):
                encode(n,m,[self.frame])

    def test_invalid_frames(self):
        for change in [dict(sky='../studio'),dict(mode=-1),dict(mode=21),dict(mode=True),
                       dict(light=[0,0,0]),dict(view=[1,2]),dict(scale=0),dict(scale=1e100),
                       dict(intensity=-1),dict(lux=[0,-1,1]),dict(compensated=1),
                       dict(rotation=[0]*4),dict(rotation=[1,0,0,float('inf')]),dict(extra=0)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                encode(self.normals,self.materials,[dict(self.frame,**change)])
        with self.assertRaises(ValueError):
            encode(self.normals,self.materials,[{}])

    def test_readbacks(self):
        with TemporaryDirectory() as td:
            path = Path(td)/'pixels.bin'
            doc = dict(reads=[[4,4,32,1],[7,7,32,1]],frame_ids=list(range(8)))
            raw = np.arange(16,dtype='<f4').tobytes()
            path.write_bytes(raw)
            data = pixels(path,doc,2,1,2)
            self.assertEqual(data.shape,(2,1,2,4))
            self.assertEqual(data[1,0,1,2],14)
            for read in [[4,4,32,1],[6,7,32,1],[7,7,16,1],[7,7,32,0],[8,8,32,1]]:
                with self.assertRaises(ValueError):
                    pixels(path,dict(doc,reads=[doc['reads'][0],read]),2,1,2)
            for bad in [raw[:-1],raw+b'x',b'\xff'*4+raw[4:]]:
                path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    pixels(path,doc,2,1,2)

    def test_changed_index(self):
        with TemporaryDirectory() as td:
            root = Path(td).resolve()
            (root/'environment.bin').write_bytes(bytes(436))
            with self.assertRaises(ValueError):
                stage_sky(root,root/'stage',dict(index_sha256='0'*64,files={'environment.bin':'0'*64}))


if __name__ == '__main__':
    unittest.main()
