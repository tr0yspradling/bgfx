"""M3-T05. Recover the filtered profile of a declared compact light between coarse mip levels."""
import argparse
import csv
import sys
import numpy as np

from bimg_host import FLAGS,libraries
from experiment import BGFX,build,experiment,location,read_json,require,run_command,sha256,verify
from images import metrics
from compact_cases import (SIZE,PEAK_LIMIT,REGION_LIMIT,ENERGY_LIMIT,PROBES,ROUGHNESSES,
                           comparisons,check_energy,require_curve)
from compact_curves import curves
from prefilter_oracle import sun
from run_skies import checked
from run_specular import CUBE,SPECULAR,TEST,TOOL,SOURCES as BASE
from specular_cases import scaling,quality,unpack

COMPACT=[TOOL/n for n in ('compact.h','compact.cpp','separate.h','separate.cpp')]
SOURCES=BASE+COMPACT+[TEST/n for n in ('compact_cases.py','compact_check.cpp','compact_curves.py',
    'test_compact.py','test_compact_curves.py','separate_test.cpp','run_compact.py')]


def baseline(dest,report,spec):
    folder=location('M3',report['request']['prefilter'])
    rec=read_json((folder/'prefilter.json').read_text())
    verify(BGFX,folder/'sources.zip',rec['archive'])
    csvfile=folder/'prefilter.csv'
    require(rec['result']=='pass' and rec['task']=='M3-T05' and rec['test']=='ENV-02'
            and rec['reference_sha256']==report['reference_sha256']
            and sha256(csvfile)==rec['checks']['sun']['curves_sha256'],'invalid baseline')
    old=[]
    with csvfile.open() as f:
        for row in csv.DictReader(f):
            r,v=float(row['roughness']),float(row['peak'])
            ref=sun(spec,[1.],r,64)[0,0]-spec['base'][0]
            try:
                require_curve(v,ref)
                reject=False
            except ValueError:
                reject=True
            old.append(dict(roughness=r,level=float(row['level']),peak=v,ideal=float(ref),
                            fraction=float(v/ref-1),rejected=reject))
    require(len(old)==49 and old[0]['rejected'] and old[6]['fraction']>4,'old peak undetected')
    report.update(baseline=old,baseline_sha256=sha256(folder/'prefilter.json'))
    write_csv(dest/'peak-bias.csv',old)


def write_csv(path,rows):
    with path.open('x',newline='') as file:
        writer=csv.DictWriter(file,fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def verify_profile(dest,k,peak,table):
    rows=curves(table,peak,dest/f'{k}.svg')
    if k==24000:
        quality(rows)
    write_csv(dest/f'{k}.csv',rows)
    row=dict(energy=max(abs(check_energy(v,k,peak[0])) for v in rows),
             width=[rows[0]['width_deg'],rows[-1]['width_deg']],refinement=0,
             center=0,regions={},curves_sha256=sha256(dest/f'{k}.csv'),plot_sha256=sha256(dest/f'{k}.svg'))
    regions=[('peak',PROBES<=.05),('tail',(.05<PROBES)&(PROBES<1.43)),('horizon',PROBES>=1.43)]
    lines=[]
    for r,change,err,a,b in comparisons(k,peak,table):
        row['refinement']=max(row['refinement'],change)
        row['center']=max(row['center'],abs(err))
        for name,mask in regions:
            channels=metrics(a[None,mask,:],b[None,mask,:])
            for c,record in channels.items():
                require(record['nrms']<=REGION_LIMIT,'reconstruction misses '+name)
                row['regions'][name]=max(row['regions'].get(name,0),record['nrms'])
                index=record.pop('xy')[0]
                lines.append(dict(roughness=r,region=name,channel=c,center_fraction=err,
                                  worst_angle=PROBES[mask][index],**record))
    write_csv(dest/f'{k}-error.csv',lines)
    row['error_sha256']=sha256(dest/f'{k}-error.csv')
    return row


def assess(dest,report):
    ref,inputs=checked(report['request']['reference'])
    skies=inputs['request']['fields']
    report.update(reference_sha256=sha256(ref.parent/'skies.json'),files={},profiles={},numpy=np.__version__)
    baseline(dest,report,skies['sun'])
    for f in ['test_compact.py','test_compact_curves.py']:
        run_command(dest,report,f,[sys.executable,'-B',TEST/f,'-v'])
    for mode in ['debug','release','sanitize']:
        test=build(dest,report,'separate-'+mode,[TEST/'separate_test.cpp',TOOL/'separate.cpp'],
                   mode=mode,flags=['-Itools/pbr-bake'])
        require('24 rejections passed' in run_command(dest,report,'separate-'+mode,[test]),
                'invalid negative controls')
    exe=build(dest,report,'response',[*[f for f in CUBE+SPECULAR+COMPACT if f.suffix=='.cpp'],
              TEST/'compact_check.cpp'],flags=FLAGS,libs=libraries(report))

    for k,name in [(4096,None),(65536,None),(24000,'sun'),(11200,'outdoor')]:
        light=skies[name]['lobes'][-1] if name else dict(sharpness=k,rgb=[614,491,294])
        require(k==light['sharpness'],'unexpected light')
        table,levels=None,None
        for tag,jobs,scale in [('base',9,1),('repeat',5,1),('doubled',9,2)]:
            if not name and tag!='base':
                continue
            label=f'{k}-{tag}'
            p,c=dest/(label+'.r32f'),dest/(label+'.rgb32f')
            args=[exe,str(k),p]
            if name:
                args+=[ref/(name+'.exr'),*map(str,[scale,*light['axis'],*light['rgb'],jobs]),c]
            emitted=run_command(dest,report,label,args)
            if name:
                peak=np.array([float(v) for v in emitted.split()])
                require(np.array_equal(peak,np.array(light['rgb'])*scale),'wrong linear light peak')
            report['files'][p.name]=sha256(p)
            if name:
                report['files'][c.name]=sha256(c)
            if tag=='base':
                table=np.fromfile(p,'<f4').reshape(SIZE)
                row=report['profiles'][str(k)]=verify_profile(dest,k,light['rgb'],table)
                row['light']=light
                if name:
                    row['baked_peak']=peak.tolist()
                if name:
                    levels=unpack(c)
                    if name=='sun':
                        row['residual_error']=max(float(np.max(abs(level-skies[name]['base']))) for level in levels)
                        require(row['residual_error']<1.e-5,'residual should be constant')
            elif tag=='repeat':
                require(sha256(c)==report['files'][f'{k}-base.rgb32f'] and
                        sha256(p)==report['files'][f'{k}-base.r32f'],'nondeterministic output')
                row['repeat_identical']=True
            else:
                require(sha256(p)==report['files'][f'{k}-base.r32f'],'scale changed unit table')
                row['peak_scaling']=scaling(np.array(row['baked_peak'])*table[...,None],
                                             peak*np.fromfile(p,'<f4').reshape(*SIZE,1))
                doubled=unpack(c)
                row['scaling']=[scaling(a,b) for a,b in zip(levels,doubled)]
                row['half_scaling']=[scaling(a.astype(np.float16).astype(float),
                                             b.astype(np.float16).astype(float)) for a,b in zip(levels,doubled)]


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('run_id')
    ap.add_argument('--reference',required=True)
    ap.add_argument('--prefilter',required=True)
    args=ap.parse_args()
    request=dict(reference=args.reference,prefilter=args.prefilter,peak_limit=PEAK_LIMIT,
                 region_limit=REGION_LIMIT,energy_limit=ENERGY_LIMIT,dimensions=SIZE,
                 beta=PROBES.tolist(),roughness=ROUGHNESSES.tolist(),
                 strategy='subtract one authored spherical exponential from specular only',
                 residual=dict(edge=512,workers=[9,5],samples=1024,schedule='equal-work'),
                 precision='float64 integration, float32 scalar table and float16 residual')
    return experiment(args.run_id,'M3-T05','ENV-02','compact.json',SOURCES,request,assess)


if __name__=='__main__':
    sys.exit(main())
