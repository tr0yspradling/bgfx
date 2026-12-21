"""M3-T01 · Freeze the original sky functions and verify exported EXRs independently."""
import argparse
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'m2'))
from experiment import BGFX, experiment, require, run_command, save, sha256, read_json, verify, location
from images import read_exr, write_exr, write_png
from skies import fields, panorama, radiance
from sky_cases import AXIS,LABEL,MOMENT_LIMIT,check_axes,check_face,integrate_panorama,measure
from sky_moments import moments

ROOT=Path('tests/pbr/m3')
SOURCES=[ROOT/name for name in ('run_skies.py','skies.py','sky_cases.py','sky_moments.py',
                                 'test_skies.py','test_sky_moments.py')]+[Path('tests/pbr/m2/images.py')]


def checked(run):
    dest=location('M3',run)
    report=read_json((dest/'skies.json').read_text())
    verify(BGFX,dest/'sources.zip',report['archive'])
    require(report['result']=='pass' and report['task']=='M3-T01' and report['limits']==MOMENT_LIMIT
            and report['request']['fields']==fields(),'incompatible reference fields')
    for name,record in report['reference'].items():
        require(sha256(dest/'reference'/(name+'.exr'))==record['sha256'],'changed '+name)
    return dest/'reference',report


def diagnostic(linear):
    a=linear/(1+linear)
    return np.rint(255*np.where(a<=.0031308,a*12.92,1.055*a**(1/2.4)-.055)).astype(np.uint8)


def expect_failure(why, fn, *args):
    try:
        fn(*args)
    except ValueError as e:
        return str(e)
    raise ValueError('insensitive control '+why)


def direction_cases(folder,report,skies):
    rgb=radiance(skies['axes'],AXIS)
    check_axes(rgb)
    report['axes']={k:v.tolist() for k,v in zip(LABEL,rgb)}
    turn=np.array([[0,0,1],[0,1,0],[-1,0,0]])
    indices=np.arange(6)
    sequence=[]
    for steps in range(5):
        # A positive quarter turn sends the local +Z marker to world +X.
        observed=radiance(skies['axes'],AXIS@np.linalg.matrix_power(turn,steps))
        check_axes(observed[np.argsort(indices)])
        sequence.append([LABEL[i] for i in indices])
        indices=indices[[4,5,2,3,1,0]]
    require(sequence[-1]==sequence[0],'nonperiodic axes')
    report['quarter_turns']=sequence
    p=(np.arange(160)+.5)/80-1
    u,v=np.meshgrid(p,p)
    one=np.ones_like(u)
    panels=[]
    vectors=((one,-v,-u),(-one,-v,u),(u,one,v),(u,-one,-v),(u,-v,one),(-u,-v,-one))
    for face,data in enumerate(vectors):
        d=np.stack(data,axis=-1)
        d/=np.sqrt(1+u*u+v*v)[...,None]
        obs=radiance(skies['gradient'],d)
        check_face(d,obs)
        report['controls'][LABEL[face]]=expect_failure(LABEL[face],check_face,d,obs[:,::-1])
        panels.append(diagnostic(radiance(skies['axes'],d)))
    write_png(folder/'markers.png',np.concatenate(panels,axis=1))
    report['markers_sha256']=sha256(folder/'markers.png')


def capture(dest,report):
    folder=dest/'reference'
    folder.mkdir()
    for file in ['test_skies.py','test_sky_moments.py']:
        run_command(dest,report,file,[sys.executable,'-B',ROOT/file,'-v'])
    skies=report['request']['fields']
    report.update(numpy=np.__version__,reference={},limits=MOMENT_LIMIT,controls={})
    direction_cases(folder,report,skies)
    for name,spec in skies.items():
        expected=moments(spec)
        height=report['request']['height']
        coarse=integrate_panorama(panorama(spec,height//2))
        pixels=panorama(spec,height)
        path=folder/(name+'.exr')
        write_exr(path,pixels)
        decoded=read_exr(path)
        require(np.array_equal(pixels,decoded),'loss in source EXR')
        measured=integrate_panorama(decoded)
        scale=max(1,height//384)
        preview=folder/(name+'.png')
        write_png(preview,diagnostic(pixels[::scale,::scale]))
        info=report['reference'][name]=dict(sha256=sha256(path),preview_sha256=sha256(preview),
            minimum=float(decoded.min()),maximum=float(decoded.max()),expected=expected.tolist(),
            coarse=coarse.tolist(),integral=measured.tolist(),
            coarse_error=float(np.max(abs(coarse-expected)/expected[0])))
        info['error']=measure(expected,measured)
        if name=='gradient':
            report['controls']['row-flip']=expect_failure('up',measure,expected,integrate_panorama(decoded[::-1]))
        if name=='color':
            report['controls']['extra-pi']=expect_failure('pi',measure,expected,measured*np.pi)
            report['controls']['clip']=expect_failure('clip',measure,expected,integrate_panorama(decoded.clip(0,1)))
        save(folder/(name+'.json'),dict(source=spec,record=info,metadata=report['request']['metadata']))
    report['peak_error']=max(v['error'] for v in report['reference'].values())


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('run_id')
    ap.add_argument('--height',type=int,choices=(1024,2048),default=1024)
    args=ap.parse_args()
    request=dict(height=args.height,width=args.height*2,seed=0,fields=fields(),
                 metadata=dict(revision=1,author='Original fork test fixtures',terms='bgfx LICENSE',
                        type='Uncompressed 32-bit floating point RGB OpenEXR',space='linear sRGB D65',
                        unit='relative radiance',scale=1,center='+Z',up='+Y',longitude='atan2(x,z)',
                        origin='upper left',sampling='latitude and longitude at pixel centers',
                        preview='per-channel x/(1+x), sRGB, nearest decimation, diagnostic only'))
    return experiment(args.run_id,'M3-T01','ENV-01','skies.json',SOURCES,request,capture)

if __name__=='__main__':
    sys.exit(main())
