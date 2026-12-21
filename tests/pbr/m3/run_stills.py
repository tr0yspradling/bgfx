"""Measure the study's captured scene-linear layers and corresponding display values."""
import argparse
import struct
import sys
import zlib
import numpy as np

from run_review import INPUTS, HERE, OBJECTS, SKIES, receipt
from experiment import experiment, require, run_command, sha256
from grid_cases import WIDTH, HEIGHT, display_bytes
from images import read_exr
from review_cases import box_masks, check_materials, check_sum, check_sweep, poses
from skies import fields, radiance


def read_display(path,w,h):
    # Only the minimal top-down RGB stream emitted by images.write_png.
    data=path.read_bytes()
    require(data[:8]==b'\x89PNG\r\n\x1a\n','bad PNG')
    offset=8
    for tag in (b'IHDR',b'IDAT',b'IEND'):
        require(offset+12<=len(data),'missing chunk')
        n=int.from_bytes(data[offset:offset+4],'big')
        pos=offset+8
        offset+=12+n
        require(offset<=len(data) and data[pos-4:pos]==tag and
                zlib.crc32(data[pos-4:pos+n])==int.from_bytes(data[pos+n:offset],'big'),'bad chunk')
        if tag==b'IHDR':
            require(data[pos:pos+n]==struct.pack('>IIBBBBB',w,h,8,2,0,0,0),'wrong header')
        elif tag==b'IDAT':
            decoder=zlib.decompressobj()
            try:
                raw=decoder.decompress(data[pos:pos+n],h*(3*w+1)+1)
            except zlib.error as exc:
                raise ValueError('invalid image') from exc
            require(decoder.eof and not decoder.unused_data and len(raw)==h*(3*w+1),'wrong rows')
        else:
            require(not n and len(data)==offset,'trailing bytes')
    rows=np.frombuffer(raw,dtype=np.uint8).reshape(h,3*w+1)
    require(not rows[:,0].any(),'filtered row')
    return rows[:,1:].reshape(h,w,3)


def check_encode(hdr,rgb,diagnostic):
    opaque=hdr[:,:,3]==1
    require(opaque.any(),'missing surfaces')
    worst=np.max(np.abs(display_bytes(hdr[opaque,:3],diagnostic)-rgb[opaque]))
    require(worst<=1,'unexpected display mapping '+str(worst))
    return int(worst)


def check_layers(images):
    combined=images['combined']
    actual=images['direct']
    sky=images['environment']
    require(np.array_equal(images['zero'],actual),'nonzero light at zero intensity')
    return dict(light=check_sum(combined,actual,sky),
                terms=check_sum(combined,images['diffuse'],images['specular']),
                doubling=check_sum(images['double'],sky,sky))


def panorama(sky,angle):
    y,x=np.mgrid[44:104,756:1254]
    longitude=(x+.5-1005)*(2*np.pi/500)-np.radians(angle)
    latitude=(74-y-.5)*.02
    rays=np.stack([np.cos(latitude)*np.sin(longitude),np.sin(latitude),
                   np.cos(latitude)*np.cos(longitude)],axis=2)
    return display_bytes(radiance(fields()[sky],rays))


def check_view(image,expected):
    delta=np.abs(image.astype(float)-expected)
    rms=np.sqrt((delta**2).mean())
    # The overview reads mip 2 of the source while the analytical image
    # samples the field at pixel centers. Keep edge errors visible.
    require(rms<4,'unexpected map angle or scale '+str(rms))
    return dict(rms=float(rms),peak=int(delta.max()),p95=float(np.percentile(delta,95)))


def measure(dest,report):
    root,doc=receipt(report['request']['study'])
    run_command(dest,report,'controls',[sys.executable,'-B',HERE/'test_stills.py','-v'])
    run_command(dest,report,'cases',[sys.executable,'-B',HERE/'test_review.py','-v'])
    folder=root/'material-review'
    report.update(study_sha256=sha256(root/'review.json'),package=doc['package'],
                  numpy=np.__version__,fallback=doc['fallback_samples'])
    for sky in SKIES:
        layers={}
        row=report[sky]=dict(surface_codes={},panorama={},regions={})
        for shot in poses():
            name=shot['name']
            if shot['sky']!=sky or '-repeat-' in name:
                continue
            for ext in ('exr','png'):
                require(sha256(folder/f'{name}.{ext}')==doc['files'][name][ext],'changed image '+name)
            hdr=read_exr(folder/f'{name}.exr')
            rgb=read_display(folder/f'{name}.png',WIDTH,HEIGHT)
            require(hdr.shape==(HEIGHT,WIDTH,4),'wrong HDR size')
            suffix=name[len(sky)+1:] or 'combined'
            row['surface_codes'][suffix]=check_encode(hdr,rgb,shot['mode'] in (4,5,6,8))
            if suffix in ('combined','90','180','270'):
                row['panorama'][suffix]=check_view(rgb[44:104,756:1254],panorama(sky,shot['angle']))
            if suffix in ('combined','base','inputs','diffuse','specular','direct','environment','double','zero'):
                layers[suffix]=hdr
        row['peak_relative_error']=check_layers(layers)
        masks=box_masks(layers['base'])
        row['coverage']=check_materials(layers['base'],layers['inputs'],masks)
        row['sweep']=check_sweep(layers['inputs'][979,720:1820])
        row['opaque']=int((layers['combined'][:,:,3]==1).sum())
        for obj in OBJECTS:
            name=obj['name']
            mask=masks[name]
            values={}
            for term in ('direct','environment','combined','diffuse','specular'):
                rgb=layers[term][mask,:3].astype(float)
                values[term]=dict(mean=rgb.mean(axis=0).tolist(),peak=float(rgb.max()))
            row['regions'][name]=values
            require((values['diffuse']['peak']==0)==(obj['material'][1]==1)
                    and values['specular']['peak']>0 and values['environment']['peak']>0,
                    'missing material contrast '+name)
    require(report['studio']['coverage']==report['outdoor']['coverage'],'different framing')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run')
    p.add_argument('--study',required=True)
    args=p.parse_args()
    inputs=[*INPUTS,*[HERE/f for f in ('run_stills.py','test_stills.py','skies.py','sky_cases.py')]]
    sys.exit(experiment(args.run,'M3-T10','ENV-04','stills.json',inputs,vars(args),measure,level='E3'))
