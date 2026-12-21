"""Measure packaged environment lighting using one verified Metal program per experiment."""
from pathlib import Path
import shutil
import struct
from tempfile import TemporaryDirectory

import numpy as np

from run_packages import NAMES, verified
from run_ktx_macos import CASES, bounded, length
from experiment import BGFX, ENV, read_json, require, run_command, sha256
from programs import compile_programs, stage_programs, verify_programs
from renderer_macos import hardware
from sample_macos import build_sample, validate_host

HERE = Path('tests/pbr/m3')
SHADERS = Path('shaders/pbr')
SOURCES = [HERE/name for name in ('environment_probe.mm','environment_probe.py','test_environment_probe.py',
                                   'run_packages.py','run_ktx_macos.py','build_bake_macos.py','bimg_host.py')]
SOURCES += ['examples/pbr-common/environment_macos.h','examples/pbr-common/metal_host.h',
            'examples/pbr-common/programs.h','tests/pbr/common/readback.h','tests/pbr/common/programs.py',
            'tests/pbr/common/sample_macos.py','tests/pbr/m1/renderer_macos.py','include/bgfx/pbr.h',
            'src/bgfx.cpp','src/pbr.cpp','src/pbr','src/bgfx_shader.sh',SHADERS,'tools/pbr-bake/pack.py']
FIELDS = {'sky','mode','rotation','intensity','view','light','lux','compensated','scale'}


def numbers(values,shape):
    array = np.asarray(values)
    require(array.shape == shape and array.dtype.kind in 'iuf','invalid numeric shape or type')
    with np.errstate(over='ignore'):
        data = array.astype('<f4')
    require(np.isfinite(data).all(),'nonfinite float32')
    return data


def encode(normals,materials,frames,*,cancellation=False,rolled=False,tiny=False):
    w,h,n = len(normals),len(materials),len(frames)
    require(0<w<=16384 and 0<h<=256 and w*h<=1048576 and 0<n<=4096,'invalid swatch dimensions')
    directions = numbers(normals,(w,3))
    rows = numbers(materials,(h,5))
    require((abs(np.sum(directions.astype(float)**2,axis=1)-1)<=1e-4).all(),'expected unit normals')
    require((rows>=0).all() and (rows<=1).all(),'invalid material')
    require(type(cancellation) is bool and type(rolled) is bool and type(tiny) is bool
            and not (rolled and tiny),'invalid control flags')
    require(not cancellation or w==2,'opposing normal test needs two swatches')
    stream = bytearray(struct.pack('<3I',w | (int(cancellation)<<31) | (int(rolled)<<30) | (int(tiny)<<29),h,n))
    stream.extend(directions.tobytes())
    stream.extend(rows.tobytes())
    names = []
    for f in frames:
        require(isinstance(f,dict) and f.keys()==FIELDS,'unexpected frame fields')
        sky = f['sky']
        require(isinstance(sky,str) and sky in NAMES and type(f['mode']) is int and 0<=f['mode']<=20
                and type(f['compensated']) is bool,'invalid sky, mode or scattering')
        if sky not in names:
            names.append(sky)
            require(len(names)<=8,'too many environments')
        view,light,lux = numbers([f['view'],f['light'],f['lux']],(3,3))
        scale,intensity = numbers([f['scale'],f['intensity']],(2,))
        rotation = numbers(f['rotation'],(4,))
        require(view.any() and light.any() and (lux>=0).all() and scale>0 and intensity>=0
                and abs(sum(rotation.astype(float)**2)-1)<=1e-4,'invalid lighting')
        stream.extend(struct.pack('<3I15f',names.index(sky),f['mode'],f['compensated'],
                                  *view,*light,*lux,scale,*rotation,intensity))
    return names,bytes(stream)


def pixels(path,doc,w,h,n):
    size = w*h*16
    require(len(doc['reads'])==n and path.stat().st_size==size*n,'wrong readback length')
    last = -1
    for ready,current,count,generation in doc['reads']:
        require(all(type(i) is int for i in (ready,current,count,generation))
                and last<ready==current and current in doc['frame_ids']
                and count==size and generation>0,'incomplete or stale readback')
        last = current
    data = np.fromfile(path,dtype='<f4').reshape(n,h,w,4)
    require(np.isfinite(data).all(),'nonfinite pixels')
    return data


def stage_sky(root,target,entry):
    target.mkdir()
    sizes = {'environment.bin':436,**{role+'.ktx':length(role) for role in CASES}}
    require(entry['index_sha256']==entry['files']['environment.bin'],'wrong index identity')
    for name,size in sizes.items():
        file = target/name
        file.write_bytes(bounded(root/name,size))
        require(sha256(file)==entry['files'][name],f'changed environment input {name}')


def capture(dest,report,bakes,normals,materials,frames,*,cancellation=False,rolled=False,tiny=False):
    """Return raw RGBA32F samples in frame, material, normal, channel order."""
    names,data = encode(normals,materials,frames,cancellation=cancellation,rolled=rolled,tiny=tiny)
    req = report['request']
    require(req['package'] in ('Debug','Release'),'invalid development configuration')
    root,prior = verified(bakes,names)
    captures = report.setdefault('captures',[])
    if not captures:
        report['numpy'] = np.__version__
        report['hardware'] = hardware(req['device'])
        build_sample(dest,BGFX/'.build/pbr'/req['package'],HERE/'environment_probe.mm',report)
        defines = ['PBR_ENVIRONMENT=2']
        if req.get('geometry'):
            defines.append('PBR_GEOMETRY=1')
        pair = (SHADERS/'vs_surface.sc',SHADERS/'fs_surface.sc',SHADERS/'varying.def.sc',defines)
        compile_programs(dest,report['package']['build_id'],{'environment':pair},report)
        folder = dest
    else:
        folder = dest/f'capture-{len(captures)+1}'
        folder.mkdir()
    row = dict(bakes=bakes,bake_manifest=sha256(root/'bake-manifest.json'),skies=names,
               directory=str(folder.relative_to(dest)),identities={})
    captures.append(row)
    with (folder/'swatches.bin').open('xb') as stream:
        stream.write(data)
    row['swatches_sha256'] = sha256(folder/'swatches.bin')
    with TemporaryDirectory(prefix='pbr-environment-') as temp:
        cwd = Path(temp).resolve()
        env = {**ENV,**stage_programs(dest,cwd,report)}
        shutil.copy2(dest/'probe',cwd/'probe')
        shutil.copy2(folder/'swatches.bin',cwd/'swatches.bin')
        argv = ['./probe']
        expected = {'probe':report['probe_sha256'],'swatches.bin':row['swatches_sha256']}
        for name in names:
            entry = prior['packages'][name]
            stage_sky(root/name,cwd/name,entry)
            row['identities'][name] = {k:entry[k] for k in ('key','index_sha256','files')}
            argv.extend([name,entry['key'],entry['index_sha256']])
            expected.update({name+'/'+p.name:entry['files'][p.name] for p in (cwd/name).iterdir()})
        require(all(sha256(cwd/p)==digest for p,digest in expected.items()),'wrong staged inputs')
        try:
            doc = read_json(run_command(folder,row,'metal',argv,cwd=cwd,env=env))
        finally:
            if (cwd/'pixels.bin').exists():
                shutil.copy2(cwd/'pixels.bin',folder/'pixels.bin')
        require(all(sha256(cwd/p)==digest for p,digest in expected.items()),'changed staged inputs')
    row['host'] = doc
    validate_host(doc,report)
    verify_programs(doc,report)
    require(doc['registry']==report.setdefault('host',doc)['registry']
            and doc['caps']['rgba32f'] & 0x1001 == 0x1001 and doc['sky_count']==len(names)
            and len(doc['before'])==11 and doc['before']==doc['after'],'wrong device, targets or counts')
    row['pixels_sha256'] = sha256(folder/'pixels.bin')
    return pixels(folder/'pixels.bin',doc,len(normals),len(materials),len(frames))
