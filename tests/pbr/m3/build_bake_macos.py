"""Incremental arm64 Release pbr-bake using the reviewed native host libraries."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from bimg_host import BGFX, FLAGS, libraries, require, sha256
from experiment import CXX, MODES, ENV, native, read_json, verify_inputs

UNITS=('compact','cube','diffuse','ktx','main','panorama','separate','specular')
SOURCE=Path('tools/pbr-bake')
ROOT=BGFX/'.build/osx-arm64'
TOOL=ROOT/'bin/pbr-bakeRelease'
OBJECTS=ROOT/'obj/Release/pbr-bake'
RECEIPT=TOOL.with_suffix('.json')


def capture(*args):
    return subprocess.check_output(args,cwd=BGFX,env=ENV,text=True).strip()


def dirty(previous,current):
    return previous!=current


def guard(path,expected):
    require(not path.is_symlink() and path.resolve()==path,'redirected '+str(path))
    if path.exists():
        require(expected is not None,'unrecorded '+str(path))
        require(path.is_file() and sha256(path)==expected,'changed '+str(path))


def dependencies(args,stem):
    # Let the compiler resolve transitive non-system includes with the actual flags.
    line=capture(*args,'-MM','-MT','t',SOURCE/(stem+'.cpp'))
    require(line.startswith('t: '),'unexpected dependency listing')
    paths=shlex.split(line[3:].replace('\\\n',' '))
    require(paths and all(not Path(p).is_absolute() for p in paths),'unexpected host include')
    return {p:sha256(BGFX/p) for p in sorted(set(paths))}


def inputs():
    repos={}
    for repo in ('bgfx','bimg','bx'):
        args=['git','--no-optional-locks','-C',BGFX.parent/repo]
        repos[repo]=dict(head=capture(*args,'rev-parse','HEAD'),status=capture(*args,'status','--porcelain'))
    verify_inputs(repos)
    link={}
    libs=libraries(link)
    args=[*CXX,*MODES['release'],*FLAGS]
    compiler=capture('xcrun','--find','clang++')
    recipe=dict(flags=args,compiler_sha256=sha256(compiler),sdk=capture('xcrun','--show-sdk-version'),
                sdk_build=capture('xcrun','--show-sdk-build-version'),builder=sha256(__file__))
    with ThreadPoolExecutor(max_workers=4) as pool:
        deps=dict(zip(UNITS,pool.map(lambda stem:dependencies(args,stem),UNITS)))
    config=dict(recipe=recipe,dependencies=deps,link=[Path(v).name for v in libs],
                libraries=link['host_libs'],checkout=repos['bgfx']['head'])
    return config,libs


def build():
    native()
    for folder in (OBJECTS,TOOL.parent):
        require(folder.resolve()==folder,'redirected '+str(folder))
        folder.mkdir(parents=True,exist_ok=True)
    lock=OBJECTS/'.lock'
    require(not lock.is_symlink(),'redirected lock')
    with lock.open('a') as stream, tempfile.TemporaryDirectory(dir=OBJECTS) as td:
        fcntl.flock(stream,fcntl.LOCK_EX)
        require(not RECEIPT.is_symlink(),'redirected host receipt')
        old=read_json(RECEIPT.read_text()) if RECEIPT.exists() else {}
        guard(TOOL,old.get('sha256'))
        config,libs=inputs()
        prior=old.get('config',{})
        scratch=Path(td)
        changed=[]
        objects={}
        for unit in UNITS:
            path=OBJECTS/(unit+'.o')
            guard(path,old.get('objects',{}).get(unit))
            before=(prior.get('recipe'),prior.get('dependencies',{}).get(unit))
            if not path.exists() or dirty(before,(config['recipe'],config['dependencies'][unit])):
                changed.append(unit)
                path=scratch/path.name
            objects[unit]=path

        def compile_unit(stem):
            argv=[*config['recipe']['flags'],'-c',SOURCE/(stem+'.cpp'),'-o',objects[stem]]
            subprocess.run(argv,check=True,cwd=BGFX,env=ENV)
        if not changed and TOOL.exists() and prior==config:
            return old,changed,False

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(compile_unit,changed))
        binary=scratch/TOOL.name
        argv=[*config['recipe']['flags'],*objects.values(),*libs,'-o',binary]
        subprocess.run(argv,check=True,cwd=BGFX,env=ENV)
        require(config==inputs()[0],'inputs changed during build')
        record=dict(config=config,objects={k:sha256(p) for k,p in objects.items()},sha256=sha256(binary))
        receipt=scratch/RECEIPT.name
        receipt.write_text(json.dumps(record,indent=2,sort_keys=True)+'\n')
        for unit in changed:
            objects[unit].replace(OBJECTS/objects[unit].name)
        binary.replace(TOOL)
        receipt.replace(RECEIPT)
        return record,changed,True


if __name__=='__main__':
    os.umask(0o077)
    result,changed,linked=build()
    print(json.dumps(dict(tool=str(TOOL),sha256=result['sha256'],compiled=changed,linked=linked)))
