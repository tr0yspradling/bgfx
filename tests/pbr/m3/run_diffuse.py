"""M3-T04. Compare the projected solid-angle sum with independent sky integrals."""
import argparse
import csv
from pathlib import Path
import sys

import numpy as np

from bimg_host import FLAGS,libraries
from diffuse_cases import IDS,LIMIT,PEAK,SAMPLES,accept,analytical,directions,stats
from diffuse_oracle import irradiance
from experiment import build,experiment,require,run_command,sha256
from run_cube import CUBE,TEST,TOOL
from run_skies import checked,SOURCES as SKY_SOURCES

SHARED=CUBE+[TOOL/'convolution.h']
DIFFUSE=[TOOL/'diffuse.cpp',TOOL/'diffuse.h']
SOURCES=SHARED+DIFFUSE+SKY_SOURCES+[TEST/n for n in (
    'run_cube.py','panorama_checks.py','cube_oracle.py','seams.py','bimg_host.py',
    'cosine_candidate.inl','diffuse_check.cpp','diffuse_cells.cpp','diffuse_cases.py',
    'test_diffuse.py','diffuse_oracle.py','test_diffuse_oracle.py','run_diffuse.py')]
CHANNELS=['R','G','B']


def oracle(name,spec,report):
    if name in ('color','white','gradient'):
        return analytical(name)
    normals=directions()
    # Lossless ring integration and piecewise panel integration reduce
    # the independent hemisphere to one-dimensional Gauss rules.
    values=np.concatenate([irradiance(spec,block,32) for block in np.array_split(normals,32)])
    a,b,c=values[IDS],irradiance(spec,normals[IDS],64),irradiance(spec,normals[IDS],128)
    delta=[float(np.max(abs(x-y))) for x,y in [(b,a),(c,b)]]
    report['refinements'][name]=delta
    require(max(delta)<1e-8,'insufficient diffuse convergence')
    return values


def exercise(dest,report):
    ref,r=checked(report['request']['reference'])
    report['reference_sha256']=sha256(ref.parent/'skies.json')
    for f in ['test_diffuse.py','test_diffuse_oracle.py']:
        run_command(dest,report,f,[sys.executable,'-B',TEST/f,'-v'])
    for mode in ['debug','release','sanitize']:
        label='sums-'+mode
        exe=build(dest,report,label,[TEST/'diffuse_cells.cpp',TOOL/'cube.cpp',TOOL/'diffuse.cpp'],mode=mode)
        require('passed 576 ungrouped sums' in run_command(dest,report,label,[exe]),'ungrouped reference')
    exe=build(dest,report,'diffuse',[*filter(lambda p:p.suffix=='.cpp',SHARED+DIFFUSE),
                     TEST/'diffuse_check.cpp'],flags=FLAGS,libs=libraries(report))
    report.update(results={},refinements={},files={},numpy=np.__version__)
    normals=directions()
    def bake(name,edge,tag,count=0,jobs=8,scale=1):
        key=name+'-'+tag
        path=dest/(key+'.rgb32f')
        run_command(dest,report,key,[exe,ref/(name+'.exr'),str(edge),str(count),str(jobs),str(scale),path])
        report['files'][path.name]=sha256(path)
        return np.fromfile(path,dtype='<f4').reshape(SAMPLES,3)

    path=dest/'diffuse.csv'
    with path.open('x',newline='') as output:
        writer=csv.writer(output)
        writer.writerow(['sky','face','x','y','nx','ny','nz']+[f'{field}_{c}' for field in
            ['reference','float','half','absolute'] for c in CHANNELS])
        for name,edge in report['request']['cases']:
            expected=oracle(name,r['request']['fields'][name],report)
            if name=='sun':
                trial=bake(name,edge,'cosine-4096',4096)
                report['cosine_4096']=stats(expected,trial)
                require(report['cosine_4096']['peak']>PEAK,'cosine baseline no longer reproduced')
            actual=bake(name,edge,'original')
            result=report['results'][name]={'float':accept(name,expected,actual)}
            half=actual.astype(np.float16).astype(float)
            result['half']=accept(name,expected,half)
            if name in ('color','white'):
                try:
                    accept(name,expected,actual*np.pi)
                except ValueError:
                    result['pi_rejected']=True
                else:
                    raise ValueError('extra pi accepted')
            if name!='gradient':
                high=bake(name,edge,'doubled',scale=2)
                result['double']=stats(2*actual,high)
                result['double_half']=stats(2*half,high.astype(np.float16))
                require(max(result['double']['peak'],result['double_half']['peak'])<=.01,'doubling error')
            if name in ('sun','outdoor','studio'):
                repeat=bake(name,edge,'repeat',jobs=3)
                require(repeat.tobytes()==actual.tobytes(),'nondeterministic diffuse')
                result['repeat_identical']=True
            for i in range(SAMPLES):
                writer.writerow([name,i//1024,i%32,(i//32)%32,*normals[i],*expected[i],*actual[i],
                                 *half[i],*np.abs(expected[i]-actual[i])])
    report['diffuse_sha256']=sha256(path)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('run_id')
    ap.add_argument('--reference',required=True)
    args=ap.parse_args()
    request=dict(reference=args.reference,limit=LIMIT,max_relative=PEAK,edge=32,
        algorithm='projected solid angle per canonical texel, exact linear tile sums on facing blocks',
        normalization='divide by total projected solid angle to preserve a constant sky',
        reference_orders=[32,64,128],workers=[8,3],control='4096 midpoint Hammersley seed zero',
        cases=[('white',512),('color',512),('gradient',512),('sun',1024),('studio',512),('outdoor',1024)])
    return experiment(args.run_id,'M3-T04','ENV-03','diffuse.json',SOURCES,request,exercise)

if __name__=='__main__':
    sys.exit(main())
