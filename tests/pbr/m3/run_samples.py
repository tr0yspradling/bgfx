"""Freeze native ENV-03 swatches for comparison with independently converged CPU references."""
import argparse
import sys
import numpy as np
from environment_probe import capture,HERE,SOURCES,pixels
from run_integral import CASES
from experiment import BGFX,experiment,location,read_json,require,run_command,sha256,verify
from differences import PLAN,slabs,extract
from integral_cases import MATERIALS,limits,patches

INPUTS=CASES+[HERE/p for p in ('run_integral.py','run_samples.py','differences.py','test_differences.py')]
INPUTS+=['tests/pbr/m2/images.py',*SOURCES]


def configuration(sky):
    normals,frames,mapping=slabs(sky,patches(sky))
    return dict(frames=frames,normals=normals.tolist(),mapping={k:list(v) for k,v in mapping.items()})


def measured(run):
    base=location('M3',run)
    report=read_json((base/'swatches.json').read_text())
    verify(BGFX,base/'sources.zip',report['archive'])
    req=report['request']
    require(report['run']==run and report['task']=='M3-T09' and report['result']=='pass'
            and req['mapping']==PLAN and req['materials']==list(MATERIALS.values())
            and len(report['captures'])==len(limits),'incomplete GPU run')
    output={}
    for sky,row in zip(limits,report['captures']):
        cfg=configuration(sky)
        dest=base/row['directory']
        require(cfg==req[sky] and row['skies']==[sky] and row['bakes']==req['bakes']
                and row['pixels_sha256']==sha256(dest/'pixels.bin')
                and row['swatches_sha256']==sha256(dest/'swatches.bin'),'changed samples')
        gpu=pixels(dest/'pixels.bin',row['host'],len(cfg['normals']),len(MATERIALS),len(cfg['frames']))
        output[sky]={r.name:extract(gpu,cfg['mapping'],r) for r in patches(sky)}
    return output,report,sha256(base/'swatches.json')


def measure(dest,report):
    req=report['request']
    run_command(dest,report,'controls',[sys.executable,'-B',HERE/'test_differences.py','-v'])
    for sky in limits:
        cfg=req[sky]
        colors=capture(dest,report,req['bakes'],cfg['normals'],req['materials'],cfg['frames'])
        for p in patches(sky):
            extract(colors,cfg['mapping'],p)
    report['scope']='Strict native readbacks only. Evaluate with run_differences.py before acceptance.'


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    parser.add_argument('--bakes',required=True)
    parser.add_argument('--package',choices=('Debug','Release'),required=True)
    parser.add_argument('--device',default='Apple M3 Max')
    req=vars(parser.parse_args())
    req.update(mapping=PLAN,materials=list(MATERIALS.values()),**{k:configuration(k) for k in limits})
    sys.exit(experiment(req['run'],'M3-T09','ENV-03','swatches.json',INPUTS,req,measure,level='E3'))
