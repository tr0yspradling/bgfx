"""M3-T06. Measure single scattering, repeated bounces and diffuse on native Metal."""
import argparse
import csv
import sys
import numpy as np

from run_reflectance import checked,truth,TEST
from experiment import build,experiment,require,run_command,sha256
from furnace_cases import (BUDGET,WIDTH,ROWS,MODES,MATERIALS,NORMALS,LUX,LIGHTS,SKIES,validate,relative)
from images import metrics,write_exr
from metal_test import SWATCH,HERE,basis_for,frame,swatches

SOURCES=SWATCH+[TEST/'furnace_cases.py',TEST/'run_furnace.py',TEST/'run_reflectance.py',
    HERE/'lighting.cpp','tests/pbr/m1/mock_device.h','tests/pbr/m1/package_id.py']


def compare(dest,report,frames,expected):
    require(len(frames)==4*len(MODES),'incomplete furnace sweep')
    a=np.stack(frames).reshape(4,len(MODES),ROWS,WIDTH,4)
    require(np.all(a[...,3]==1),'missing coverage')
    actual=a[...,:3]
    for name,planes in [('furnace',actual),('reference',expected),('absolute',abs(actual-expected))]:
        # Each block has one row per material, one column per surface normal.
        write_exr(dest/(name+'.exr'),planes.reshape(-1,WIDTH,3))
    records=[]
    errors=[]
    for group,(sky,enabled) in enumerate((s,e) for e in (0,1) for s in SKIES):
        try:
            validate(actual[group],sky,enabled)
        except ValueError as exc:
            errors.append(str(exc))
        for i,mode in enumerate(MODES):
            for y,(r,metal,*_) in enumerate(MATERIALS):
                obs=actual[group,i,y:y+1]
                ref=expected[group,i,y:y+1]
                for k,(channel,stats) in enumerate(metrics(obs,ref).items()):
                    x=stats.pop('xy')[0]
                    row=dict(sky=group%2,compensated=enabled,mode=mode,material=y,r=r,m=metal,
                             channel=channel,**stats,worst_column=x,test=obs[0,x,k],reference=ref[0,x,k])
                    records.append(row)
                    if row['nrms']>BUDGET:
                        errors.append(row)
    with (dest/'furnace.csv').open('x',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)
    # Switching compensation off for either path must be visible. Isolating
    # the wrong term or introducing an extra pi must also fail.
    controls={}
    for j,name in [(1,'direct'),(6,'sky')]:
        off=actual[0,j,-5,0]
        on=actual[2,j,-5,0]
        controls[name+'_single_only']=relative(off,on)
    controls['diffuse_pi']=relative(actual[2,7]*np.pi,expected[2,7])
    controls['absorption']=relative(actual[2,6,::5],expected[2,6,1::5])
    controls['swapped']=relative(actual[2,9],expected[2,8])
    require(min(controls.values())>BUDGET,'insensitive furnace control')
    report.update(rows=len(records),worst=max(records,key=lambda r:r['nrms']),
                  by_mode={m:max(r['nrms'] for r in records if r['mode']==m) for m in MODES},
                  max_scaled_absolute=relative(actual,expected),controls=controls,
                  perfect_error=max(float(np.max(abs(actual[g,6,::5,:-2]/SKIES[g%2]-1))) for g in (2,3)),
                  rough_white=[actual[g,6,-5,0].tolist() for g in (0,2)],
                  rough_conductor=actual[2,6,-4,0].tolist(),failures=len(errors),first=errors[:10])
    require(not errors,f'failed energy checks {errors[:2]}')
    require(report['max_scaled_absolute']<=BUDGET,'isolated grazing sample outside error budget')


def run(dest,report):
    folder,inputs=checked(report['request']['reference'])
    report['reference']=sha256(folder/'reflectance.json')
    report['basis_evidence']=inputs['table']
    report['convergence']=inputs['delta']
    target=truth(folder/'oracle.stdout')[0]
    for mode in ('debug','release','sanitize'):
        binary=build(dest,report,'state-'+mode,[HERE/'lighting.cpp','src/pbr.cpp'],mode=mode,
                     flags=['-DBGFX_CONFIG_PBR=1','-DBGFX_PBR_MOCK_DEVICE=1','-Iinclude','-x','objective-c++'])
        run_command(dest,report,'state-'+mode,[binary,basis_for(report['request'])])
    frames=swatches(dest,report)
    require(report['table_sha256']==inputs['table'],'unverified table')
    compare(dest,report,frames,target)


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('run_id')
    ap.add_argument('--reference',required=True)
    ap.add_argument('--package',required=True)
    ap.add_argument('--device',default='Apple M3 Max')
    args=ap.parse_args()
    _,inputs=checked(args.reference)
    series=[dict(frame(m,light=LIGHTS[index],lux=LUX),sky=sky,compensated=enabled)
            for enabled in (False,True) for index,sky in enumerate(SKIES) for m in MODES]
    request=dict(vars(args),normals=NORMALS,materials=MATERIALS,frames=series,limit=BUDGET,
                 basis=inputs['request']['basis'],coverage='per material, mode, sky and channel')
    sys.exit(experiment(args.run_id,'M3-T06','ENV-03','furnace.json',SOURCES,request,run,level='E3'))
