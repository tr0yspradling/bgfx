"""ENV-04. Prove world-space direction, continuity, selected tables, intensity and isolated lighting."""
import argparse
import csv
from pathlib import Path
import sys
import numpy as np
from environment_probe import HERE,SOURCES,capture
from experiment import BGFX,CXX,MODES as COMPILER,experiment,location,require,run_command,sha256
from rotation_cases import (AXIS,MATERIALS,TURNS,SKIES,MODES,VIEW,turn,probes,sequence,
                            check_additive,check_markers,check_linear,check_seams,frame)
from run_packages import verified
from skies import fields,radiance
from tempfile import TemporaryDirectory


def controls(dest,report):
    run_command(dest,report,'offline',[sys.executable,'-B',HERE/'test_rotation.py','-v'])
    run_command(dest,report,'probe-controls',[sys.executable,'-B',HERE/'test_environment_probe.py','-v'])
    root,bakes=verified(report['request']['bakes'],['studio','outdoor'])
    cli=[]
    for name in ('studio','outdoor'):
        entry=bakes['packages'][name]
        cli.extend((root/name,entry['key'],entry['index_sha256']))
    with TemporaryDirectory() as td:
        for mode in COMPILER:
            target=Path(td)/'lighting'
            run_command(dest,report,'compile-'+mode,[*CXX,*COMPILER[mode],'-Iinclude','-DBGFX_CONFIG_PBR=1',
                '-DBGFX_PBR_MOCK_DEVICE=1','-x','objective-c++',HERE/'environment_lighting.cpp',
                'src/pbr.cpp','-o',target])
            require('snapshots=3 invalid=21 stale=ok incompatible=ok live=0' in
                run_command(dest,report,'lighting-'+mode,[target,*cli]),'incomplete lighting controls')


def measure(dest,report):
    req=report['request']
    normals,groups,sun=probes()
    directions=fields()
    controls(dest,report)
    frames=req['frames']
    # A constant +Z normal on the first swatch. The second swatch
    # interpolates two legal, opposing vertex normals to exactly zero.
    degenerate=capture(dest,report,req['bakes'],[[0,0,1]]*2,MATERIALS[:1],
        [frame('white',m) for m in (8,16,17,18,0)],cancellation=True)[:,0,:,:3]
    report['degenerate']=degenerate.tolist()
    require(list(degenerate[0,1])==[1,1,0] and not degenerate[0,0].any(),'wrong normal diagnostic')
    require((degenerate[1:,0]>.99).all() and not degenerate[1:,1].any(),'undefined sky direction')
    result=capture(dest,report,req['bakes'],normals,MATERIALS,frames)
    require(np.all(result[...,3]==1) and result[...,:3].min()>=0,'invalid output colors')
    values={tag:rgb[...,:3].astype(float) for tag,rgb in zip(req['labels'],result)}
    require(len(values)==len(frames),'non-unique measurement labels')
    report['rows']=[]
    report['controls']={}
    def expect_rejection(key,fn,*args):
        try:
            fn(*args)
        except ValueError as e:
            report['controls'][key]=str(e)
        else:
            raise ValueError('insensitive control '+key)
    def sample(sky,turn_index,mode):
        return values[(sky,turn_index,mode,1.,1.)]
    direct=sample('white',0,1)
    require(direct.max()>.1,'missing direct radiance')
    visible=normals@VIEW>1.e-4
    for sky in SKIES:
        sky_values={m:sample(sky,0,m) for m in MODES}
        additive=check_additive(sky_values)
        require(not sky_values[12][[0,1,4,6]].any(),'metal diffuse leak')
        require(not sky_values[11][:,-1,:].any(),'sky behind surface')
        if sky in ('white','color'):
            reference=np.array(directions[sky]['base'])
            check_linear(sky_values[11][[0,4,5]][:,visible],reference,.02)
            require(np.all(sky_values[11][1,-2]<reference*.99),'no colored absorption')
        for j,(axis,degrees) in enumerate(TURNS):
            row=dict(sky=sky,axis=axis,degrees=degrees,additive=additive)
            local=turn(axis,degrees)[0]
            source=sample(sky,j,16)[0]
            irradiance=sample(sky,j,17)[0]
            filtered=sample(sky,j,18)[0]
            reflected=sample(sky,j,11)[0]
            row['direct']=check_linear(sample(sky,j,1),direct,1.e-6)
            if j in (4,5):
                row['closure']=max(check_linear(sample(sky,j,m),sample(sky,0 if j==4 else 3,m),.0005)
                                   for m in (11,16,17,18))
            if sky=='gradient':
                d=normals@local
                row['source_gradient']=check_linear(source,.5+.45*d,.01)
                row['diffuse_gradient']=check_linear(irradiance,.5+.3*d,.01)
                row['source_edges']=check_seams(source,groups)
                row['diffuse_edges']=check_seams(irradiance,groups)
                if not j:
                    for label,group in groups.items():
                        damaged=source.copy()
                        damaged[group[0]]=1-damaged[group[0]]
                        expect_rejection(label,check_seams,damaged,groups)
                if j==1:
                    expect_rejection('unrotated diffuse',check_linear,irradiance,.5+.3*normals,.01)
            if sky=='axes' and axis!='xyz':
                row['source_axes']=check_markers(source[:6],AXIS@local)
                row['specular_axes']=check_markers(filtered[6:12],AXIS@local)
                row['chrome_axes']=check_markers(reflected[6:12],AXIS@local)
                if j==1:
                    expect_rejection('reversed chrome',check_markers,reflected[6:12],AXIS@local.T)
                    expect_rejection('fixed sky',check_markers,source[:6],AXIS)
            if sky in sun:
                index=sun[sky][j]
                expected=radiance(directions[sky],normals[index]@local)
                row['peak']=check_linear(source[index],expected,.01)
            row['max_response']=float(np.max(reflected))
            report['rows'].append(row)
        for factor,scale in [(0.,1.),(.5,1.),(2.,1.),(1.,.25)]:
            row=dict(sky=sky,axis='y',degrees=90,intensity=factor,scale=scale)
            for mode in (0,1,11,12,13,14,16,17,18):
                obs=values[sky,1,mode,factor,scale]
                target=direct if mode==1 else sample(sky,1,mode)*factor
                if mode==0:
                    target=direct+sample(sky,1,11)*factor
                row['mode_'+str(mode)]=check_linear(obs,scale*target,1.e-5)
            report['rows'].append(row)
        expect_rejection('double intensity '+sky,check_linear,values[sky,1,11,2.,1.],4*sample(sky,1,11),.01)
    rows=report['rows']
    with (dest/'rotation.csv').open('x') as stream:
        out=csv.DictWriter(stream,fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        out.writeheader()
        out.writerows(rows)
    report['csv']=sha256(dest/'rotation.csv')
    report['peaks']={name:max(row.get(name,0) for row in rows)
        for name in ('direct','closure','peak','source_gradient','diffuse_gradient','source_edges','diffuse_edges',
                     'additive',*[f'mode_{i}' for i in (0,1,11,12,13,14,16,17,18)])}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    parser.add_argument('--bakes',required=True)
    parser.add_argument('--package',choices=('Debug','Release'),required=True)
    parser.add_argument('--device',default='Apple M3 Max')
    args=vars(parser.parse_args())
    labels,frames=zip(*sequence())
    args.update(labels=labels,frames=frames,materials=MATERIALS,normals=probes()[0].tolist(),
                turns=TURNS,limit=.01)
    sources=SOURCES+['tests/pbr/m1/mock_device.h',*[HERE/name for name in ('run_rotation.py',
        'rotation_cases.py','test_rotation.py','environment_lighting.cpp','skies.py','sky_cases.py')]]
    sys.exit(experiment(args['run'],'M3-T08','ENV-04','rotation.json',sources,args,measure,level='E3'))
