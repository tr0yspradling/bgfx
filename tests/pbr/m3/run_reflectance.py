"""M3-T06. Promote the measured production basis after an independent furnace calculation."""
import argparse
import csv
import math
from pathlib import Path
import sys
import numpy as np

from bimg_host import BGFX
from experiment import (build,experiment,require,run_command,sha256,verify,read_json,location)
from furnace_cases import (BUDGET,ROWS,WIDTH,TERMS,SKIES,cases,combine,validate)
from metal_test import basis_for
from run_basis import check_grid

TEST=Path('tests/pbr/m3')
REF=Path('tests/pbr/reference')
TOOL=Path('tools/pbr-bake')
SOURCES=[TEST/n for n in ('run_reflectance.py','bimg_host.py','furnace_cases.py','test_furnace.py',
                          'test_furnace_reference.py','reflectance_test.cpp')]
SOURCES+=[REF/n for n in ('furnace.cpp','quadrature.h','brdf.h')]
SOURCES+=[TOOL/n for n in ('reflectance.h','basis.h')]
SOURCES+=['tests/pbr/m2/run_basis.py','tests/pbr/m2/sample_basis.py']


def truth(path):
    samples=np.empty((2,len(SKIES)*ROWS*WIDTH,6,3))
    maximum=np.zeros(3)
    with path.open() as stream:
        table=csv.DictReader(stream)
        i=0
        for row in table:
            index,mode=divmod(i,2)
            require(int(row['id'])==index and int(row['enabled'])==mode,'wrong furnace row')
            for term,name in enumerate(TERMS):
                samples[mode,index,term]=[float(row[name+'_'+c]) for c in 'rgb']
            maximum=np.maximum(maximum,[float(row[k]) for k in ('delta_1','delta_2','replicate_delta')])
            require(int(row['directional_samples'])==1024**2 and int(row['average_samples'])==64*256**2,
                    'missing refinement')
            i+=1
    require(i==2*len(SKIES)*ROWS*WIDTH and np.max(maximum)<.0005,'unresolved reference')
    output=[]
    for mode,sets in enumerate(samples.reshape(2,len(SKIES),ROWS,WIDTH,6,3)):
        for j,data in enumerate(sets):
            result=np.stack(combine(np.moveaxis(data,2,0)))
            validate(result,SKIES[j],mode)
            output.append(result)
    return np.stack(output),maximum.tolist()


def checked(run):
    folder=location('M3',run)
    report=read_json((folder/'reflectance.json').read_text())
    verify(BGFX,folder/'sources.zip',report['archive'])
    require(report['result']=='pass' and report['task']=='M3-T06' and report['run']==run
        and report['request']['cases']==cases() and report['request']['limit']==BUDGET
        and report['reference']==sha256(folder/'oracle.stdout')
        and report['table']==sha256(folder/'reflectance.bin')==sha256(basis_for(report['request'])),
        'need verified reflectance evidence')
    return folder,report


def assess(dest,report):
    req=report['request']
    verified=basis_for(req)
    previous=read_json(verified.with_name('basis.json').read_text())
    verify(BGFX,verified.with_name('sources.zip'),previous['archive'])
    report.update(basis_manifest=sha256(verified.with_name('basis.json')),numpy=np.__version__)
    run_command(dest,report,'offline',[sys.executable,'-B',TEST/'test_furnace.py','-v'])
    reference=build(dest,report,'reference',[REF/'furnace.cpp'])
    run_command(dest,report,'controls',[sys.executable,'-B',TEST/'test_furnace_reference.py',reference,'-v'])
    inputs=dest/'samples.txt'
    np.savetxt(inputs,np.array(req['cases'],dtype=np.float32),fmt='%.17g')
    run_command(dest,report,'oracle',[reference,inputs])
    values,maxima=truth(dest/'oracle.stdout')
    report.update(reference=sha256(dest/'oracle.stdout'),inputs=sha256(inputs),delta=maxima,
                  shape=values.shape)
    binary=build(dest,report,'integration',[TEST/'reflectance_test.cpp'])
    data=dest/'reflectance.bin'
    log=run_command(dest,report,'table',[binary,data])
    require(log.startswith('revision=2 samples=32768 workers=4,8 identical bytes=1048576 '),
            'incomplete matched table')
    row=np.fromfile(data,'<f4').astype(float).tolist()
    error=check_grid(row,'sqrt')
    # Reconstruct each of the first eight horizontal intervals linearly
    # in view cosine. Its difference from the x=sqrt(mu) linear weight
    # is (t²-t)/(2i+1). Integrate this change exactly against 4x³dx.
    w=[-4*sum(math.comb(3,k)*i**(3-k)/((k+2)*(k+3)) for k in range(4))
       /((2*i+1)*255**4) for i in range(8)]
    step=np.diff(np.array(row).reshape(256,256,4)[:,:9,:2],axis=1)
    change=float(np.max(abs(np.einsum('i,yic->yc',w,step))))
    require(change<1.1e-10 and error+change<8.e-8,'incompatible hemispherical average')
    report['mean_interpolation_change']=change
    require(data.read_bytes()==verified.read_bytes(),'incompatible independent table evidence')
    report.update(table=sha256(data),mean_error=error,table_log=log.strip())


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run_id')
    p.add_argument('--basis',required=True)
    args=p.parse_args()
    req=dict(basis=args.basis,cases=cases(),limit=BUDGET,seeds=[7801,8901],
             directional=[512*512,512*1024,1024*1024],means=[64*128*128,64*128*256,64*256*256],
             scene='uniform sky and directional source, linear RGB',storage='v2 sqrt RGBA32F')
    sys.exit(experiment(args.run_id,'M3-T06','ENV-03','reflectance.json',SOURCES,req,assess))
