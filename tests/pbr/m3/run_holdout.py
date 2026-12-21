"""Supplement the main two-method ENV-03 comparison with fixed, unseen angular sweeps."""
import argparse
import sys

from run_integral import HERE, SOURCES, BGFX, REF
from experiment import build, experiment, location, read_json, require, run_command, save, sha256, verify
from holdout_cases import cases, convergence
from integral_cases import AREA, COUNTS, MATERIALS, SEEDS, emit, limits, read_samples, terms
from reference_sky import serialize
from skies import fields
from differences import extract, measure_region, slabs

INPUTS=SOURCES+[HERE/name for name in ('holdout_cases.py','test_holdout.py','run_holdout.py',
                                       'differences.py')]+['tests/pbr/m2/images.py']


def setup():
    return dict(materials=MATERIALS,seeds=SEEDS,samples=COUNTS,limits=limits,
                patches={sky:[[p.name,list(p.rotation)] for p in cases(sky)] for sky in limits})


def validate(raw,sky):
    items=cases(sky)
    data=read_samples(raw,AREA*len(items))
    history={}
    values={}
    for i,p in enumerate(items):
        chunk=data[:,i*AREA:(i+1)*AREA]
        history[p.name]=convergence(p,chunk,limits[sky])
        values[p.name]=terms(chunk[2:].mean(axis=0),p.material)
    return history,values


def reference(dest,report):
    run_command(dest,report,'controls',[sys.executable,'-B',HERE/'test_holdout.py','-v'])
    program=build(dest,report,'sky_integral',[REF/'sky_integral.cpp'])
    report['convergence']={}
    for sky in limits:
        field=dest/(sky+'.field')
        directions=dest/(sky+'.directions')
        field.write_text(serialize(fields()[sky]))
        directions.write_text(emit(cases(sky)))
        run_command(dest,report,sky,[program,field,directions,'10'],timeout=3600)
    for sky in limits:
        history,_=validate((dest/(sky+'.stdout')).read_text(),sky)
        report['convergence'][sky]=history


def load(run):
    base=location('M3',run)
    path=base/'holdout.json'
    record=read_json(path.read_text())
    require(record['result']=='pass' and record['task']=='M3-T09' and record['run']==run
            and record['request']['reference_only'] and record['request']['setup']==setup(),
            'invalid reference')
    verify(BGFX,base/'sources.zip',record['archive'])
    data={}
    for sky in limits:
        output=base/(sky+'.stdout')
        require((base/(sky+'.field')).read_text()==serialize(fields()[sky])
                and (base/(sky+'.directions')).read_text()==emit(cases(sky))
                and sha256(output)==record['processes'][sky]['stdout'],'changed holdout data')
        history,data[sky]=validate(output.read_text(),sky)
        require(history==record['convergence'][sky],'changed convergence')
    return data,sha256(path)


def compare(dest,report):
    from environment_probe import capture, verified
    req=report['request']
    cpu,report['reference_digest']=load(req['reference'])
    base,_=verified(req['bakes'],limits)
    report.update(failures=0,regions={})
    for sky,limit in limits.items():
        source=read_json((base/sky/'bake-manifest.json').read_text())['inputs']['source']
        require(source['generator']==fields()[sky] and source['scale']==1
                and source['color_space']=='linear-srgb','wrong sky')
        items=cases(sky)
        normals,frames,mapping=slabs(sky,items)
        colors=capture(dest,report,req['bakes'],normals,list(MATERIALS.values()),frames)
        host=report['captures'][-1]['host']
        require(host['actual']=='Metal' and not host['fallback'] and host['device_healthy'],
                'invalid native capture')
        rows=[]
        for p in items:
            measured=extract(colors,mapping,p)
            for term,expected in cpu[sky][p.name].items():
                rows.extend(measure_region(p,term,measured[term],expected,limit))
        path=dest/(sky+'.json')
        save(path,rows)
        failed=sum(not r['passed'] for r in rows)
        report['failures']+=failed
        report['regions'][sky]=dict(count=len(rows),failures=failed,sha256=sha256(path),
                                    worst=max(rows,key=lambda r:r['nrms']))
        print(sky,report['regions'][sky])
    require(not report['failures'],'holdout exceeds regional budget')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--reference-only',action='store_true')
    mode.add_argument('--reference')
    parser.add_argument('--package',choices=('Debug','Release'))
    parser.add_argument('--bakes')
    parser.add_argument('--device',default='Apple M3 Max')
    req=vars(parser.parse_args())
    req.update(setup=setup())
    if req['reference_only']:
        action,level=reference,'E2'
    else:
        if not req['package'] or not req['bakes']:
            parser.error('native replay requires --package and --bakes')
        import environment_probe
        INPUTS.extend(environment_probe.SOURCES)
        action,level=compare,'E3'
    sys.exit(experiment(req['run'],'M3-T09','ENV-03','holdout.json',INPUTS,req,action,level=level))
