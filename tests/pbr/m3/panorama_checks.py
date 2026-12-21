"""Original input cases for the host panorama reader."""
from pathlib import Path
import struct
import numpy as np
from bimg_host import FLAGS
from experiment import build, require, run_command, sha256
from images import write_exr


def checks(dest, report, libs, reference):
    folder = dest/'panorama-fixtures'
    folder.mkdir()
    skies = [reference/(name+'.exr') for name in 'axes color gradient outdoor studio sun white'.split()]
    rgba = np.ones((2,4,4),dtype='f4')
    rgba[0,0,:3] = [2,1,.25]
    rgba[-1,-1,:3] = [4,3,5]
    source = folder/'opaque.exr'
    write_exr(source,rgba)
    data = source.read_bytes()
    head = b'#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n'
    flat = head+b'-Y 2 +X 4\n'+bytes([128,64,32,136])*8
    rle = head+b'-Y 4 +X 8\n'+bytes([2,2,0,8,136,128,136,64,136,32,136,136])*4

    def save(name, content):
        file = folder/name
        file.write_bytes(content)
        return file

    def tagged(red):
        payload = struct.pack('<8f',red,.33,.30,.60,.15,.06,.3127,.329)
        tag = b'chromaticities\0chromaticities\0'+struct.pack('<I',32)+payload
        start = len(data)-16-2*(8+64)
        offsets = struct.pack('<QQ',start+16+len(tag),start+88+len(tag))
        return data[:8]+tag+data[8:start]+offsets+data[start+16:]

    valid = skies+[save('tagged.exr',tagged(.64)),save('rle.hdr',rle),save('flat.hdr',flat),source]
    start = len(data)-16-2*(8+64)
    invalid = [folder/'missing.exr',save('empty.exr',b''),save('other.png',b'PNG'),
               save('short.exr',data[:-1]),save('trailing.exr',data+b'?'),
               save('offset.exr',data[:start]+bytes(8)+data[start+8:]),
               save('space.exr',tagged(.708)),
               save('transfer.exr',data.replace(b'scanlineSHA256',b'colorTransferX')),
               save('large.exr',data[:37]+struct.pack('<II',8191,4095)+data[45:]),
               save('extent.exr',data[:37]+struct.pack('<I',2)+data[41:]),
               save('channel.exr',data.replace(b'G\0\2\0',b'Y\0\2\0')),
               save('short.hdr',flat[:-1]),save('broken.hdr',rle[:-1]),
               save('bad-run.hdr',rle[:-2]+bytes([137,1])),
               save('orientation.hdr',flat.replace(b'-Y',b'+Y')),
               save('gamma.hdr',flat.replace(b'FORMAT',b'GAMMA=2.2\nFORMAT'))]
    for label,offset,value in [('negative',-4,-1),('nan',-8,np.nan),('inf',-16,np.inf),
                               ('alpha',-64,.99)]:
        invalid.append(save(label+'.exr',data[:offset]+struct.pack('<f',value)+data[len(data)+offset+4:]))
    summary = report['input_checks'] = dict(valid=[p.name for p in valid],
        fixtures={p.name:sha256(p) for p in folder.iterdir()}, modes={})
    for mode in ('debug','release','sanitize'):
        name = 'panorama-'+mode
        exe = build(dest,report,name,['tests/pbr/m3/panorama_checks.cpp','tools/pbr-bake/panorama.cpp'],
                    flags=[*FLAGS,'-Itools/pbr-bake'],libs=libs,mode=mode)
        diagnostics = run_command(dest,report,name,[exe,*valid,*invalid]).splitlines()
        cases = ['null-path','null-space','srgb','linear-bt2020','zero','negative','nan','inf',
                 'overflow','underflow']+[p.name for p in invalid]
        require(len(diagnostics)==len(cases) and all(diagnostics),'missing diagnostic')
        summary['modes'][mode] = dict(zip(cases,diagnostics))
