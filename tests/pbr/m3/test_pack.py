"""ENV-02 publisher tests. Optional full controls run on a private copy of a real bake."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'tools/pbr-bake'))
import pack

directory=None
if __name__=='__main__' and len(sys.argv)>1 and not sys.argv[1].startswith('-'):
    directory=Path(sys.argv.pop(1)).resolve()


def leaves(value):
    if type(value)==dict:
        for k,v in value.items():
            for tail in leaves(v):
                yield (k,*tail)
    elif type(value)==list:
        for k,v in enumerate(value):
            for tail in leaves(v):
                yield (k,*tail)
    else:
        yield ()


def changed(data,path):
    out=deepcopy(data)
    obj=out
    for k in path[:-1]:
        obj=obj[k]
    old=obj[path[-1]]
    obj[path[-1]]=old+'!' if type(old)==str else old+1 if type(old) in (int,float) else True
    return out


class Rules(unittest.TestCase):
    def test_unique(self):
        self.assertRaises(ValueError,pack.decode,b'{"a":1,"a":1}')
        for bad in [b'NaN',b'-Infinity',b'1e400']:
            self.assertRaises(ValueError,pack.decode,bad)
        self.assertRaises(ValueError,pack.canonical,dict(bad=float("inf")))
        self.assertEqual(pack.key({'b':2,'a':1}),pack.key(dict(a=1,b=2)))
        self.assertNotEqual(pack.key({'b':2,'a':1}),pack.key(dict(a=1,b=True)))

    def test_request(self):
        args=dict(author='original',license='terms',units='radiance',color_space='linear-srgb',
                  scale=.5,light=[0,0,-2,24000,20,10,0],generator={'seed':4})
        spec=pack.source('a'*64,512,256,**args)
        self.assertEqual(pack.light_values(spec),[0,0,-1,24000,10,5,0])
        for key,value in [('author',' '),('license',None),('units',''),('scale',True),('scale',0),
                          ('color_space','srgb'),('light',[1]*5),('light',[0,0,0,10000,1,1,1]),
                          ('light',[1,0,0,66000,1,1,1]),('light',[1,0,0,5500,0,0,0]),
                          ('light',[1,0,0,5500,0,200000,0]),('light',[1,0,0,5500,1,-1,0]),
                          ('light',[1,0,0,5500,1,0,float('nan')]),('generator',[1])]:
            self.assertRaises(ValueError,pack.source,'a'*64,512,256,**dict(args,**{key:value}))
        for digest,w,h in [('g'*64,512,256),('a'*64,1,1),('a'*64,8192,4096),('a'*64,2.,1)]:
            self.assertRaises(ValueError,pack.source,digest,w,h,**args)

    def test_publish_failure(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve()
            path=root/'sky.exr'
            path.write_bytes(b'input')
            dest=root/'out'
            args=dict(author='author',license='terms',units='radiance',color_space='linear-srgb',
                      scale=1.,light=None,generator=None)
            with patch.object(pack,'tool_identity',return_value={}), patch.object(pack,'invoke') as call:
                call.return_value='2048 1024'
                with self.assertRaises((ValueError,OSError)):
                    pack.publish(path,dest,path,2,**args)
                self.assertTrue(call.called)
                self.assertEqual(list(root.iterdir()),[path])
                dest.mkdir()
                (dest/'prior').write_text('original')
                call.reset_mock()
                with self.assertRaises(ValueError):
                    pack.publish(path,dest,path,2,**args)
                self.assertFalse(call.called)
                self.assertEqual((dest/'prior').read_text(),'original')
                link=root/'alias'
                link.symlink_to(path)
                with self.assertRaises(ValueError):
                    pack.publish(link,root/'second',path,2,**args)
                self.assertFalse(call.called)


@unittest.skipUnless(directory,'needs a baked directory')
class Baked(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name).resolve()/'copy'
        shutil.copytree(directory,cls.root)
        cls.manifest=cls.root/'bake-manifest.json'
        cls.data=json.loads(cls.manifest.read_bytes())
        cls.expected=cls.data['key'],cls.data['index']['sha256']
        pack.verify(cls.root,*cls.expected)

    def fail_check(self):
        self.assertRaises((ValueError,OSError),pack.verify,self.root,*self.expected)

    def test_every_field(self):
        raw=self.manifest.read_bytes()
        checked=0
        try:
            for path in leaves(self.data):
                change=changed(self.data,path)
                if path[0]=='inputs':
                    self.assertNotEqual(pack.key(change['inputs']),self.expected[0],path)
                self.manifest.write_bytes(pack.canonical(change))
                self.fail_check()
                checked+=1
            print('metadata mutations',checked)
            incomplete=deepcopy(self.data)
            del incomplete['payloads']['source']['sha256']
            self.manifest.write_bytes(pack.canonical(incomplete))
            self.fail_check()
            self.manifest.write_bytes(b'{"key":"duplicate",'+raw[1:])
            self.fail_check()
        finally:
            self.manifest.write_bytes(raw)

    def test_pinned(self):
        a,b=self.expected
        for wrong in [('a'*64,b),(a,'b'*64)]:
            self.assertRaises(ValueError,pack.verify,self.root,*wrong)

    def test_float_mean_deficit(self):
        bad=bytearray((self.root/'basis.ktx').read_bytes())
        # A double can represent the mean deficit at this midpoint.
        # The runtime's float32 sum rounds to one and loses it.
        for x in range(256):
            struct.pack_into('<4f',bad,68+16*(256+x),1.-2**-24,2**-25,1.-2**-24,2**-25)
        self.assertRaises(ValueError,pack.validate_payload,'basis',bad,False)
        for x in range(256):
            struct.pack_into('<4f',bad,68+16*(256+x),1.-2**-24,0.,1.-2**-24,0.)
        pack.validate_payload('basis',bad,False)

    def test_reversed_averages(self):
        bad=bytearray((self.root/'basis.ktx').read_bytes())
        for i in range(76,len(bad),16):
            bad[i:i+4],bad[i+4:i+8]=bad[i+4:i+8],bad[i:i+4]
        self.assertRaises(ValueError,pack.validate_payload,'basis',bad,False)

    def test_files(self):
        for name in ('source.ktx','diffuse.ktx','specular.ktx','basis.ktx','compact.ktx','environment.bin'):
            file=self.root/name
            saved=file.read_bytes()
            alternate=self.root.parent/name
            file.rename(alternate)
            try:
                self.fail_check()
                file.symlink_to(alternate)
                self.fail_check()
                file.unlink()
                for value in [saved[:-1],saved+b'x',bytes([saved[0]^1])+saved[1:]]:
                    file.write_bytes(value)
                    self.fail_check()
                if name=='basis.ktx':
                    # Reorder both directional channels, retaining type and extents.
                    bad=bytearray(saved)
                    for i in range(68,len(bad),16):
                        bad[i:i+4],bad[i+4:i+8]=bad[i+4:i+8],bad[i:i+4]
                    file.write_bytes(bad)
                    self.fail_check()
                    self.assertRaises(ValueError,pack.validate_payload,'basis',bad,False)
                if name=='specular.ktx':
                    # Same bytes per face, but replace -X with +X on the first level.
                    n=struct.unpack_from('<I',saved,64)[0]
                    if saved[68:68+n]!=saved[68+n:68+2*n]:
                        file.write_bytes(saved[:68+n]+saved[68:68+n]+saved[68+2*n:])
                        self.fail_check()
            finally:
                if file.is_symlink():
                    file.unlink()
                alternate.replace(file)
            self.assertEqual(file.read_bytes(),saved)
        pack.verify(self.root,*self.expected)


if __name__=='__main__':
    unittest.main()
