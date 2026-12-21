"""Publish and verify a deterministic, self-contained environment directory."""
import argparse
from array import array
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

# Ordered roles also define C++ binding order. The numeric format is glInternalFormat.
LAYOUT = {
    'source':   ('RGBA16F',0x881a,512,512,6,10,8),
    'diffuse':  ('RGBA16F',0x881a,32,32,6,1,8),
    'specular': ('RGBA16F',0x881a,256,256,6,7,8),
    'basis':    ('RGBA32F',0x8814,256,256,1,1,16),
    'compact':  ('R32F',0x822e,512,128,1,1,4),
}
VERSIONS = dict(schema=1,material=1,coordinates=1,diffuse=2,specular=2,basis=2,sampler=2,profile=1,compact=1)
ROUGHNESS = [.06+.94*j/6 for j in range(7)]
INDEX = 'environment.bin'
MANIFEST = 'bake-manifest.json'
MAGIC = b'PBRENV01'
LIMIT = 256*1024


def require(condition,reason):
    if not condition:
        raise ValueError(reason)


def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf8')


def decode(raw):
    def unique(pairs):
        obj=dict(pairs)
        require(len(obj)==len(pairs),'duplicate field')
        return obj
    obj=json.loads(raw.decode('utf8'),object_pairs_hook=unique)
    canonical(obj)  # Includes the finite-number check for both named and overflowing values.
    return obj


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def key(inputs):
    return digest(canonical(inputs))


def valid_hash(value):
    return isinstance(value,str) and re.fullmatch('[a-f0-9]{64}',value) is not None


def read(path,limit,exact=False):
    require(path.resolve()==path.absolute() and path.is_file(),'expected regular file '+str(path))
    size=path.stat().st_size
    require(0<size<=limit and (not exact or size==limit),'wrong file size '+str(path))
    with path.open('rb') as stream:
        raw=stream.read(size+1)
    require(len(raw)==size,'changed file '+str(path))
    return raw


def tool_identity(tool):
    record=decode(read(tool.with_suffix('.json'),LIMIT))
    binary=digest(read(tool,128*1024**2))
    require(record['sha256']==binary,'native baker receipt mismatch')
    config=record['config']
    # Preserve the content identity. Absolute paths, build dates, job count and
    # the spelling of user-provided paths do not describe a numerical convention.
    return dict(native_sha256=binary,recipe_sha256=key(config),checkout=config['checkout'],
                package_writer_sha256=digest(Path(__file__).read_bytes()),
                compiler=config['recipe'],pins=config['libraries']['pins'],
                linked=config['libraries']['artifacts'])


def light_values(src):
    light=src['light']
    if light is None:
        return [0.]*7
    axis=light[:3]
    squared=sum(x*x for x in axis)
    require(sys.float_info.min<=squared<=sys.float_info.max,'degenerate light direction')
    require(4096<=light[3]<=65536,'invalid compact sharpness')
    peak=[x*src['scale'] for x in light[4:]]
    require(min(peak)>=0 and 0<max(peak)<=65504,'invalid compact peak')
    for original,value in zip(light[4:],peak):
        require(original==0 or value>2.**-150,'lost compact channel')
    return [*(x/math.sqrt(squared) for x in axis),light[3],*peak]


def source(sha256,width,height,*,author,license,units,color_space,scale,light,generator):
    require(valid_hash(sha256),'invalid source digest')
    require(type(width)==type(height)==int and width==2*height and 1<=height<=2048,'invalid dimensions')
    for text in (author,license,units):
        require(type(text)==str and text.strip() and len(text)<=1024,'missing or too long attribution or units')
    require(color_space=='linear-srgb','expected linear-srgb D65')
    require(type(scale) in (float,int) and 0<scale<=sys.float_info.max,'invalid scale')
    if light is not None:
        require(type(light)==list and len(light)==7
                and all(type(x) in (float,int) and abs(x)<=sys.float_info.max for x in light),
                'invalid light declaration')
        light=list(map(float,light))
    require(generator is None or type(generator)==dict and len(canonical(generator))<=LIMIT//2,
            'invalid generator parameters')
    src=dict(sha256=sha256,width=width,height=height,author=author,license=license,units=units,
             color_space=color_space,scale=float(scale),light=light,generator=generator)
    light_values(src)
    return src


def recipe(src):
    return dict(versions=VERSIONS,roughness=ROUGHNESS,transfer='linear',alpha='opaque',
                axes=['+X','-X','+Y','-Y','+Z','-Z'],center='+Z',up='+Y',origin='top-left',
                mapping='atan2(x,z),acos(y),pixel centers',precision='f32 input, f64 sums, round nearest even',
                source='residual, solid angle mips',seed=0,alpha_ggx='r^2',
                diffuse=dict(quantity='irradiance/pi',method='solid angle, 16x16 moments',
                             input='full',edge=512 if src['light'] is None else 1024),
                specular=dict(sequence='Hammersley v1, two midpoint shifts',frame='Y unless abs(n.y)>=.9 then Z',
                              samples=[min(131072,1024*4**j) for j in range(7)],normalization='sum(N.L)'),
                compact=dict(model='exp(k*(dot(S,L)-1))',rings=192,cutoff=9,arc_samples=32,
                             axes='sqrt(chord/2), log(r/.06)/log(1/.06)'),
                basis=dict(channels=['A','B','mean A','mean B'],samples=32768,
                           sequence='Hammersley v2, squared cap height, midpoint half azimuth',
                           axes='sqrt(N.V), (r-.06)/.94',cosine_intervals=8),
                formats={name:description(layout) for name,layout in LAYOUT.items()})


def description(layout):
    fmt,_,w,h,faces,mips,stride=layout
    levels=[(w>>i)*(h>>i)*stride for i in range(mips)]
    return dict(format=fmt,width=w,height=h,faces=faces,mips=mips,face_bytes=levels,
                bytes=64+4*mips+faces*sum(levels))


def f32(value):
    return struct.unpack('<f',struct.pack('<f',value))[0]


def check_basis(raw):
    # Integrate each piecewise linear row against 4*x^3. Check both
    # average channels separately, including after a descriptor is resealed.
    mean=None
    for i,(a,b,c,d) in enumerate(struct.iter_unpack('<4f',raw)):
        if i%256==0:
            mean=(c,d)
            mean_a=mean_b=0.
        else:
            j=i%256-1
            weight=((j+1)**4-j**4)/255**4
            right=(2*j**3+4*j**2+3*j+.8)/255**4
            mean_a+=(weight-right)*last_a+right*a
            mean_b+=(weight-right)*last_b+right*b
            if j==254:
                require(abs(mean_a-c)<1.e-7 and abs(mean_b-d)<1.e-7,'wrong cosine averages')
        last_a,last_b=a,b
        # The shader and C++ validator add the packed values at binary32
        # precision. The cosine-weighted mean must retain a positive deficit.
        require(0<=a<=1 and 0<=b<=1 and f32(a+b)<=1 and 0<=c<=1 and 0<=d<=1
                and 0<f32(c+d)<1 and (c,d)==mean,'invalid reflectance or row averages')
        if i==0:
            require(b>f32(.9),'wrong Fresnel channel')
        if i==255:
            require(a>f32(.999),'wrong directional channel')
    require(abs(f32(f32(a+b)-f32(.30685282)))<=f32(.0005),'wrong unit-roughness limit')


def validate_payload(name,raw,compact):
    layout=LAYOUT[name]
    fmt,internal,w,h,faces,mips,stride=layout
    shape=description(layout)
    channels=0x1903 if fmt=='R32F' else 0x1908
    kind,size=(0x140b,2) if faces==6 else (0x1406,4)
    header=struct.pack('<12s13I',b'\xabKTX 11\xbb\r\n\x1a\n',0x04030201,kind,size,channels,internal,
                       channels,w,h,0,0,faces,mips,0)
    require(len(raw)==shape['bytes'] and raw.startswith(header),'invalid KTX header or length '+name)
    pos=64
    for length in shape['face_bytes']:
        require(struct.unpack_from('<I',raw,pos)[0]==length,'wrong mip length '+name)
        values=memoryview(raw)[pos+4:pos+4+length*faces]
        if faces==6:
            words=array('H')
            words.frombytes(values)
            if sys.byteorder!='little':
                words.byteswap()
            require(max(words)<0x7c00 or all(x<0x7c00 or x==0x8000 for x in words),
                    'nonfinite or negative radiance')
            require(words[3::4].count(0x3c00)==len(words)//4,'nonopaque radiance')
        elif name=='basis':
            check_basis(values)
        else:
            profile=[x for (x,) in struct.iter_unpack('<f',values)]
            require(all(0<=x<=1 for x in profile) and (max(profile)>0)==compact,'invalid compact profile')
        pos+=4+length*faces
    return dict(file=name+'.ktx',**shape,sha256=digest(raw))


def make_index(inputs,descriptors):
    header=struct.pack('<8s10I32s14f',MAGIC,*VERSIONS.values(),len(LAYOUT),bytes.fromhex(key(inputs)),
                       *ROUGHNESS,*light_values(inputs['source']))
    rows=[]
    for i,(name,layout) in enumerate(LAYOUT.items(),1):
        _,internal,w,h,faces,mips,_=layout
        row=descriptors[name]
        rows.append(struct.pack('<7I32s',i,internal,w,h,faces,mips,row['bytes'],bytes.fromhex(row['sha256'])))
    return header+b''.join(rows)


def catalogue(inputs,descriptors):
    binary=make_index(inputs,descriptors)
    manifest=dict(inputs=inputs,key=key(inputs),payloads=descriptors,
                  index=dict(file=INDEX,bytes=len(binary),sha256=digest(binary)))
    return binary,manifest


def read_payloads(root,compact):
    return {name:validate_payload(name,read(root/(name+'.ktx'),description(layout)['bytes'],True),compact)
            for name,layout in LAYOUT.items()}


def verify(root,expected_key,index_sha256):
    """The expected identity comes from the bake receipt maintained by the caller."""
    raw=read(root/MANIFEST,LIMIT)
    doc=decode(raw)
    require(valid_hash(expected_key) and valid_hash(index_sha256),'missing expected identity')
    require(isinstance(doc,dict) and doc.get('key')==expected_key and key(doc.get('inputs'))==expected_key,
            'stale bake key')
    inputs=doc['inputs']
    src=inputs['source']
    require(canonical(source(**src))==canonical(src) and canonical(recipe(src))==canonical(inputs['recipe']),
            'incompatible recipe or source metadata')
    rows=doc.get('payloads')
    require(isinstance(rows,dict) and set(rows)==set(LAYOUT),'wrong payload roles')
    for name,layout in LAYOUT.items():
        require(isinstance(rows[name],dict),'malformed descriptor')
        sha=rows[name].get('sha256')
        require(valid_hash(sha) and canonical(rows[name])==canonical(
            dict(file=name+'.ktx',**description(layout),sha256=sha)),'invalid descriptor '+name)
    binary,wanted=catalogue(inputs,rows)
    require(canonical(wanted)==raw and digest(binary)==index_sha256,
            'unexpected index, metadata or payload digest')
    require(read(root/INDEX,len(binary),True)==binary,'changed index')
    require(rows==read_payloads(root,src['light'] is not None),'changed payload')
    return wanted


def invoke(tool,*args):
    return subprocess.run([tool,*args],check=True,text=True,stdout=subprocess.PIPE).stdout.strip()


def publish(path,out,tool,workers,**args):
    require(type(workers)==int and 1<=workers<=64,'expected 1..64 workers')
    require(out.parent.resolve()==out.parent.absolute() and not out.exists() and not out.is_symlink(),
            'expected a new output directory under a real directory')
    original=read(path,129*1024**2)
    fingerprint=digest(original)
    source(fingerprint,2,1,**args)  # Validate declarations before executing either stage.
    identity=tool_identity(tool)
    with TemporaryDirectory(prefix='.environment-',dir=out.parent) as td:
        scratch=Path(td)
        # The native stage decodes precisely what was hashed, even if the original is edited.
        snapshot=scratch/'input'
        snapshot.write_bytes(original)
        target=scratch/'publish'
        target.mkdir()
        width,height=map(int,invoke(tool,'--sky',snapshot,target,args['color_space'],str(float(args['scale'])),
                                    str(workers),*map(str,args['light'] or [])).split())
        src=source(fingerprint,width,height,**args)
        invoke(tool,'--basis',target/'basis.ktx',str(workers))
        require(tool_identity(tool)==identity,'baker changed during generation')
        inputs=dict(source=src,recipe=recipe(src),tool=identity)
        descriptors=read_payloads(target,src['light'] is not None)
        binary,manifest=catalogue(inputs,descriptors)
        (target/INDEX).write_bytes(binary)
        require(read(target/INDEX,len(binary),True)==binary,'failed index readback')
        (target/MANIFEST).write_bytes(canonical(manifest))
        verify(target,manifest['key'],manifest['index']['sha256'])
        require(not out.exists() and not out.is_symlink(),'output already published')
        target.rename(out)
    return manifest


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for flag in ('tool','input','output'):
        parser.add_argument('--'+flag,required=True,type=Path)
    for flag in ('author','license','units','color-space'):
        parser.add_argument('--'+flag,required=True)
    parser.add_argument('--scale',required=True,type=float)
    parser.add_argument('--workers',default=8,type=int)
    parser.add_argument('--light',type=float,nargs=7,metavar=('AX','AY','AZ','K','R','G','B'))
    parser.add_argument('--generator',type=Path,help='JSON object with procedural source parameters')
    params=vars(parser.parse_args())
    if params['generator']:
        params['generator']=decode(read(params['generator'],LIMIT//2))
    result=publish(params.pop('input'),params.pop('output'),**params)
    print(json.dumps(dict(key=result['key'],index_sha256=result['index']['sha256'])))
