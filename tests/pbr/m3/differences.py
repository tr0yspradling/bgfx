"""ENV-03. Certify the CPU quadrature and compare independent regions before tone mapping."""
import numpy as np
from bimg_host import require
from images import metrics
from integral_cases import AREA,WIDTH,MODES,MATERIALS,refine,select,terms
from rotation_cases import turn

PLAN={**MODES,'filter':18,'basis':7,'diagnostics':8}


def certify(patch,primary,secondary,limit):
    """Check both changes of resolution, the replicate, and the incoming-direction integral."""
    require(primary.shape==(4,AREA,19) and secondary.shape==(3,AREA,12),'incomplete CPU patch')
    history={'primary':refine(primary,limit)}
    for label,values in terms(primary,patch.material).items():
        history[label]=refine(values,limit)
    a=primary[2:].mean(axis=0)
    require(np.isfinite(secondary).all() and secondary.min()>=0,'invalid second method')
    change=abs(np.diff(secondary,axis=0))/np.maximum(abs(secondary[1:]),.01)
    history['incident']=change.max(axis=(1,2)).tolist()
    # The two independent calculations share A, B and cosine irradiance.
    error=abs(secondary[-1,:,:9]-a[:,:9])/np.maximum(abs(a[:,:9]),.01)
    history['cross']=[float(error.max())]
    require(max(*history['incident'],*history['cross'])<limit/4,
            f'insufficient light-space convergence for {patch.name} {history}')
    return a,secondary[-1,:,9:12],history


def measure_region(patch,term,actual,expected,limit):
    require(all(v.shape==(AREA,3) and np.isfinite(v).all() and v.min()>=0 for v in (actual,expected)),
            'invalid comparison pixels')
    rows=[]
    for name,mask in select(patch).items():
        result=metrics(actual.reshape(WIDTH,WIDTH,3),expected.reshape(WIDTH,WIDTH,3),mask)
        for channel,info in result.items():
            rows.append(dict(patch=patch.name,term=term,mask=name,channel=channel,
                             limit=limit,passed=info['nrms']<=limit,**info))
    return rows


def group(items):
    groups={}
    for p in items:
        groups.setdefault(p.name.rsplit('-',1)[0],[]).append(p)
    return groups


def slabs(sky,items):
    normals,frames,mapping=[],[],{}
    for subset in group(items).values():
        p=subset[0]
        for r in subset:
            require(np.array_equal(p.normals,r.normals) and np.array_equal(p.view,r.view)
                    and r.rotation==p.rotation and r.name not in mapping,'incompatible patch grouping')
            mapping[r.name]=len(normals),list(MATERIALS).index(r.material),len(frames)
        normals.extend(p.normals)
        for mode in PLAN.values():
            frames.append(dict(sky=sky,mode=mode,rotation=turn(*p.rotation)[1],intensity=1.,
                            view=p.view.tolist(),light=[.3,.44,.88],lux=[1.,1.,1.],scale=1.,compensated=True))
    return np.array(normals),frames,mapping


def extract(colors,mapping,p):
    x,y,f=mapping[p.name]
    values={}
    for i,name in enumerate(PLAN):
        rgba=colors[f+i,y,x:x+AREA,:].astype(float)
        if name=='basis':
            values[name]=rgba
        else:
            require((rgba[:,3]==1).all() and (rgba[:,:3]>=0).all(),'missing or negative shading')
            values[name]=rgba[:,:3]
    require(not values['diagnostics'][:,0].any(),'invalid direction')
    for whole,a,b in [('sky','diffuse','specular'),('specular','single','multiple')]:
        require(np.allclose(values[whole],values[a]+values[b],atol=1e-7,rtol=1e-5),'lighting isolation')
    return values
