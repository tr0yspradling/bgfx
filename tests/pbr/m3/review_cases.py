"""Frozen orthographic study. Geometry intervals are disjoint in output pixels."""
import re
import numpy as np
from bimg_host import require

SKIES=('studio','outdoor')
OBJECTS=[
    dict(name='paint',material=[.48,0,.58,.052,.026],box=[100,155,600,675]),
    dict(name='metal',material=[.08,1,.93,.56,.215],box=[695,155,1225,675]),
    dict(name='ceramic',material=[.85,0,.69,.745,.77],box=[1310,155,1830,675]),
    dict(name='chrome',material=[.06,1,1,1,1],box=[60,853,300,1100]),
    dict(name='matte',material=[1,0,.18,.18,.18],box=[365,853,605,1100])]
VIEWS={'direct':1,'diffuse':19,'specular':20,'environment':11,'normals':4,'base':5,
       'inputs':6,'prefilter':18,'irradiance':17,'horizon':8}


def poses(preview=False):
    rows=[]
    for sky in SKIES:
        base=dict(name=sky,sky=sky,angle=0,mode=0,labels=True,spheres=False,orbit=False,intensity=1,
                  light=[-.47,.67,.575],eye=[0,0,1],lux=[2.15]*3)
        rows.append(base)
        if preview:
            continue
        for i in range(1,10):
            rows.append(dict(base,name=f'{sky}-repeat-{i}'))
        for suffix,mode in VIEWS.items():
            rows.append(dict(base,name=f'{sky}-{suffix}',mode=mode))
        rows.extend([dict(base,name=sky+'-spheres',spheres=True),
                     dict(base,name=sky+'-plain',labels=False),
                     dict(base,name=sky+'-zero',intensity=0),
                     dict(base,name=sky+'-double',intensity=2,mode=11)])
        for angle in (90,180,270,360):
            rows.append(dict(base,name=f'{sky}-{angle}',angle=angle%360))
    return rows


def check_plan(rows,preview=False):
    expected=poses(preview)
    require(len(rows)==len(expected),'missing study pose')
    for row,want in zip(rows,expected):
        for key,value in want.items():
            if key in ('light','eye','lux'):
                match=np.shape(row[key])==(3,) and np.allclose(row[key],value,rtol=0,atol=1.e-7)
            else:
                match=row[key]==value
            require(match,f"{want['name']} changed {key}")


def check_sum(total,a,b):
    require(total.shape==a.shape==b.shape and total.shape[-1]==4,'incompatible layers')
    require(np.array_equal(total[...,3],a[...,3]) and np.array_equal(total[...,3],b[...,3]),
            'coverage changed')
    error=np.max(np.abs(total[...,:3]-(a[...,:3]+b[...,:3]))/np.maximum(.01,total[...,:3]))
    require(error<=2.e-5,f'isolated terms disagree {error}')
    return float(error)


def check_repeat(rows):
    require(len(rows)==10,'expected ten independent stills')
    for kind in ('display','hdr'):
        key=rows[0][kind]
        require(re.fullmatch('[0-9a-f]{64}',key) and all(row[kind]==key for row in rows),
                'unstable '+kind)


def check_sweep(data):
    require(data.shape==(1100,4),'wrong strip length')
    roughness=(np.arange(1100)+.5)/1100
    target=np.stack([np.ones(1100),roughness,np.maximum(.06,roughness)**2,np.ones(1100)],axis=-1)
    worst=np.max(np.abs(data-target),axis=0)
    require(np.all(worst<=[1.e-6,.001,.002,1.e-6]),'wrong roughness or metal channel '+str(worst))
    steps=np.diff(data[:,1])
    require(steps.min()>=0 and steps.max()<=.002,'roughness discontinuity')
    return dict(worst=worst.tolist(),max_step=float(steps.max()),distinct=int(np.unique(data[:,1]).size))


def box_masks(colors):
    masks={}
    for o in OBJECTS:
        x0,y0,x1,y1=o['box']
        mask=np.zeros(colors.shape[:2],bool)
        mask[y0:y1,x0:x1]=colors[y0:y1,x0:x1,3]==1
        require(mask.sum()>=.15*(x1-x0)*(y1-y0),o['name']+' silhouette too small')
        masks[o['name']]=mask
    return masks


def check_materials(colors,params,masks):
    require(np.array_equal(colors[:,:,3],params[:,:,3]),'material coverage diverged')
    coverage={}
    for o in OBJECTS:
        name=o['name']
        mask=masks[name]
        r,m,*rgb=o['material']
        require(np.max(abs(colors[mask]-[*rgb,1]))<2.e-6 and
                np.max(abs(params[mask]-[m,r,r*r,1]))<2.e-6,'material mismatch '+name)
        coverage[name]=int(mask.sum())
    return coverage


def inspect_panorama(display):
    stripe=display[44:104,770:1240,:3]
    require(stripe.shape==(60,470,3) and np.std(stripe.astype(float).mean(axis=2))>5,
            'missing or flat panorama')
    return float(stripe.std())


def check_horizon(diagnostics,normals):
    # Regular 2x2 resolve. The fixed camera and key rule out an opposing
    # half vector, so each corrected subsample contributes exactly 1/8.
    h,w=diagnostics.shape[:2]
    require(normals.shape==(h*2,w*2,4) and not diagnostics[:,:,0].any(),'invalid mesh or normal')
    coverage=normals[:,:,3].reshape(h,2,w,2).mean(axis=(1,3))
    require(np.array_equal(coverage,diagnostics[:,:,3]),'different diagnostic coverage')
    hit=normals[:,:,3]==1
    # The shader reports nonpositive raw N.V in red. A tiny positive
    # direction can round to exactly 0.5 when encoded as 0.5 + N.z/2.
    require(np.all(normals[:,:,2][hit]>=.5),'visible smooth normals still face away')
    counts=diagnostics[:,:,2]*8
    require(np.all((counts>=0)&(counts<=4*coverage)&(counts==np.rint(counts))) and counts.any(),
            'missing or invalid fallback count')
    return int(counts.sum())
