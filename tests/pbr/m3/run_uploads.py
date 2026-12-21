"""Run CPU corruption and allocation controls, then sample all packaged texels through one native probe."""
import argparse
from hashlib import sha256 as fingerprint
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import numpy as np

import run_ktx_macos as gpu
from run_packages import verified,NAMES,hashes
from experiment import BGFX,ENV,CXX,MODES,experiment,read_json,require,run_command,sha256
from programs import stage_programs,verify_programs
from sample_macos import validate_host

HERE=gpu.HERE
SOURCES=[HERE/n for n in ('run_uploads.py','run_packages.py','ktx_macos.mm','shaders/ktx.sc',
    'run_ktx_macos.py','test_ktx_macos.py','package_validation.cpp','test_package_validation.py',
    'environment_lifetime.cpp')]
SOURCES+=['examples/pbr-common/environment_macos.h','examples/pbr-common/metal_host.h',
          'examples/pbr-common/programs.h','tests/pbr/m1/mock_device.h','tests/pbr/common/readback.h',
          'tests/pbr/common/programs.py','tests/pbr/common/sample_macos.py','tests/pbr/m1/renderer_macos.py',
          gpu.VERTEX/'vertex.sc',gpu.VERTEX/'varying.def.sc','src/bgfx_shader.sh','include/bgfx/pbr.h',
          'src/pbr','src/pbr.cpp','src/bgfx.cpp']


def controls(dest,report,base,packages):
    flags=['-Iinclude','-DBGFX_CONFIG_PBR=1','-DBGFX_PBR_MOCK_DEVICE=1','-x','objective-c++']
    run_command(dest,report,'offline',[sys.executable,'-B','-m','unittest','discover',
                                      '-s',HERE,'-p','test_ktx_macos.py','-v'])
    report['controls']={}
    with TemporaryDirectory() as td:
        for mode in ('release','debug','sanitize'):
            for source in ('package_validation','environment_lifetime'):
                test=mode+'-'+source
                binary=Path(td)/test
                run_command(dest,report,'build-'+test,
                            [*CXX,*MODES[mode],*flags,HERE/(source+'.cpp'),'src/pbr.cpp','-o',binary])
                row=report['controls'][test]=dict(binary=sha256(binary))
                for name in ('studio','outdoor'):
                    entry=packages[name]
                    args=[binary,base/name]
                    if source=='environment_lifetime':
                        args.extend((entry['key'],entry['index_sha256']))
                    result=run_command(dest,report,test+'-'+name,args).strip()
                    if source=='environment_lifetime':
                        require('unsupported=7 rollback=18 live=0' in result,'missing rollback control')
                    else:
                        require('accepted=3 rejected=' in result and 'duplicate=rejected' in result
                                and int(result.split('rejected=')[1].split()[0])>=281,
                                'missing rejection controls')
                    row[name]=result


def sample(dest,report,base,name,entry):
    folder=dest/name
    folder.mkdir()
    directory=base/name
    doc=report['samples'][name]=dict(request=dict(directory=str(directory)),textures={})
    expected={}
    with TemporaryDirectory() as td:
        stage=Path(td).resolve()
        env={**ENV,**stage_programs(dest,stage,report)}
        index=gpu.bounded(directory/'environment.bin',436)
        require(entry['index_sha256']==fingerprint(index).hexdigest(),'changed runtime index')
        (stage/'environment.bin').write_bytes(index)
        for role in gpu.CASES:
            file=role+'.ktx'
            raw=gpu.bounded(directory/file,gpu.length(role))
            target=stage/file
            target.write_bytes(raw)
            require(sha256(target)==entry['files'][file],'changed payload')
            expected[role]=gpu.parse(role,raw)
            doc['textures'][role]=dict(bytes=len(raw),sha256=entry['files'][file])
        argv=[dest/'probe',entry['key'],entry['index_sha256']]
        host=read_json(run_command(folder,doc,'metal',argv,cwd=stage,env=env))
        doc['host']=host
        validate_host(host,report)
        verify_programs(host,report)
        require(len(host['before'])==11 and host['before']==host['after']
                and host['registry']==report['host']['registry']
                and host['transaction']==['initial','payload','key','index','preserved','reloaded','retired'],
                'unexpected device, leak or failed transaction')
        prior=host['prior_reads']
        require(len(prior)==len(host['reads']) and all(
                ready==frame and frame in host['frame_ids'] and frame<current[0] and metadata==current[2:]
                for (ready,frame,*metadata),current in zip(prior,host['reads'])),'stale or incomplete capture')
        for role in gpu.CASES:
            raw=stage/(role+'.rgba')
            require(sha256(raw)==sha256(stage/(role+'.prior.rgba')),'different capture after reload')
            raw.replace(folder/raw.name)
        gpu.compare(folder,doc,expected)
    doc['points']=sum(int(np.prod(level.shape[:-1])) for levels in expected.values() for level in levels)
    doc['fractional']=sum((len(levels)-1)*30 for levels in expected.values())
    require((doc['points'],doc['fractional'])==(2758622,450),'missing level')
    require(hashes(directory)==entry['files'],'mutated original package')
    print(name,doc['points'],doc['fractional'],flush=True)


def measure(dest,report):
    args=report['request']
    base,prior=verified(args['bakes'],NAMES)
    entries=prior['packages']
    report['bake_manifest']=sha256(base/'bake-manifest.json')
    if args['controls']:
        controls(dest,report,base,entries)
    gpu.measure(dest,report)
    report['samples']={}
    for name in NAMES:
        sample(dest,report,base,name,entries[name])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    parser.add_argument('--bakes',required=True)
    parser.add_argument('--package',choices=('Debug','Release'),required=True)
    parser.add_argument('--device',default='Apple M3 Max')
    parser.add_argument('--controls',action='store_true',help='also run CPU negative and sanitizer checks')
    args=vars(parser.parse_args())
    args.update(directory=None,key=None,index_sha256=None)
    sys.exit(experiment(args['run'],'M3-T07','ENV-02','uploads.json',SOURCES,args,measure,level='E3'))
