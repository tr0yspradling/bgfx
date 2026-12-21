"""Locate rapid reflections in the roughness strip using the original emitter field and real turn pixels."""
import argparse
import csv
import sys
import numpy as np

from environment_probe import capture
from experiment import experiment, location, require, run_command, sha256
from grid_cases import display_bytes
from rotation_cases import turn
import run_strip_reference as reference
from run_turns import COUNT, HEIGHT, WIDTH, HERE, SOURCES, turn_receipt


def check_range(samples,reference):
    require(samples.shape==reference.shape and len(samples)>1,'incomplete strip interval')
    error=samples-reference
    rms=np.sqrt((error**2).sum(axis=0)/(reference**2).sum(axis=0))
    peak=np.max(abs(np.diff(error,axis=0)),axis=0)/np.max(reference,axis=0)
    require(np.all(rms<=.05) and np.all(peak<=.05),f'strip or step disagreement {rms}, {peak}')
    return dict(nrms=rms.tolist(),peak_step_residual=peak.tolist())


def check_bytes(samples,prediction):
    require(samples.shape==prediction.shape,'missing strip frame')
    peak=np.max(abs(samples.astype(float)-prediction))
    require(peak<=2,'unexpected displayed strip '+str(peak))
    return int(peak)


def measure(dest,report):
    req=report['request']
    run_command(dest,report,'controls',[sys.executable,'-B',HERE/'test_strip.py','-v'])
    root,turns=turn_receipt(req['turns'])
    study=location('M3',turns['request']['study'])
    from run_review import receipt
    _,source=receipt(turns['request']['study'])
    require(sha256(study/'review.json')==turns['study_sha256'] and
            req['bakes']==source['request']['bakes'] and req['package']==source['request']['package'],
            'turn inputs differ')
    estimates=reference.load_reference(req['reference'])
    cpu=np.array([estimates[yaw] for yaw in reference.YAWS])
    template=dict(sky='studio',view=[0,0,1],light=[-.47,.67,.575],lux=[2.15]*3,
                  compensated=True,scale=1.,intensity=1.)
    # The two rows in the 2x2 sample centered on output (563,734) lie
    # on or half a display pixel below the 63.75 px cylinder axis.
    # Both columns have r below the .06 floor and the same angular normal.
    t=-.5/63.75
    normals=[[0,0,1],[0,t,float(np.sqrt(1.-t*t))]]
    materials=[[reference.ROUGHNESS,1,*([reference.F0]*3)]]
    poses=[dict(template,rotation=turn('y',yaw)[1],mode=m)
           for yaw in reference.YAWS for m in (11,0)]
    data=capture(dest,report,req['bakes'],normals,materials,poses)
    require(turns['package']['build_id']==report['package']['build_id'] and
            source['programs_sha256']==turns['host']['programs_sha256'] and
            report['host']['registry']==turns['host']['registry'],'changed package or device')
    for stage in ('fragment','vertex'):
        name=f'environment.{stage}.bin'
        require(sha256(dest/'metal'/name)==sha256(study/'metal'/name),'different surface program')
    gpu=data[::2,0,0,:3].astype(float)
    predicted=display_bytes(data[1::2,0,:,:3].mean(axis=1))
    frames=np.memmap(root/'frames/studio.bgra',dtype=np.uint8,mode='r',shape=(COUNT,HEIGHT,WIDTH,4))
    selected=np.array(reference.YAWS)*COUNT/360
    require(np.array_equal(selected,np.rint(selected)),'yaw missing in clip')
    actual=frames[selected.astype(int),734,563,2::-1]
    with (dest/'strip.csv').open('x') as file:
        writer=csv.writer(file)
        writer.writerow(['yaw',*[f'{method}_{color}' for method in
                                 ('cpu','metal','predicted','observed') for color in 'rgb']])
        for yaw,ref,lit,expected,seen in zip(reference.YAWS,cpu,gpu,predicted,actual):
            writer.writerow([yaw,*ref,*lit,*expected,*seen])
    report.update(csv=sha256(dest/'strip.csv'),study=turns['request']['study'],
                  cpu=sha256(location('M3',req['reference'])/'strip.json'),
                  frames_sha256=turns['files']['studio.bgra'],checks={})
    for lo,hi in reference.RANGES:
        mask=(np.array(reference.YAWS)>=lo)&(np.array(reference.YAWS)<=hi)
        report['checks'][str(lo)]=dict(start=lo,end=hi,count=int(mask.sum()),
            display_codes=check_bytes(actual[mask],predicted[mask]),**check_range(gpu[mask],cpu[mask]))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run')
    p.add_argument('--turns',required=True)
    p.add_argument('--reference',required=True)
    p.add_argument('--bakes',required=True)
    p.add_argument('--package',required=True,choices=['Debug','Release'])
    p.add_argument('--device',default='Apple M3 Max')
    args=p.parse_args()
    src=[*SOURCES,*reference.SOURCES,HERE/'run_strip.py',HERE/'test_strip.py']
    req=dict(vars(args),geometry=True,yaw=reference.YAWS,pixel=[563,734])
    sys.exit(experiment(args.run,'M3-T10','ENV-04','strip.json',src,req,measure,level='E3'))
