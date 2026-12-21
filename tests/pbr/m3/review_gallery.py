"""Collect verified local captures and metrics for offline human review. No network or installation."""
import argparse
import csv
import html
import json
import sys
import zipfile

from run_review import BGFX, HERE, SKIES, receipt
from experiment import experiment, location, read_json, require, run_command, sha256, verify

NAMES=dict(paint='Matte paint',metal='Polished metal',ceramic='Rough ceramic',
           chrome='Chrome',matte='Matte')
VIEWS=('','direct','diffuse','specular','environment','spheres','plain','90','180','270',
       'normals','base','inputs','prefilter','irradiance','horizon','zero','double')


def copy_checked(source,target,digest):
    require(not target.exists() and not target.is_symlink() and sha256(source)==digest,
            f'changed source or existing target {target.name}')
    with target.open('xb') as out:
        out.write(source.read_bytes())
    require(sha256(target)==digest,'different output')


def same_build(study,items):
    key=study['package']['build_id']
    require(study['result']=='pass' and all(i['result']=='pass' and i['package']['build_id']==key
                                            for i in items),'build mismatch or unsuccessful run')


def summarize(rows,sky,name):
    group=[v for v in rows if v['sky']==sky and v['object']==name]
    require(len(group)==9 and {(v['channel'],v['group']) for v in group}==
            {(c,g) for c in 'RGB' for g in ('full','bright','other')},'missing comparison')
    expected=.05 if sky=='studio' else .1
    require(all(v['passed']=='True' and 0<=float(v['nrms'])<=float(v['limit'])==expected for v in group),
            'comparison out of bounds')
    return max(float(v['nrms']) for v in group)


def review_form(study,files):
    require(study['request']['human_review']=='pending','expected a pending review')
    rows=[]
    for sky in SKIES:
        for suffix in ('.png','.mp4'):
            leaf=sky+suffix
            require(leaf in files,'missing review capture '+leaf)
            rows.append(f'| {leaf} | `{files[leaf]}` |')
    return f"""# M3 · Two-sky material review

**Pending human review.** Save a separate copy with your observations.
Keep the original captures and manifest together.

| Record | Decision or notes |
| --- | --- |
| Reviewer and date | |
| Studio still and full rotation | |
| Outdoor still and full rotation | |
| Direct, diffuse and specular views | |
| Chrome, matte and roughness controls | |
| Affected object, view, angle or frame | |
| Rationale and any requested changes | |
| Overall decision | Pending |

Use the same viewing conditions for both skies. Track the warm panel
across the glossy end of the strip from 137° to 153°. Check the outdoor
sun on chrome and the knot, the ceramic ribs and the 360° wrap.
The movies use 60 frames per second and 0.25° per frame, starting at 0°.

## Fixed inputs

- Build `{study['package']['build_id']}`
- Environment manifest SHA-256 `{study['bake_manifest']}`
- Shader manifest SHA-256 `{study['programs_sha256']}`
- Orthographic view, fixed white light at 2.15 lux, exposure 1, no jitter

| File | SHA-256 |
| --- | --- |
""" + '\n'.join(rows) + '\n'


def load(run,file,task):
    src=location(task[:2],run)
    doc=read_json((src/(file+'.json')).read_bytes())
    require(doc['run']==run and doc['task']==task and doc['result']=='pass','wrong input '+run)
    verify(BGFX,src/'sources.zip',doc['archive'])
    return src,doc


def assemble(dest,report):
    run_command(dest,report,'checks',[sys.executable,'-B',HERE/'test_gallery.py','-v'])
    req=report['request']
    root,study=receipt(req['study'])
    stills,checks=load(req['stills'],'stills','M3-T10')
    match,score=load(req['integral'],'comparison','M3-T10')
    motion,clips=load(req['movies'],'movies','M3-T10')
    sweep,strip=load(req['strip'],'strip','M3-T10')
    raw,turns=load(clips['request']['turns'],'turns','M3-T10')
    comparison,regions=load(req['regions'],'comparison','M3-T09')
    direct,grid=load(req['grid'],'grid','M2-T06')
    same_build(study,[checks,score,clips,strip,turns,regions,grid])
    digest=sha256(root/'review.json')
    require(all(i['study_sha256']==digest for i in (checks,score,turns))
            and clips['turns_sha256']==sha256(raw/'turns.json')
            and strip['study']==req['study'] and strip['frames_sha256']==turns['files']['studio.bgra']
            and regions['bake_digest']==study['bake_manifest'] and not regions['failures'],
            'unrelated measurements')
    report.update(package=study['package'],source_reports={p.name+'@'+p.parents[2].name:sha256(p) for p in
        (root/'review.json',stills/'stills.json',match/'comparison.json',motion/'movies.json',
         sweep/'strip.json',raw/'turns.json',comparison/'comparison.json',direct/'grid.json')})
    folder=dest/'material-review'
    folder.mkdir()
    for sky in SKIES:
        for view in VIEWS:
            name=sky+('-'+view if view else '')
            leaf=name+'.png'
            copy_checked(root/'material-review'/leaf,folder/leaf,study['files'][name]['png'])
        flags=clips[sky]['motion']
        require(flags['frames']==1440 and not flags['failures'] and flags['wrap_checked']
                and all(not v['flagged_to_deg'] for v in flags['regions'].values()),'review motion flags')
        for leaf in (sky+'.mp4',sky+'-motion.csv'):
            copy_checked(motion/'material-review'/leaf,folder/leaf,clips['files'][leaf])
        for leaf in ('comparison.svg','errors.csv'):
            copy_checked(comparison/'differences'/sky/leaf,folder/(sky+'-'+leaf),
                         regions['skies'][sky]['files'][leaf])
    for name in ('sphere-grid','grid-rotated','grid-diffuse','grid-specular'):
        leaf=name+'.png'
        copy_checked(direct/leaf,folder/leaf,grid['captures'][name]['png'])
    reference=grid['grid_reference']
    for leaf,digest in [('grid-reference.csv',reference['csv_sha256']),
                        ('grid-faces.csv',reference['faces']['csv_sha256']),
                        ('grid-difference.png',reference['images']['sha256']['grid-difference.png'])]:
        copy_checked(direct/leaf,folder/leaf,digest)
    for leaf in ('pixels.csv','regions.csv'):
        copy_checked(match/leaf,folder/leaf,score['review_integral']['files'][leaf])
    copy_checked(sweep/'strip.csv',folder/'strip.csv',strip['csv'])
    with (folder/'regions.csv').open() as stream:
        rows=list(csv.DictReader(stream))
    require(len(rows)==90,'wrong metric count')
    table=[]
    for name,title in NAMES.items():
        cells=[f'<td>{100*summarize(rows,sky,name):.4f}%</td>' for sky in SKIES]
        table.append(f'<tr><th scope="row">{title}</th>{"".join(cells)}</tr>')
    template=(HERE/'review.html').read_text()
    require(template.count('@@TABLE@@')==template.count('@@DEVICE@@')==1,'bad report template')
    content=template.replace('@@TABLE@@','\n'.join(table)).replace('@@DEVICE@@',html.escape(study['host']['device']))
    (folder/'index.html').write_text(content)
    files={f.name:sha256(f) for f in sorted(folder.iterdir())}
    (folder/'review.md').write_text(review_form(study,files))
    files['review.md']=sha256(folder/'review.md')
    inputs=dict(build=study['package'],shader_manifest=study['programs_sha256'],sky_manifest=study['bake_manifest'],
                sources=report['source_reports'],host=study['host']['device'],renderer='Metal',
                status='Pending human review',files=files)
    (folder/'manifest.json').write_text(json.dumps(inputs,indent=2,sort_keys=True)+'\n')
    report['files']=dict(files,**{'manifest.json':sha256(folder/'manifest.json')})
    archive=dest/'material-review.zip'
    with zipfile.ZipFile(archive,'x') as bundle:
        for name in sorted(report['files']):
            bundle.writestr(zipfile.ZipInfo('material-review/'+name),(folder/name).read_bytes())
    with zipfile.ZipFile(archive) as bundle:
        require(bundle.testzip() is None and len(bundle.namelist())==len(report['files']),'bad bundle')
    report['bundle_sha256']=sha256(archive)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run')
    for dest in ('study','stills','integral','movies','strip','regions','grid'):
        p.add_argument('--'+dest,required=True)
    args=p.parse_args()
    src=[HERE/f for f in ('review_gallery.py','review.html','test_gallery.py','run_review.py',
                          'environment_probe.py','review_cases.py')]
    sys.exit(experiment(args.run,'M3-T10','ENV-04','reviewer.json',src,vars(args),assemble,level='E3'))
