"""Spot-check yaw-zero review pixels against the full continuous field and orthographic +Z view."""
import csv
from pathlib import Path
import numpy as np

from bimg_host import require, sha256
from experiment import build, run_command
from images import metrics, read_exr
from integral_cases import COUNTS, SEEDS, limits, panels, read_samples, refine
from reference_sky import serialize, line
from rotation_cases import unit
from skies import fields

HERE=Path('tests/pbr/m3')
REF=Path('tests/pbr/reference')
SOURCES=[HERE/name for name in ('review_integral.py','test_review_integral.py','bimg_host.py',
                                'integral_cases.py','rotation_cases.py','reference_sky.py',
                                'skies.py','sky_cases.py')]
SOURCES+=['tests/pbr/m2/images.py',*[REF/name for name in ('sky_integral.cpp','sky_single.h',
                                                         'sky_wide.h','quadrature.h','brdf.h','sky.h')]]
VIEW=np.array([0.,0.,1.])
LIGHTS={'studio':panels(-53,.31),'outdoor':unit([.58,.38,.72])}
COUNT=20


def select(data,box):
    """Four closest pixels per key half-vector then four azimuths on each of three rings."""
    x0,y0,x1,y1=box
    h,w=data.shape[:2]
    require(0<=x0<x1<=w//2 and 0<=y0<y1<=h//2,'invalid output box')
    tile=data[2*y0:2*y1,2*x0:2*x1]
    a=tile[:,:,3]
    require(((a==0)|(a==1)).all(),'invalid normal coverage')
    mask=((a==1)&(tile[:,:,2]>=.575)).reshape(y1-y0,2,x1-x0,2).all(axis=(1,3))
    y,x=np.nonzero(mask)
    require(len(x)>=COUNT,'insufficient full coverage')
    raw=np.stack([tile[y*2+j,x*2+i,:3] for j in range(2) for i in range(2)],axis=1)
    normals=raw.astype(float)*2-1
    require(np.all(abs(np.linalg.norm(normals,axis=2)-1)<1.e-4),'invalid raster normal')
    normals=unit(normals)
    centers=unit(normals.mean(axis=1))
    ids=[]

    def take(scores,n):
        scores[ids]=-np.inf
        ids.extend(np.argsort(-scores,kind='stable')[:n].tolist())

    for direction in LIGHTS.values():
        take((normals@unit(direction+VIEW)).max(axis=1),4)
    for z,offset in ((.95,0),(.64,30),(.21,60)):
        for deg in range(offset,360,90):
            phi=np.deg2rad(deg)
            r=np.sqrt(1-z*z)
            take(centers@[r*np.cos(phi),r*np.sin(phi),z],1)
    return np.column_stack((x[ids]+x0,y[ids]+y0)),normals[ids]


def response(raw,material):
    """Apply the authored endpoint mix per subsample before averaging spatially."""
    _,metal,*rgb=material
    base=np.array(rgb)
    a,b=raw[...,:3],raw[...,3:6]
    diffuse,multiple=raw[...,9:12],raw[...,12:15]
    va,vb=raw[...,15:16],raw[...,16:17]
    mean=raw[...,17:].sum(axis=-1,keepdims=True)
    loss=1-va-vb

    def endpoint(f0,color):
        average=(20*f0+1)/21
        bounce=loss*average**2*mean/(1-average+average*mean)
        return f0*a+b+multiple*bounce+diffuse*color*(1-f0*va-vb-bounce)

    result=(1-metal)*endpoint(.04,base)+metal*endpoint(base,0)
    return result.reshape(len(raw),COUNT,4,3).mean(axis=2)


def measure(sky,name,xy,actual,expected):
    rows=[]
    start=list(LIGHTS).index(sky)*4
    bright=np.arange(start,start+4)
    all_ids=np.arange(COUNT)
    for group,ids in [('full',all_ids),('bright',bright),('other',np.setdiff1d(all_ids,bright))]:
        result=metrics(actual[None,ids],expected[None,ids])
        for channel,values in result.items():
            values['xy']=xy[ids[values['xy'][0]]].tolist()
            rows.append(dict(sky=sky,object=name,group=group,channel=channel,
                             passed=values['nrms']<=limits[sky],limit=limits[sky],**values))
    return rows


def table(path,rows):
    with path.open('x') as stream:
        writer=csv.DictWriter(stream,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def compare(dest:Path,report:dict,normals:Path,sources:dict,objects:list):
    require(len(objects)==5 and len({obj['name'] for obj in objects})==5
            and sources.keys()==limits.keys(),'incomplete review')
    require(normals.stat().st_size==2560*3840*16,'wrong normal length')
    raster=np.memmap(normals,mode='r',dtype='<f4',shape=(2560,3840,4))
    info=report['review_integral']=dict(seeds=SEEDS,samples=COUNTS,objects=objects,
        normals_sha256=sha256(normals),pixels_per_object=COUNT,subsamples=4,skies={})
    selected=[]
    directions=[]
    for obj in objects:
        material=obj['material']
        require(np.shape(material)==(5,) and all(0<=v<=1 for v in material),'invalid material')
        xy,n=select(raster,obj['box'])
        selected.append(xy)
        for normal in n.reshape(-1,3):
            directions.append(line([len(directions),max(.06,material[0]),*normal,*VIEW]))
    require(len(np.unique(np.vstack(selected),axis=0))==COUNT*len(objects),'duplicate pixel')
    path=dest/'directions'
    path.write_text(''.join(directions))
    oracle=build(dest,report,'review-oracle',[REF/'sky_integral.cpp'])
    pixels=[]
    rows=[]
    for sky,limit in limits.items():
        field=dest/(sky+'.field')
        field.write_text(serialize(fields()[sky]))
        job='review-'+sky
        text=run_command(dest,report,job,[oracle,field,path,'10'],timeout=3600)
        raw=read_samples(text,len(directions))
        image=read_exr(sources[sky])
        require(image.shape==(1280,1920,4),'wrong image dimensions')
        rec=info['skies'][sky]=dict(exr_sha256=sha256(sources[sky]),convergence={})
        for i,(obj,xy) in enumerate(zip(objects,selected)):
            name=obj['name']
            chunk=raw[:,i*COUNT*4:(i+1)*COUNT*4]
            resolved=response(chunk,obj['material'])
            rec['convergence'][name]=dict(raw=refine(chunk,limit),resolved=refine(resolved,limit))
            expected=resolved[2:].mean(axis=0)
            rgba=image[xy[:,1],xy[:,0]]
            require((rgba[:,3]==1).all() and (rgba[:,:3]>=0).all(),'missing or negative pixels')
            rows.extend(measure(sky,name,xy,rgba[:,:3],expected))
            for index,((x,y),obs,ref) in enumerate(zip(xy,rgba,expected)):
                pixels.append(dict(sky=sky,object=name,x=x,y=y,first_direction=(i*COUNT+index)*4,
                                   gpu_r=obs[0],gpu_g=obs[1],gpu_b=obs[2],
                                   cpu_r=ref[0],cpu_g=ref[1],cpu_b=ref[2]))
        subset=[row for row in rows if row['sky']==sky]
        rec.update(count=len(subset),failures=sum(not row['passed'] for row in subset),
                   worst=max(subset,key=lambda row:row['nrms']))
    table(dest/'pixels.csv',pixels)
    table(dest/'regions.csv',rows)
    info['files']={p.name:sha256(p) for p in sorted(dest.iterdir()) if p.is_file()}
    require(all(row['passed'] for row in rows),'review integral outside regional budget')
