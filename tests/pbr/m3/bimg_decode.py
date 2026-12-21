"""Observe every float in selected EXR, Radiance RGBE and bimg round trips."""
from pathlib import Path
import numpy as np
from bimg_host import FLAGS
from experiment import build,read_json,require,run_command,sha256
from images import write_exr
from skies import fields,panorama

ROOT=Path('tests/pbr/m3')


def compare(stage,reference,actual,limit,note):
    a,b=np.asarray(reference,dtype=float),np.asarray(actual,dtype=float)
    require(a.size and a.shape==b.shape and np.isfinite(a).all() and np.isfinite(b).all(),
            'invalid observed image')
    delta=np.abs(a-b)
    error=float(np.max(delta/np.maximum(np.abs(a),.01)))
    return dict(stage=stage,level=0,samples=a.size,maximum=float(delta.max()),relative=error,
                limit=limit,status='pass' if error<=limit else 'fail',note=note)


def validate_info(info,shape,kind,space):
    height,width,channels=shape
    expected=dict(width=width,height=height,format='rgba32f',transfer='linear',primaries=space,
                  srgb=False,cube=False,layers=1,levels=1,source=kind)
    require(channels==4 and all(info.get(k)==v for k,v in expected.items()),
            f'unexpected source metadata {info}')


def rgbe_fixture(shift):
    # Two literal four-pixel scanlines. Interpret an RGB byte as
    # (byte+0.5) * 2^(E-128-8) for positive E. Width below eight has no RLE.
    atoms=np.array([[[24,75,221,118],[191,1,3,128],[80,128,20,135],[255,128,17,134]],
                    [[230,244,251,122],[10,128,4,138],[141,112,92,126],[128,64,32,131]]],np.uint8)
    atoms[...,3]+=shift
    expected=np.ones_like(atoms,dtype=np.float32)
    expected[...,:3]=np.ldexp(atoms[...,:3].astype(np.float32)+.5,atoms[...,3:].astype(int)-136)
    return b'#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 2 +X 4\n'+atoms.tobytes(),expected


def audit(dest,report,libs):
    tool=build(dest,report,'read-hdr',[ROOT/'bimg_decode.cpp'],flags=FLAGS,libs=libs)
    results=[]
    details=report['decode']={}
    pairs={}
    def probe(label,file,expected,space,kind='exr',write=False):
        path=dest/(label+'.f32')
        args=[tool,file,path]
        if write:
            args+=[dest/(label+'-export.exr'),dest/(label+'-export.hdr')]
        info=read_json(run_command(dest,report,label,args))
        validate_info(info,expected.shape,kind,space)
        pixels=np.fromfile(path,dtype='<f4').reshape(expected.shape)
        details[label]=dict(info=info,source_sha256=sha256(file),pixels_sha256=sha256(path),
                            extrema=[float(pixels.min()),float(pixels.max())])
        return pixels

    for shift in (0,1):
        tag=str(1<<shift)
        hdr,expected=rgbe_fixture(shift)
        raw=dest/('manual'+tag+'.hdr')
        raw.write_bytes(hdr)
        actual=probe('rgbe'+tag,raw,expected,'unknown','hdr')
        results.append(compare('rgbE-'+tag,expected,actual,0,'literal Radiance scanlines'))
        lower=expected.copy()
        lower[-1,-1,:3]=[v*(1<<shift) for v in [4.,2.,1.]]
        error=compare('lower bound',actual,lower,.01,'control')
        require(error['status']=='fail','RGBE low-edge substitution undetected')
        details['rgbe'+tag]['lower_edge_control']=error
        pairs['rgbE'+tag]=actual
        scene=panorama(fields()['outdoor'],96)*(1<<shift)
        alpha=np.ones_like(scene[:,:,:1])
        for mode in ['rgb','rgba']:
            label=mode+tag
            file=dest/(label+'.exr')
            if mode=='rgba':
                alpha[::3,::5]=.25
            expected=np.concatenate((scene,alpha),axis=2)
            write_exr(file,scene if mode=='rgb' else expected)
            pixels=probe(label,file,expected,'bt709',write=mode=='rgba')
            results.append(compare('exr-'+label,expected,pixels,0,
                           'untagged, BT.709 default, declared linear sRGB, top row first'))
            pairs[mode+tag]=pixels
            if mode=='rgba':
                require(details[label]['info']['alpha'],'lost alpha flag')
                recovered=probe(label+'-exr',dest/(label+'-export.exr'),expected,'bt2020')
                results.append(compare('exr-export-'+tag,expected,recovered,0,
                                  'explicit BT.2020 tag, no primary conversion requested'))
                roundtrip=probe(label+'-hdr',dest/(label+'-export.hdr'),expected,'unknown','hdr')
                require(np.all(roundtrip[...,3]==1),'RGBE alpha')
                results.append(compare('hdr-export-'+tag,expected[...,:3],roundtrip[...,:3],.01,
                               'RGBE has no alpha, compare against original per-channel linear values'))
                pairs['export'+tag]=roundtrip
    for kind in ['rgbE','rgb','rgba','export']:
        a,b=pairs[kind+'1'],pairs[kind+'2']
        require(np.array_equal(a[...,3],b[...,3]),'alpha scaled with radiance')
        results.append(compare('double-'+kind,2*a[...,:3],b[...,:3],.01,
                               'decoded twice-bright input compared with twice the decoded base'))
    require(all(r['status']=='pass' for r in results if not r['stage'].startswith('hdr-export')),
            'unexpected decode or scaling loss')
    return results
