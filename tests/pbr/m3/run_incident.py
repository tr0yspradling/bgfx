"""An independent light-space check of every GGX integral and continuous normalized prefilter."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
import sys
import numpy as np
from run_integral import BGFX,CASES,HERE,REF,setup,serialize
from integral_cases import AREA,COUNTS,emit,limits,patches
from experiment import build,experiment,location,read_json,require,run_command,sha256,verify

SOURCES=CASES+[HERE/f for f in ('run_integral.py','run_incident.py','test_incident_rows.py',
                               'test_sky_incident.py')]+[REF/'sky_incident.cpp']


def parse(raw,count):
    a=np.loadtxt(StringIO(raw),ndmin=2)
    require(a.shape==(3*count,15) and np.isfinite(a).all() and a.min()>=0,'invalid hemisphere integral')
    rows=a.reshape(count,3,15)
    require((rows[:,:,0]==np.arange(count)[:,None]).all() and (rows[:,:,1]==np.arange(3)).all()
            and (rows[:,:,2]==COUNTS[:3]).all(),'wrong case, level or sample count')
    return rows[:,:,3:].transpose(1,0,2)


def load(dest,report,sky):
    require((dest/'field').read_text()==serialize(setup(sky)['field']),'altered incident field')
    items=patches(sky)
    chunks=[]
    lines=emit(items).splitlines(keepends=True)
    for j in range(len(items)):
        tag=f'patch-{j}'
        arc=dest/(tag+'.stdout')
        require((dest/tag).read_text()==''.join(lines[j*AREA:(j+1)*AREA])
                and sha256(arc)==report['processes'][tag]['stdout'],'altered incoming sample record')
        chunks.append(arc.read_text())
    return parse(''.join(chunks),len(lines))


def measured(run,sky):
    dest=location('M3',run)
    r=read_json((dest/'incident.json').read_text())
    verify(BGFX,dest/'sources.zip',r['archive'])
    require(r['result']=='pass' and r['task']=='M3-T09' and r['run']==run
            and r['request']['settings']==setup(sky),'wrong incident reference')
    return load(dest,r,sky),sha256(dest/'incident.json')


def measure(dest,report):
    req=report['request']
    sky=req['sky']
    field=dest/'field'
    field.write_text(serialize(req['settings']['field']))
    run_command(dest,report,'parser',[sys.executable,'-B',HERE/'test_incident_rows.py','-v'])
    program=build(dest,report,'sky_incident',[REF/'sky_incident.cpp'])
    run_command(dest,report,'controls',[sys.executable,'-B',HERE/'test_sky_incident.py',program,'-v'])
    items=patches(sky)
    lines=emit(items).splitlines(keepends=True)

    def one(j):
        tag=f'patch-{j}'
        f=dest/tag
        f.write_text(''.join(lines[j*AREA:(j+1)*AREA]))
        process={}
        run_command(dest,process,tag,[program,field,f])
        return process['processes']

    with ThreadPoolExecutor(max_workers=req['workers']) as pool:
        for step in pool.map(one,range(len(items))):
            report['processes'].update(step)
    samples=load(dest,report,sky)
    report.update(directions=samples.shape[1],refinements=2,partition='positive 8-node Gauss panels',
                  samples_per_hemisphere=COUNTS[:3],hemispheres=['normal','mirror direction'],
                  scope='Raw integration only. Require convergence and independent match before use.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    parser.add_argument('--sky',required=True,choices=limits)
    parser.add_argument('--workers',type=int,default=8,choices=range(1,33))
    req=vars(parser.parse_args())
    req.update(settings=setup(req['sky']))
    sys.exit(experiment(req['run'],'M3-T09','ENV-03','incident.json',SOURCES,req,measure))
