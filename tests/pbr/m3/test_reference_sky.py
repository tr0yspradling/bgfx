"""Compare the scalar double reader at arbitrary directions to the continuous T01 source."""
from io import StringIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import numpy as np

from skies import fields,radiance
from reference_sky import serialize

BIN=None


def directions(spec):
    rng=np.random.default_rng(0x8733915)
    d=[*np.eye(3),*-np.eye(3),*rng.normal(size=(1024,3))]
    for light in spec['lobes']:
        d.append(light['axis'])
    for p in spec['panels']:
        for i in (-1,0,1):
            for k in (-1,0,1):
                x=p['phi']+p['half_phi']+p['soft_phi']*i
                y=p['y']-p['half_y']+p['soft_y']*k
                h=np.sqrt(max(0,1-y*y))
                d.append([h*np.sin(x),y,h*np.cos(x)])
    return np.asarray(d)/np.linalg.norm(d,axis=1,keepdims=True)


class Sky(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if BIN is None:
            raise unittest.SkipTest('supply the test_sky binary')

    def test_oracle(self):
        for name,spec in fields().items():
            with self.subTest(name=name),TemporaryDirectory() as temp:
                source=Path(temp)/'field'
                source.write_text(serialize(spec))
                d=directions(spec)
                stream=StringIO()
                np.savetxt(stream,d,fmt='%.17g')
                res=subprocess.run([BIN,source],text=True,input=stream.getvalue(),capture_output=True,check=True)
                rgb=np.loadtxt(StringIO(res.stdout))
                self.assertEqual(rgb.shape,(len(d),6))
                target=radiance(spec,d)
                np.testing.assert_allclose(rgb[:,:3]+rgb[:,3:],target,rtol=2e-11,atol=1e-12)
                np.testing.assert_allclose(rgb[:,:3],radiance(
                    dict(spec,lobes=[x for x in spec['lobes'] if x['sharpness']<4096]),d),rtol=1e-12,atol=1e-12)
                if name in ('studio','outdoor'):
                    with self.assertRaises(AssertionError):
                        np.testing.assert_allclose(rgb[:,:3]+rgb[:,3:],radiance(spec,d*[1,-1,1]),rtol=.01)

    def test_invalid(self):
        row='1 1 1 '+'0 '*9
        sun='0 0 -1 13000 4 6 8'
        panel='0 1 .5 .12 .03 .01 1 1 1'
        for bad in ['',row,row+'0 0 0',row+'10000000 0',row+'0 -1',
                    '-'+row+'0 0',row+'2 0 '+sun+' '+sun,row+'1 0 0 0 0 4 5 6 7',
                    row+'0 1 '+panel.replace('.12','.7'),row+'0 1 '+panel.replace('.03','0')]:
            with self.subTest(bad=bad),TemporaryDirectory() as temp:
                source=Path(temp)/'field'
                source.write_text(bad)
                self.assertEqual(subprocess.run([BIN,source],input=b'').returncode,1)


if __name__=='__main__':
    BIN=Path(sys.argv.pop(1)).resolve()
    unittest.main()
