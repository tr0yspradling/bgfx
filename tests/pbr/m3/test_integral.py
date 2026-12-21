"""Controls for independent directional integrals and the frozen comparison patches."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from skies import fields
from reference_sky import serialize
from integral_cases import patches,emit,read_samples,terms,refine,select,limits,sky_inputs

BIN=None


class Crops(unittest.TestCase):
    def test_regions(self):
        for name in ('studio','outdoor'):
            items=patches(name)
            self.assertEqual(len({r.name for r in items}),len(items))
            self.assertEqual({r.material for r in items},
                             {'chrome','polish','paint','ceramic','matte','alloy','rough'})
            for key in ('grazing','terminator','corner','edge'):
                self.assertTrue(any(key in r.name for r in items))
            for r in items:
                self.assertTrue((r.normals@r.view>0).all())
                n,v=sky_inputs(r)
                np.testing.assert_allclose(n@v,r.normals@r.view,atol=1.e-13)
                self.assertTrue(np.min(np.linalg.norm(n,axis=1))>.9999999)
                self.assertEqual(r.normals.shape,(81,3))
                for k,mask in select(r).items():
                    self.assertTrue(mask.any(),k)
                if 'grazing' in r.name:
                    self.assertLess(np.min(n@v),.04)
                if 'terminator' in r.name:
                    self.assertLess(np.min(n@r.key),-.05)
                    self.assertGreater(np.max(n@r.key),.05)
            self.assertEqual(len(emit(items).splitlines()),81*len(items))
        self.assertEqual(limits,dict(studio=.05,outdoor=.10))
        with self.assertRaises(ValueError):
            patches('unexpected')

    def test_missing_and_duplicated_measurement(self):
        for data in ('', '2 0 nan', '1 '*23+'\n'+'1 '*23):
            self.assertRaises(ValueError,read_samples,data,1)

    def test_both_refinements_and_replica(self):
        values=np.ones((4,17,3))
        np.testing.assert_array_equal(refine(values,.05),[0,0,0])
        for i in range(4):
            bad=values.copy()
            bad[i,10,0]=1.014
            with self.subTest(i=i),self.assertRaises(ValueError):
                refine(bad,.05)
        values[:,7,1]=0
        values[2,7,1]=.00013
        self.assertRaises(ValueError,refine,values,.05)


class Integrals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if BIN is None:
            raise unittest.SkipTest('supply sky_integral executable')

    def run_cases(self,lines,workers=2,valid=True):
        with TemporaryDirectory() as td:
            sky=Path(td)/'white'
            file=Path(td)/'cases'
            sky.write_text(serialize(fields()['white']))
            file.write_text(lines)
            cmd=[BIN,sky,file,str(workers)]
            result=subprocess.run(cmd,capture_output=True,text=True)
            self.assertEqual(result.returncode==0,valid,result.stderr)
            return result.stdout

    def test_constants(self):
        text='0 1 0 0 1 0 0 1\n1 .06 0 1 0 .9995498987044118 .03 0\n'
        raw=self.run_cases(text)
        self.assertEqual(raw,self.run_cases(text,workers=1))
        samples=read_samples(raw,2)
        target=samples[-1]
        actual=terms(target,'chrome')
        np.testing.assert_allclose(actual['single'][0],1-np.log(2),atol=1.e-8)
        np.testing.assert_allclose(actual['multiple'][0],np.log(2),atol=2.e-6)
        np.testing.assert_allclose(actual['diffuse'],0,atol=0)
        np.testing.assert_allclose(actual['sky'],1,atol=1.e-5)
        np.testing.assert_allclose(actual['irradiance'],1,atol=1.e-8)
        self.assertTrue((terms(target,'polish')['sky']<1).all())
        with self.assertRaises(ValueError):
            read_samples(raw.replace('262144','262145'),2)
        with self.assertRaises(ValueError):
            read_samples(raw,1)

    def test_bad_cases(self):
        row='0 .48 0 0 1 0 0 1\n'
        for text in ('',row+row,row+'extra',row.replace('.48','nan'),row.replace('0 0 1','0 0 0'),
                     '0 .5 1 0 0 0 0 1','1 .5 1 0 0 1 0 0'):
            self.run_cases(text,valid=False)
        self.run_cases(row,0,False)


if __name__=='__main__':
    BIN=Path(sys.argv.pop(1)).resolve()
    unittest.main()
