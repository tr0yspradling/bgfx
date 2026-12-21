"""Link the accepted native bimg and bx libraries without a rendering context."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'m2'))
from experiment import BGFX,read_json,require,sha256

FLAGS=['-DBX_CONFIG_DEBUG=0','-I../bx/include/compat/osx','-I../bx/include','-I../bimg/include']
PINS=dict(bx='dd48339d99bc5e5e54e16747779c909c8c95bb61',
          bimg='8ac8ecf85671fb4923bf8e4ca53c1af38563298a',
          bgfx='480b30456b652d39d5bff0e2cdba07755f3bb910')

def libraries(report):
    prefix=BGFX/'.build/m0/mac01'
    matrix=prefix/'evidence/M0/build-matrix.json'
    original=read_json(matrix.read_text())
    row=original['rows']['ref']
    require(original['pins']==PINS and row['status']=='pass' and row['mode']=='Release',
            'wrong upstream host build')
    libs=[]
    artifacts={}
    for stem in ['bimg_decode','bimg','bx']:
        file=prefix/'ref/bgfx/.build/osx-arm64/bin'/('lib'+stem+'Release.a')
        attrs=row['artifacts'][file.name]
        require(file.resolve()==file and attrs['arch']=='arm64' and attrs['bytes']==file.stat().st_size
                and attrs['sha256']==sha256(file),'unverified host library '+stem)
        artifacts[file.name]=attrs
        libs.append(file)
    report['host_libs']=dict(pins=PINS,matrix_sha256=sha256(matrix),route='ref',
                             artifacts=artifacts,link='ordinary')
    return libs+['-framework','Foundation']
