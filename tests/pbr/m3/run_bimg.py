"""M3-T02. Measure host support, recording every unsuitable stage and replacement decision."""
import argparse
import csv
from pathlib import Path
import sys

from bimg_host import libraries
import bimg_decode
import bimg_filter
import bimg_ktx
from experiment import BGFX,experiment,require,run_command,sha256
from run_skies import checked,SOURCES as SKY_SOURCES

ROOT=Path('tests/pbr/m3')
SOURCES=[ROOT/n for n in ('run_bimg.py','bimg_host.py','test_bimg_decode.py','bimg_decode.cpp',
                          'bimg_decode.py','bimg_filter.cpp','bimg_filter.py','test_bimg_filter.py',
                          'bimg_ktx.cpp','bimg_ktx.py','test_bimg_ktx.py')]+SKY_SOURCES
HEADER='stage level samples maximum relative limit status note'.split()


def collect(dest,report):
    sky,_=checked(report['request']['reference'])
    report['input_manifest']=sha256(sky.parent/'skies.json')
    libs=libraries(report)
    report['bimg_sources']={name:sha256(BGFX.parent/'bimg'/name) for name in
        ['src/image.cpp','src/image_decode.cpp','src/image_cubemap_filter.cpp',
         'src/config.h','3rdparty/stb/stb_image.h','include/bimg/bimg.h','include/bimg/decode.h']}
    rows=[]
    for name,probe in [('decode',bimg_decode),('filter',bimg_filter),('ktx',bimg_ktx)]:
        run_command(dest,report,'cases-'+name,[sys.executable,'-B',ROOT/('test_bimg_'+name+'.py'),'-v'])
        rows.extend(probe.audit(dest,report,libs))
    path=dest/'bimg-audit.csv'
    with path.open('x',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=HEADER)
        writer.writeheader()
        writer.writerows(rows)
    report['csv_sha256']=sha256(path)
    report['observations']=len(rows)
    report['failed_suitability']=[[r['stage'],r['level']] for r in rows if r['status']=='fail']
    require(len({(r['stage'],r['level']) for r in rows})==len(rows)==52,'row count or duplicate')
    # A completed audit is distinct from meeting the production criteria.
    # Require both positive evidence for the paths selected and reproductions
    # of limitations at this pin. A different profile needs a fresh decision.
    rejected={('hdr-export-1',0),('hdr-export-2',0),('gradient',0),('wrap',0)}
    rejected.update(('ggx-bright',i) for i in range(1,7))
    rejected.update(('ktx-'+k+'-header',0) for k in ['diffuse','specular','lut'])
    require({tuple(row) for row in report['failed_suitability']}==rejected,'unexpected bimg behavior')
    for case in ['diffuse','specular','lut']:
        require(report['bimg_ktx'][case]['mismatches']==['type','type_size','format'],
                'different KTX header or payload')
    report['decision']=dict(decode='bimg RGBA32F EXR with explicit primaries and validity checks',
             rgbe='input decode only, midpoint levels, lossy output exceeds error bound',
             conversion='implement centered, periodic sampling',filter='implement deterministic linear GGX',
             container='write typed KTX1, check all bounds, independently verify Metal levels and faces')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('run_id')
    ap.add_argument('--reference',required=True)
    args=ap.parse_args()
    return experiment(args.run_id,'M3-T02','ENV-02','audit.json',SOURCES,
        dict(reference=args.reference,scope='pinned host decode, encode, conversion and filter',
             status='CSV statuses are suitability. Overall status describes audit completeness.',
             metric='max component |actual-reference| / max(|reference|,0.01) or exact field flags'),
        collect)


if __name__=='__main__':
    sys.exit(main())
