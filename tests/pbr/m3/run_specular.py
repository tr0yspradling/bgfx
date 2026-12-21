"""M3-T05. Compare the original GGX radiance filter with independent polar quadrature."""
import argparse
import csv
from pathlib import Path
import sys
import numpy as np

from bimg_host import FLAGS,libraries
from experiment import build,experiment,require,run_command,sha256
from images import metrics
from prefilter_oracle import gradient,sun
from prefilter_plot import curves
from run_cube import CUBE,TEST,TOOL
from run_skies import checked,SOURCES as SKY_SOURCES
from specular_cases import (EDGES,ENERGY,ENERGY_LIMIT,GRADIENT_LIMIT,KERNEL_LIMIT,ROUGH,
                            directions,quality,scaling,sun_probes,unpack)

SPECULAR=[TOOL/'convolution.h',TOOL/'specular.h',TOOL/'specular.cpp']
SOURCES=CUBE+SPECULAR+SKY_SOURCES+[TEST/n for n in (
    'run_cube.py','panorama_checks.py','cube_oracle.py','seams.py','bimg_host.py',
    'specular_check.cpp','specular_cases.py','test_specular.py','prefilter_oracle.py',
    'test_prefilter_oracle.py','prefilter_plot.py','test_prefilter_plot.py','run_specular.py')]
SCHEDULE=tuple(min(131072,1024<<(2*j)) for j in range(7))


def kernel_error(name,levels,skies):
    rows=[]
    for j,(level,n,r) in enumerate(zip(levels,EDGES,ROUGH)):
        d=directions(n)
        if name=='gradient':
            obs=level.reshape(-1,3)
            truth=lambda order: gradient(skies[name],d.reshape(-1,3),r,order)
        else:
            mask=sun_probes(n)
            obs=level[5,mask]
            truth=lambda order: sun(skies[name],-d[5,mask,2],r,order)
        ref=truth(64)
        change=float(np.max(np.abs(ref-truth(32))))
        require(change<1.e-8,'polar integral unresolved')
        record=dict(level=j,roughness=r,probes=len(ref),refinement=change)
        for mode,a in [('float',obs),('half',obs.astype(np.float16))]:
            record[mode]=metrics(a[None,:,:],ref[None,:,:])
            record[mode+'_nrms']=max(v['nrms'] for v in record[mode].values())
        rows.append(record)
    return rows


def assess(dest,report):
    ref,inputs=checked(report['request']['reference'])
    skies=inputs['request']['fields']
    report['reference_sha256']=sha256(ref.parent/'skies.json')
    for f in ['test_specular.py','test_prefilter_oracle.py','test_prefilter_plot.py']:
        run_command(dest,report,f,[sys.executable,'-B',TEST/f,'-v'])
    exe=build(dest,report,'filter',[*[p for p in CUBE+SPECULAR if p.suffix=='.cpp'],
              TEST/'specular_check.cpp'],flags=FLAGS,libs=libraries(report))
    report.update(files={},convergence={},checks={},numpy=np.__version__)

    def bake(name,tag,edge=1024,scale=1,count=1024,jobs=9,uniform=False):
        key=name+'-'+tag
        path=dest/(key+'.rgb32f')
        cmd=[exe,ref/(name+'.exr'),str(edge),str(count),str(jobs),str(scale),path]
        if uniform:
            cmd.append('uniform')
        result=run_command(dest,report,key,cmd)
        grid=[line.split() for line in result.splitlines()]
        schedule=[count]*7 if uniform else SCHEDULE
        require(len(grid)==7 and all(int(a)==e and abs(float(b)-r)<1e-12 and int(c)==s
            for (a,b,c),e,r,s in zip(grid,EDGES,ROUGH,schedule)),'wrong profile or sample count')
        report['files'][path.name]=sha256(path)
        return path,unpack(path)

    for tag,edge,count in [('source512',512,1024),('base',1024,1024),('uniform4096',1024,4096)]:
        _,levels=bake('sun',tag,edge,count=count,uniform=True)
        report['convergence'][tag]=kernel_error('sun',levels,skies)
    for name,edge in report['request']['cases']:
        path,levels=bake(name,'original',edge)
        row=report['checks'][name]={}
        if name=='color':
            require(all(np.array_equal(a,np.broadcast_to([.125,.5,2.],a.shape)) for a in levels),
                    'constant changed')
            row['constant_preserved']=True
        if name in ('sun','gradient'):
            error=kernel_error(name,levels,skies)
            row['kernel']=error
            threshold=KERNEL_LIMIT if name=='sun' else GRADIENT_LIMIT
            require(max(max(v['float_nrms'],v['half_nrms']) for v in error)<=threshold,
                    'stored directions miss radiance kernel')
        if name!='gradient':
            _,bright=bake(name,'doubled',edge,scale=2)
            row['scaling']=[scaling(a,b) for a,b in zip(levels,bright)]
            row['half_scaling']=[scaling(a.astype(np.float16).astype(float),b.astype(np.float16).astype(float))
                                 for a,b in zip(levels,bright)]
        if name in ('outdoor','studio','sun'):
            repeat,_=bake(name,'repeat',edge,jobs=5)
            require(sha256(repeat)==sha256(path),'worker count changed output')
            row['repeat_identical']=True
        if name=='sun':
            control=report['convergence']
            require(error[0]['float_nrms']<control['source512'][0]['float_nrms'],
                    'missing source resolution improvement')
            require(max(v['float_nrms'] for v in error[1:])<min(
                max(v['float_nrms'] for v in control[j][1:]) for j in ['base','uniform4096']),
                'missing broader-lobe refinement')
            svg=dest/'prefilter.svg'
            points=curves(path,EDGES,ROUGH,svg)
            table=dest/'prefilter.csv'
            with table.open('x',newline='') as stream:
                writer=csv.DictWriter(stream,fieldnames=points[0].keys())
                writer.writeheader()
                writer.writerows(points)
            row.update(curves_sha256=sha256(table),plot_sha256=sha256(svg),
                       max_energy_error=max(abs(v['energy']/ENERGY-1) for v in points),
                       widths=[points[0]['width_deg'],points[-1]['width_deg']])
            quality(points)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('run_id')
    ap.add_argument('--reference',required=True)
    args=ap.parse_args()
    request=dict(reference=args.reference,edges=EDGES,roughness=ROUGH,source='centered linear cube',
        samples=SCHEDULE,sequence='midpoint Hammersley seed 0, per-texel FP64 fixed order',
        workers=[9,5],comparisons='32 and 64 order polar reference with exact azimuth',
        energy='red above 0.025, integrated over bilinear faces with solid angle',
        energy_limit=ENERGY_LIMIT,gradient_limit=GRADIENT_LIMIT,sun_limit=KERNEL_LIMIT,
        cases=[('sun',1024),('gradient',512),('color',512),('studio',512),('outdoor',1024)])
    return experiment(args.run_id,'M3-T05','ENV-02','prefilter.json',SOURCES,request,assess)

if __name__=='__main__':
    sys.exit(main())
