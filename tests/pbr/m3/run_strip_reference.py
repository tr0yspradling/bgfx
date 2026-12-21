"""M3-T10 studio strip. Rotate the observer and normal into the original sky."""
import argparse
import math
from pathlib import Path
import sys

import numpy as np

from bimg_host import BGFX, read_json, require, sha256
from experiment import build, experiment, location, run_command, verify
from integral_cases import COUNTS, SEEDS, limits, read_samples, refine
from reference_sky import line, serialize
from skies import studio

HERE=Path('tests/pbr/m3')
REF=Path('tests/pbr/reference')
SOURCES=[HERE/name for name in ('run_strip_reference.py','test_strip_reference.py','bimg_host.py',
                                'integral_cases.py','rotation_cases.py','sky_cases.py',
                                'reference_sky.py','skies.py')]
SOURCES+=[REF/name for name in ('sky_integral.cpp','sky_single.h','sky_wide.h','sky.h',
                                'quadrature.h','brdf.h')]
RANGES=((22,28),(41,47),(60,65),(132,158),(292,296),(315,320))
YAWS=tuple(i/4 for a,b in RANGES for i in range(4*a,4*b+1))
CONTROL=(132,139,145,151,158)
F0=.92
ROUGHNESS=.06


def directions(yaws):
    rows=[]
    for index,yaw in enumerate(yaws):
        angle=math.radians(-yaw)
        direction=[math.sin(angle),0,math.cos(angle)]
        rows.append(line([index,ROUGHNESS,*direction,*direction]))
    return ''.join(rows)


def response(raw):
    """Conductor single scattering plus reciprocal multiple scattering."""
    single=F0*raw[...,:3]+raw[...,3:6]
    loss=1-raw[...,15:17].sum(axis=-1,keepdims=True)
    mean=raw[...,17:19].sum(axis=-1,keepdims=True)
    avg=(1+20*F0)/21
    return single+raw[...,12:15]*loss*avg**2*mean/(1-avg+avg*mean)


def resolve(raw):
    result=response(raw)
    limit=limits['studio']
    checks=dict(raw=refine(raw,limit),resolved=refine(result,limit))
    return result[2:].mean(axis=0),checks


def check_panel(signal,baseline):
    # Removal isolates a single emitter by linearity. At the boundaries
    # the symmetric narrow lobe sees roughly half of the panel intensity.
    fraction=(signal-baseline)/(F0*np.array([2.6,1.72,.84]))
    require(np.allclose(fraction,np.array([0,.5,1,.5,0])[:,None],atol=.025,rtol=0),
            'wrong warm panel orientation, color or coverage')
    return fraction.tolist()


def csv_text(values):
    return 'yaw,R,G,B\n'+''.join(line([yaw,*rgb]).replace(' ',',') for yaw,rgb in zip(YAWS,values))


def evaluate(dest):
    outputs=[]
    stats={}
    for job,yaws in [('studio',YAWS),('removed',CONTROL)]:
        field=studio()
        if job=='removed':
            panel=field['panels'].pop()
            require(panel['phi']==math.radians(-145),'wrong control panel')
        require((dest/(job+'.field')).read_text()==serialize(field)
                and (dest/(job+'.directions')).read_text()==directions(yaws),'changed strip inputs')
        samples=read_samples((dest/(job+'.stdout')).read_text(),len(yaws))
        values,stats[job]=resolve(samples)
        outputs.append(values)
    full,removed=outputs
    stats['panel_fraction']=check_panel(full[[YAWS.index(y) for y in CONTROL]],removed)
    return full,stats


def load_reference(run_id):
    """Return verified linear studio RGB keyed by positive world yaw in degrees."""
    dest=location('M3',run_id)
    report=read_json((dest/'strip.json').read_text())
    require(report['result']=='pass' and report['run']==run_id and report['task']=='M3-T10',
            'invalid strip reference')
    verify(BGFX,dest/'sources.zip',report['archive'])
    for job in ('studio','removed'):
        require(sha256(dest/(job+'.stdout'))==report['processes'][job]['stdout'],'changed integral')
    full,stats=evaluate(dest)
    require(report['checks']==stats and (dest/'strip.csv').read_text()==csv_text(full)
            and sha256(dest/'strip.csv')==report['csv_sha256'],'changed strip result')
    return dict(zip(YAWS,full))


def measure(dest,report):
    report.update(yaws=YAWS,control_yaws=CONTROL,roughness=ROUGHNESS,f0=[F0]*3,metallic=1,
                  seeds=SEEDS,samples_per_domain=COUNTS,limit=limits['studio'])
    run_command(dest,report,'controls',[sys.executable,'-B',HERE/'test_strip_reference.py','-v'])
    oracle=build(dest,report,'sky-integral',[REF/'sky_integral.cpp'])
    for job,yaws in [('studio',YAWS),('removed',CONTROL)]:
        source=studio()
        if job=='removed':
            source['panels'].pop()
        field=dest/(job+'.field')
        path=dest/(job+'.directions')
        field.write_text(serialize(source))
        path.write_text(directions(yaws))
        run_command(dest,report,job,[oracle,field,path,str(report['request']['threads'])])
    full,report['checks']=evaluate(dest)
    path=dest/'strip.csv'
    path.write_text(csv_text(full))
    report['csv_sha256']=sha256(path)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    parser.add_argument('--threads',type=int,choices=range(1,7),default=6)
    args=parser.parse_args()
    sys.exit(experiment(args.run,'M3-T10','ENV-03','strip.json',SOURCES,vars(args),measure))
