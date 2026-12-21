"""Capture 2880 actual Metal frames and two closure poses with a verified material study."""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from run_review import INPUTS, HERE, SKIES, check_device, receipt, stage
from experiment import BGFX, experiment, location, read_json, require, run_command, sha256, verify

SOURCES=[*INPUTS,HERE/'run_turns.py',HERE/'test_turns.py']
WIDTH,HEIGHT,FPS,COUNT=1440,960,60,1440


def check_angles(values):
    require(values==([i*360/COUNT for i in range(COUNT)]+[0])*2,'wrong angle order or incomplete loop')


def check_movie(info,size):
    require((info['width'],info['height'],info['frames'],info['fps'],info['duration_seconds'])==
            (WIDTH,HEIGHT,COUNT,FPS,COUNT/FPS) and info['bytes']==size>0,'wrong movie dimensions')
    require(0<=info['mean_abs_error']<=info['worst_frame_mae']<=6 and
            info['mean_abs_error']<=info['rmse']<=12 and info['rmse']<=info['max_abs_error']<=255,
            'encoding error')


def measure(dest,report):
    root,study=receipt(report['request']['study'])
    report.update(study_sha256=sha256(root/'review.json'),package=study['package'],
                  probe=study['probe_sha256'],hardware=study['hardware'])
    run_command(dest,report,'controls',[sys.executable,'-B',HERE/'test_turns.py','-v'])
    raw=dest/'frames'
    raw.mkdir()
    with TemporaryDirectory(prefix='pbr-turn-',dir=dest) as tmp:
        cwd=Path(tmp).resolve()
        argv,env=stage(root,cwd,study,'--turn')
        try:
            report['host']=read_json(run_command(dest,report,'turn',argv,cwd=cwd,env=env,timeout=5400))
        finally:
            for sky in SKIES:
                for ext in ('bgra','wrap'):
                    path=cwd/f'{sky}.{ext}'
                    if path.exists():
                        path.rename(raw/path.name)
    host=report['host']
    check_device(host,study)
    require(host['registry']==study['host']['registry'],'device changed')
    check_angles(host['turns'])
    files=report['files']={}
    for sky in SKIES:
        for ext,n in [('bgra',COUNT),('wrap',1)]:
            path=raw/f'{sky}.{ext}'
            require(path.stat().st_size==WIDTH*HEIGHT*4*n,'wrong packed byte count')
            files[path.name]=sha256(path)
        with (raw/f'{sky}.bgra').open('rb') as f:
            require(f.read(WIDTH*HEIGHT*4)==(raw/f'{sky}.wrap').read_bytes(),'missed closure')


def turn_receipt(run):
    root=location('M3',run)
    doc=read_json((root/'turns.json').read_bytes())
    require(doc['task']=='M3-T10' and doc['result']=='pass' and doc['run']==run,'unverified turns')
    verify(BGFX,root/'sources.zip',doc['archive'])
    check_angles(doc['host']['turns'])
    for sky in SKIES:
        for ext in ('bgra','wrap'):
            path=root/'frames'/f'{sky}.{ext}'
            require(sha256(path)==doc['files'][path.name],'changed frame data')
    return root,doc


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run')
    p.add_argument('--study',required=True)
    args=p.parse_args()
    req=dict(vars(args),size=[WIDTH,HEIGHT],fps=FPS,count=COUNT,step_degrees=360/COUNT,
             rotation='world +Y',exposure=1,jitter=False,review='pending')
    sys.exit(experiment(args.run,'M3-T10','ENV-04','turns.json',SOURCES,req,measure,level='E3'))
