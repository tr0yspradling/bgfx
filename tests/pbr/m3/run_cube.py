"""M3-T03. Verify conversion, every stored level and three-way cube junctions."""
import argparse
import csv
from pathlib import Path
import sys

import numpy as np

from bimg_host import FLAGS,libraries
from cube_oracle import check_chain
from experiment import build,experiment,require,run_command,sha256
from images import read_exr
from panorama_checks import checks
from run_skies import checked,SOURCES as SKY_SOURCES
from seams import compare,query,HEADER,LIMIT,EPSILON

TEST=Path('tests/pbr/m3')
TOOL=Path('tools/pbr-bake')
CUBE=[TOOL/n for n in ('cube.h','cube.cpp','panorama.h','panorama.cpp')]
SOURCES=SKY_SOURCES+CUBE+[TEST/n for n in ('run_cube.py','bimg_host.py','seams.py','test_seams.py',
    'cube_math.cpp','cube_probe.cpp','panorama_checks.cpp','panorama_checks.py',
    'cube_oracle.py','test_cube_oracle.py')]


def exercise(dest,report):
    reference,_=checked(report['request']['reference'])
    report['reference_sha256']=sha256(reference.parent/'skies.json')
    libs=libraries(report)
    for f in ['test_cube_oracle.py','test_seams.py']:
        run_command(dest,report,f,[sys.executable,'-B',TEST/f,'-v'])
    for mode in ['debug','release','sanitize']:
        name='math-'+mode
        binary=build(dest,report,name,[TEST/'cube_math.cpp',TOOL/'cube.cpp'],mode=mode)
        require('passed 81 checks' in run_command(dest,report,name,[binary]),'math case count')
    checks(dest,report,libs,reference)
    binary=build(dest,report,'convert',[TEST/'cube_probe.cpp',TOOL/'cube.cpp',TOOL/'panorama.cpp'],
                 flags=FLAGS,libs=libs)
    measurements=report['cubes']={}
    rows=[]
    for name,edge in report['request']['cases']:
        stem=f'{name}-{edge}'
        n=edge.bit_length()
        queries=dest/(stem+'.txt')
        raw=dest/(stem+'.rgb32f')
        np.savetxt(queries,query(n),fmt='%.17g')
        source=reference/(name+'.exr')
        run_command(dest,report,stem,[binary,source,str(edge),raw],stdin=queries)
        data=np.loadtxt(dest/(stem+'.stdout'))
        checksums=measurements[stem]=dict(source=sha256(source),cube=sha256(raw),
              levels=check_chain(raw,read_exr(source),edge))
        seams=compare(name,data,n)
        checksums['worst_seam']=max(r[6] for r in seams)
        checksums['max_relative']=max(r['max_relative'] for r in checksums['levels'])
        checksums['max_flux_drift']=max(r['max_relative_drift'] for r in checksums['levels'])
        require(checksums['max_flux_drift']<1e-6,'energy drift')
        rows.extend(seams)
        if name=='sun':
            checksums['seam_center']=data[5].tolist()
        if name=='gradient':
            # Flip one face of the actual projection and preserve the rejection.
            mirrored=dest/'flipped.rgb32f'
            flipped=np.fromfile(raw,dtype='<f4')
            pixel=flipped[:edge*edge*3].reshape(edge,edge,3)
            pixel[:]=pixel[:,::-1].copy()
            flipped.tofile(mirrored)
            try:
                check_chain(mirrored,read_exr(source),edge)
            except ValueError as exc:
                require('level 0 face 0' in str(exc),'unexpected control failure')
                report['flipped_control']=str(exc)
            else:
                raise ValueError('flipped face accepted')
    old,new=[np.asarray(measurements[f'sun-{n}']['seam_center']) for n in [512,1024]]
    coarse,fine=[float(np.max(abs(x[:3]-x[3:])/x[3:])) for x in [old,new]]
    require(fine<coarse and fine<.01,'narrow source did not converge')
    report['narrow_center_error']=[coarse,fine]
    report['worst_seam']=max(r[6] for r in rows)
    path=dest/'seams.csv'
    with path.open('x',newline='') as out:
        writer=csv.writer(out)
        writer.writerow(HEADER)
        writer.writerows(rows)
    report.update(rows=len(rows),seams_sha256=sha256(path))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('run_id')
    ap.add_argument('--reference',required=True)
    args=ap.parse_args()
    request=dict(reference=args.reference,limit=LIMIT,epsilon=EPSILON,
                 cases=[('gradient',512),('axes',512),('sun',512),('sun',1024)],
                 convention='linear RGB32F, face/y/x, +X -X +Y -Y +Z -Z, centered columns and rows',
                 endpoints='paired directions per edge and triples per corner, half-level steps',
                 error='seam spread over max(mean,0.01), compare unfiltered geometry at base only')
    return experiment(args.run_id,'M3-T03','ENV-01','conversion.json',SOURCES,request,exercise)

if __name__=='__main__':
    sys.exit(main())
