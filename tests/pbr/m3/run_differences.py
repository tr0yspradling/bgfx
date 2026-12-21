"""Quantify factorization, texture interpolation, reflectance lookup and final scene-linear error."""
import argparse
import csv
import sys
import numpy as np

import run_incident
import run_integral
import run_samples
from run_packages import verified
from differences import certify,measure_region
from integral_cases import AREA,MODES,WIDTH,limits,patches,terms
from experiment import experiment,read_json,require,run_command,save,sha256
from images import write_exr,read_exr
from skies import fields

HERE=run_samples.HERE
SOURCES=run_samples.INPUTS+[HERE/'run_differences.py',HERE/'run_incident.py',
                            HERE/'difference_plot.py',HERE/'test_difference_plot.py']


def check_inputs(report):
    req=report['request']
    observed,gpu,digest=run_samples.measured(req['swatches'])
    base,bakes=verified(gpu['request']['bakes'],limits)
    for sky,row in zip(limits,gpu['captures']):
        source=read_json((base/sky/'bake-manifest.json').read_text())['inputs']['source']
        require(row['identities'][sky]['key']==bakes['packages'][sky]['key']
                and source['generator']==fields()[sky] and source['scale']==1
                and source['color_space']=='linear-srgb','different analytic inputs')
        host=row['host']
        require(host['actual']=='Metal' and host['device_healthy'] and not host['fallback']
                and len(host['before'])==11 and host['before']==host['after'],'unqualified native capture')
    report.update(swatches=digest,package=gpu['package'],device=gpu['host']['device'],
                  registry=gpu['host']['registry'],bake=gpu['request']['bakes'],
                  bake_digest=sha256(base/'bake-manifest.json'))
    return observed


def table(path,rows):
    with path.open('x') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def peak(rows):
    return max(rows,key=lambda q:q['nrms'])


def assess(dest,report):
    from difference_plot import write_report
    run_command(dest,report,'plot-tests',[sys.executable,'-B',HERE/'test_difference_plot.py','-v'])
    req=report['request']
    observed=check_inputs(report)
    folder=dest/'differences'
    folder.mkdir()
    report['skies']={}
    report['failures']=0
    for sky,limit in limits.items():
        d=folder/sky
        d.mkdir()
        raw,cpu=run_integral.measured(req[sky],sky)
        incoming,incident=run_incident.measured(req[sky+'_light'],sky)
        rec=report['skies'][sky]=dict(primary=cpu,incident=incident,limit=limit)
        panels,rows,controls=[],[],[]
        planes={}
        convergence={}
        for i,p in enumerate(patches(sky)):
            span=slice(i*AREA,(i+1)*AREA)
            basis,filtered,history=certify(p,raw[:,span],incoming[:,span],limit)
            convergence[p.name]=history
            data=observed[sky][p.name]
            truth=terms(basis,p.material)
            ideal=terms(basis,p.material,filtered,basis[:,6:9])
            packed=terms(basis,p.material,data['filter'],data['irradiance'])
            table_values=basis.copy()
            table_values[:,15:19]=data['basis']
            initial=terms(table_values,p.material,data['filter'],data['irradiance'])

            def score(stage,key,value,target):
                scores=measure_region(p,key,value,target,limit)
                rows.extend(dict(stage=stage,**r) for r in scores)
                return peak(scores)['nrms']

            for key in MODES:
                eps=score('runtime',key,data[key],truth[key])
                old=score('original-split',key,initial[key],truth[key])
                score('factorization',key,ideal[key],truth[key])
                score('texture',key,packed[key],ideal[key])
                score('lookup',key,initial[key],packed[key])
                if key=='sky':
                    panel=dict(patch=p.name,worst=eps,prior=old)
                    for label,source in [('reference',truth),('observed',data),('approximate',initial)]:
                        panel[label]=source[key].reshape(WIDTH,WIDTH,3)
                    panels.append(panel)
            score('texture','normalized-prefilter',data['filter'],filtered)

            for label,source in [('full',truth),('runtime',data),('continuous-split',ideal),
                                 ('original-split',initial),('absolute',None)]:
                tiles=[(source[key] if source else abs(data[key]-truth[key])).reshape(WIDTH,WIDTH,3)
                       for key in MODES]
                planes.setdefault(label,[]).append(np.hstack(tiles))
            # Check the sensitivity of every reflection patch without masking
            # a missing lobe or comparing measurements from different cameras.
            for label,bad in [('doubled',2*truth['sky']),('missing-single',truth['diffuse']+truth['multiple'])]:
                checks=measure_region(p,'sky',bad,truth['sky'],limit)
                controls.append(dict(patch=p.name,name=label,error=peak(checks)['nrms'],
                                     rejected=not peak(checks)['passed']))

        require(all(x['rejected'] for x in controls if x['name']=='doubled')
                and all(x['rejected'] for x in controls if x['name']=='missing-single'
                        and x['patch'].endswith(('-chrome','-polish','-rough'))),'insensitive reflection control')
        table(d/'negative.csv',controls)
        table(d/'errors.csv',rows)
        save(d/'convergence.json',convergence)
        write_report(d/'comparison.svg',sky,panels)
        for label,tiles in planes.items():
            path=d/(label+'.exr')
            image=np.vstack(tiles)
            write_exr(path,image)
            require(np.array_equal(read_exr(path),image.astype(np.float32)),'changed crop pixels')
        rec['order']={'columns':list(MODES),'rows':list(convergence),'tile':WIDTH}
        rec['changes']={k:np.max([t[k] for t in convergence.values()],axis=0).tolist() for k in history}
        rec['files']={p.name:sha256(p) for p in sorted(d.iterdir())}
        rec['stages']={}
        for stage in sorted({x['stage'] for x in rows}):
            measurements=[r for r in rows if r['stage']==stage]
            failed=[r for r in measurements if not r['passed']]
            rec['stages'][stage]=dict(count=len(measurements),exceedances=len(failed),worst=peak(measurements),
                by_term={k:peak([x for x in measurements if x['term']==k]) for k in MODES})
            if stage=='runtime':
                report['failures']+=len(failed)
        summary=rec['stages']['runtime']
        print(sky,summary['count'],summary['exceedances'],summary['worst'],flush=True)
    require(report['failures']==0,'full environment integral outside regional budget')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    for arg in ('swatches','studio','outdoor','studio-light','outdoor-light'):
        parser.add_argument('--'+arg,required=True)
    req=vars(parser.parse_args())
    req.update(limits=limits,uncertainty='each refinement and replicate < 0.25 of allowance')
    sys.exit(experiment(req['run'],'M3-T09','ENV-03','comparison.json',SOURCES,req,assess,level='E3'))
