"""Build, capture and launch the two-environment extension to example 58 on Apple Silicon."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import numpy as np

from environment_probe import (BGFX, ENV, HERE, SHADERS, SOURCES, build_sample, compile_programs,
                               hardware, read_json, require, run_command, sha256, stage_programs,
                               stage_sky, validate_host, verified, verify_programs)
from experiment import build, experiment, location, verify
from grid_cases import WIDTH, HEIGHT, read
from images import write_exr, write_png
from review_cases import OBJECTS, SKIES, check_horizon, check_plan, check_repeat, inspect_panorama, poses

EXAMPLE=Path('examples/58-pbr-materials')
INPUTS=[*SOURCES,EXAMPLE,'tests/pbr/m2/images.py','tests/pbr/m2/grid_cases.py',
        *[HERE/name for name in ('run_review.py','review_cases.py','test_review.py','study.cpp',
                                 'block.cpp','knot.cpp','porcelain.cpp')]]


def stage(dest,cwd,report,flag):
    base,prior=verified(report['request']['bakes'],SKIES)
    require(report['bake_manifest']==sha256(base/'bake-manifest.json'),'different bake')
    env={**ENV,**stage_programs(dest,cwd,report)}
    shutil.copy2(dest/'probe',cwd/'probe')
    require(sha256(cwd/'probe')==report['probe_sha256'],'different executable')
    argv=['./probe',flag]
    for name in SKIES:
        entry=prior['packages'][name]
        stage_sky(base/name,cwd/name,entry)
        argv.extend([entry['key'],entry['index_sha256']])
    return argv,env


def check_device(doc,report):
    validate_host(doc,report)
    verify_programs(doc,report)
    require(doc['caps']['rgba32f'] & 0x1001 == 0x1001 and len(doc['before'])==11
            and doc['before']==doc['after'],'missing float targets or unbalanced resources')


def preserve(dest,cwd,report):
    folder=dest/'material-review'
    folder.mkdir()
    host=report['host']
    preview=report['request']['preview']
    check_plan(host['shots'],preview)
    files=report['files']={}
    for shot in host['shots']:
        name=shot['name']
        retain=name=='studio-normals'
        require(shot['width']==WIDTH and shot['height']==HEIGHT and shot['ss']==2 and
                shot['ready']==shot['taken']==shot['submission']+2 and shot['taken'] in host['frame_ids']
                and shot['profile']==[[1,2,6],[2,2,1],[3,0,2 if retain else 1],[4,2,1]],
                f'unexpected Metal submission {name}')
        color=cwd/(name+'.bgra')
        pixels=cwd/(name+'.rgba32f')
        info=files[name]=dict(hdr=sha256(pixels),display=sha256(color))
        if '-repeat-' in name:
            continue
        png=folder/(name+'.png')
        exr=folder/(name+'.exr')
        hdr=read(pixels)
        rgb=read(color,True)
        write_png(png,rgb)
        write_exr(exr,hdr)
        info.update(png=sha256(png),exr=sha256(exr),peak=float(hdr[:,:,:3].max()))
        if name in SKIES:
            info['panorama_std']=inspect_panorama(rgb)
            require(info['peak']>1 and np.count_nonzero(hdr[:,:,3])>400000,'missing HDR objects')
        if retain:
            path=folder/'subsamples.rgba32f'
            shutil.copyfile(cwd/path.name,path)
            read(path,ss=2)
            info['subsamples']=sha256(path)
    if not preview:
        normals=read(folder/'subsamples.rgba32f',ss=2)
        report['fallback_samples']=check_horizon(read(cwd/'studio-horizon.rgba32f'),normals)
        for key in ('horizon','normals','inputs','base','direct','zero'):
            require(files['studio-'+key]['hdr']==files['outdoor-'+key]['hdr'],'sky altered '+key)
        for sky in SKIES:
            check_repeat([files[sky]]+[files[f'{sky}-repeat-{i}'] for i in range(1,10)])
            for key in ('display','hdr'):
                require(files[sky][key]==files[sky+'-360'][key],'different after one turn')
            require(files[sky]['hdr']==files[sky+'-plain']['hdr'],'labels altered scene')


def measure(dest,report):
    req=report['request']
    base,_=verified(req['bakes'],SKIES)
    report.update(numpy=np.__version__,hardware=hardware(req['device']),
                  bake_manifest=sha256(base/'bake-manifest.json'))
    for model in ('study','block','knot','porcelain'):
        path=build(dest,report,model,[HERE/(model+'.cpp')],flags=['-Iinclude'])
        run_command(dest,report,model,[path])
    build_sample(dest,BGFX/'.build/pbr'/req['package'],EXAMPLE/'environments_macos.mm',report)
    programs={'environment':(SHADERS/'vs_surface.sc',SHADERS/'fs_surface.sc',
                             SHADERS/'varying.def.sc',['PBR_ENVIRONMENT=2','PBR_GEOMETRY=1'])}
    for name in ('resolve','display'):
        programs[name]=(EXAMPLE/'vs_screen.sc',EXAMPLE/f'fs_{name}.sc',EXAMPLE/'screen.def.sc',
                        ['SAMPLE_ENVIRONMENT=1'] if name=='display' else [])
    compile_programs(dest,report['package']['build_id'],programs,report)
    with TemporaryDirectory(prefix='pbr-review-') as tmp:
        cwd=Path(tmp).resolve()
        argv,env=stage(dest,cwd,report,'--preview' if req['preview'] else '--capture')
        report['host']=read_json(run_command(dest,report,'metal',argv,cwd=cwd,env=env,timeout=5400))
        check_device(report['host'],report)
        preserve(dest,cwd,report)


def receipt(run,*,preview=False):
    dest=location('M3',run)
    record=read_json((dest/'review.json').read_bytes())
    require(record['result']=='pass' and record['task']=='M3-T10' and record['run']==run and
            (preview or not record['request']['preview']),'select a verified material study')
    verify(BGFX,dest/'sources.zip',record['archive'])
    check_device(record['host'],record)
    check_plan(record['host']['shots'],record['request']['preview'])
    return dest,record


def demo(run,outdoor):
    dest,record=receipt(run,preview=True)
    with TemporaryDirectory(prefix='pbr-study-') as tmp:
        cwd=Path(tmp).resolve()
        argv,env=stage(dest,cwd,record,'--outdoor' if outdoor else '--demo')
        return subprocess.call(argv,cwd=cwd,env=env)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run')
    p.add_argument('--bakes')
    p.add_argument('--package',choices=['Release','Debug'])
    p.add_argument('--device',default='Apple M3 Max')
    p.add_argument('--demo',action='store_true')
    p.add_argument('--outdoor',action='store_true')
    p.add_argument('--preview',action='store_true')
    args=p.parse_args()
    if args.demo:
        sys.exit(demo(args.run,args.outdoor))
    if args.outdoor or not args.bakes or not args.package:
        p.error('use --package and --bakes to capture, or --demo [--outdoor] to play')
    request=dict(vars(args),poses=poses(args.preview),objects=OBJECTS,size=[WIDTH,HEIGHT],
                 exposure=1,jitter=False,seed=None,camera='orthographic -Z, 1000 px/m',
                 clips=[.05,10],samples='2x2 regular',transfer='sRGB',rotation='world +Y, degrees',
                 tone='Y/(1+Y), gray-axis gamut compression',scattering='compensated',
                 human_review='pending',background='transparent in HDR')
    sys.exit(experiment(args.run,'M3-T10','ENV-04','review.json',INPUTS,request,measure,level='E3'))
