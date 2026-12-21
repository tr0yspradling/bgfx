"""ENV-02. Reproduce every environment twice and freeze expected identities outside each package."""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import numpy as np

from build_bake_macos import TOOL,RECEIPT
from experiment import BGFX,experiment,location,read_json,require,run_command,save,sha256,verify
from run_skies import checked as skies
from run_reflectance import checked as lookup
from run_ktx_macos import parse

sys.path.insert(0,str(BGFX/'tools/pbr-bake'))
import pack

TEST=Path('tests/pbr/m3')
NAMES=['studio','outdoor','sun','white','color','gradient','axes']
SOURCES=['tools/pbr-bake',*[TEST/n for n in (
    'run_packages.py','build_bake_macos.py','bimg_host.py','test_build_bake_macos.py','test_pack.py',
    'test_bake_cli.py','test_ktx_writer.py','ktx_writer.cpp','run_ktx_macos.py','run_skies.py',
    'run_reflectance.py')]]


def verified(run,names):
    folder=location('M3',run)
    rec=read_json((folder/pack.MANIFEST).read_text())
    require(rec['task']=='M3-T07' and rec['result']=='pass' and rec['run']==run
            and set(rec['packages'])==set(NAMES),'unverified bake')
    verify(BGFX,folder/'sources.zip',rec['archive'])
    for name in names:
        entry=rec['packages'][name]
        root=folder/name
        require(entry['files']==entry['repeat'] and entry['files'][pack.MANIFEST]==sha256(root/pack.MANIFEST),
                'inconsistent bake receipt')
        pack.verify(root,entry['key'],entry['index_sha256'])
    return folder,rec


def hashes(folder):
    return {p.name:sha256(p) for p in sorted(folder.iterdir())}


def compare_scale(root,doubled):
    changes={}
    for name in ('source','diffuse','specular'):
        path=name+'.ktx'
        a=parse(name,(root/path).read_bytes())
        b=parse(name,(doubled/path).read_bytes())
        peaks=[]
        for lo,hi in zip(a,b):
            expected=lo[...,:3].astype(float)*2
            observed=hi[...,:3].astype(float)
            require(np.min(expected)>0,'unexpected black channel')
            peaks.append(float(np.max(abs(expected-observed)/expected)))
        require(max(peaks)<=.01,'nonlinear package')
        changes[name]=peaks
    for name in ('basis.ktx','compact.ktx'):
        require(sha256(root/name)==sha256(doubled/name),'changed unit table')
    return changes


def assess(dest,report):
    args=report['request']
    ref,info=skies(args['reference'])
    table,brdf=lookup(args['lookup'])
    compact=location('M3',args['compact'])
    prior=read_json((compact/'compact.json').read_text())
    verify(BGFX,compact/'sources.zip',prior['archive'])
    require(prior['result']=='pass' and prior['task']=='M3-T05' and
            prior['reference_sha256']==sha256(ref.parent/'skies.json'),'wrong compact reference')
    report.update(skies=prior['reference_sha256'],basis=brdf['table'],
                  compact=sha256(compact/'compact.json'),packages={})
    for f in ('test_build_bake_macos.py','test_ktx_writer.py'):
        run_command(dest,report,f,[sys.executable,'-B',TEST/f,'-v'])
    for step in ('build','reuse'):
        row=read_json(run_command(dest,report,step,[sys.executable,'-B',TEST/'build_bake_macos.py']))
        require(row['tool']==str(TOOL) and row['sha256']==sha256(TOOL) and
                (step=='build' or not row['compiled'] and not row['linked']),'unexpected host build')
    report['baker']=read_json(RECEIPT.read_text())
    run_command(dest,report,'cli',[sys.executable,'-B',TEST/'test_bake_cli.py',TOOL,ref/'sun.exr',
                table/'reflectance.bin',compact/'24000-base.r32f','-v'])
    meta=info['request']['metadata']
    identity=pack.tool_identity(TOOL)
    keys=set()
    for name in NAMES:
        field=info['request']['fields'][name]
        emitter=[row for row in field['lobes'] if row['sharpness']>=4096]
        require(len(emitter)<=1,'too many compact lights')
        light=None
        if emitter:
            item=emitter[0]
            light=[*item['axis'],item['sharpness'],*item['rgb']]
        declarations=dict(author=meta['author'],license=meta['terms'],units=meta['unit'],scale=1.,
                          color_space='linear-srgb',generator=field,light=light)
        src=pack.source(info['reference'][name]['sha256'],info['request']['width'],info['request']['height'],
                        **declarations)
        expected=pack.key(dict(source=src,recipe=pack.recipe(src),tool=identity))
        require(expected not in keys,'stale or duplicate bake key')
        keys.add(expected)
        path=ref/(name+'.exr')
        root=dest/name
        doc=pack.publish(path,root,TOOL,args['workers'][0],**declarations)
        require(doc['key']==expected and doc['index']['bytes']==436,'wrong recipe or schema')
        require(pack.digest((root/'basis.ktx').read_bytes()[68:])==brdf['table'],'different basis bytes')
        if light:
            require(pack.digest((root/'compact.ktx').read_bytes()[68:])==
                    prior['files'][str(light[3])+'-base.r32f'],'different compact table')
        entry=report['packages'][name]=dict(files=hashes(root),key=expected,index_sha256=doc['index']['sha256'])
        # Independent fresh jobs, input files and output directories. No bake cache.
        with TemporaryDirectory(dir=dest) as td:
            moved=Path(td)/'panorama'
            moved.write_bytes(path.read_bytes())
            other=Path(td)/'repeat'
            pack.publish(moved,other,TOOL,args['workers'][1],**declarations)
            entry['repeat']=hashes(other)
            require(entry['repeat']==entry['files'],'changed package '+name)
            if name=='outdoor':
                double=Path(td)/'double'
                two=pack.publish(moved,double,TOOL,args['workers'][0],**dict(declarations,scale=2.))
                require(two['key']!=expected and np.array_equal(pack.light_values(two['inputs']['source'])[4:],
                        np.array(pack.light_values(src)[4:])*2),'incorrect compact scaling')
                report['doubled']=dict(receipt=two['key'],files=hashes(double),max_fraction=compare_scale(root,double))
        if name in ('studio','outdoor'):
            entry['controls']=run_command(dest,report,'controls-'+name,[sys.executable,'-B',
                                        TEST/'test_pack.py',root,'-v']).strip()
        save(dest/(name+'.json'),entry)
        print(name,expected,flush=True)
    require(pack.tool_identity(TOOL)==identity,'different baker at completion')


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('run_id')
    for arg in ['reference','compact','lookup']:
        ap.add_argument('--'+arg,required=True)
    args=vars(ap.parse_args())
    run_id=args.pop('run_id')
    args.update(workers=[10,6],source_names=NAMES)
    sys.exit(experiment(run_id,'M3-T07','ENV-02',pack.MANIFEST,SOURCES,args,assess))
