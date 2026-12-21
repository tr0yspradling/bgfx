"""Frozen reflection-space crops. Every pixel is a distinct pair of surface and view directions."""
from dataclasses import dataclass
from io import StringIO
import math
import numpy as np
from reference_sky import line
from rotation_cases import turn,unit

limits={'studio':.05,'outdoor':.10}
MATERIALS={
    'chrome':[.06,1,1,1,1],
    'polish':[.08,1,.93,.56,.215],
    'paint':[.48,0,.58,.052,.026],
    'ceramic':[.85,0,.69,.745,.77],
    'matte':[.55,0,.18,.18,.18],
    'alloy':[.27,.48,.36,.54,.62],
    'rough':[.85,1,.87,.55,.18],
}
MODES={'sky':11,'diffuse':12,'single':13,'multiple':14,'specular':15,'irradiance':17}
WIDTH=9
AREA=WIDTH*WIDTH
X,Y=np.meshgrid(np.linspace(-1,1,WIDTH),np.linspace(1,-1,WIDTH))
SEEDS=[719531,2599781,5061397,3227117]
COUNTS=[262144,524288,1048576,1048576]


@dataclass
class Patch:
    name:str
    material:str
    view:np.ndarray
    normals:np.ndarray
    rotation:tuple
    key:np.ndarray


def tangent(d):
    x=unit(np.cross([0,1,0],d))
    return x,np.cross(d,x)


def grid(d,dx,dy):
    return unit(d+X.reshape(-1,1)*dx+Y.reshape(-1,1)*dy)


def panels(azimuth,y):
    phi=math.radians(azimuth)
    h=math.sqrt(1-y*y)
    return np.array([h*math.sin(phi),y,h*math.cos(phi)])


def patches(sky):
    if sky not in limits:
        raise ValueError('unknown integration field')
    outside=sky=='outdoor'
    key=unit([.58,.38,.72]) if outside else panels(-53,.31)
    crops=[]
    def add(group,materials,v,n,rotation=('y',0)):
        m=turn(*rotation)[0]
        for mat in materials:
            crops.append(Patch(group+'-'+mat,mat,m@v,n@m.T,rotation,key))

    def mirror(label,mats,center,mu,dx,dy,rotation=('y',0)):
        x,y=tangent(center)
        n=mu*center+math.sqrt(1-mu*mu)*x
        v=unit(2*mu*n-center)
        # Each normal reflects exactly one of the rays in the patch.
        add(label,mats,v,unit(grid(center,x*dx,y*dy)+v),rotation)

    mirror('sun' if outside else 'key',['chrome','polish','paint','ceramic'],key,.84,
           .038 if outside else .218,.038 if outside else .32)
    mirror('glancing',['polish','alloy','rough'],key,.19,.048,.054,('xyz',37))
    mirror('edge',['chrome','alloy'],unit([1,.27,1]),.48,.101,.108,('y',90))
    mirror('corner',['polish','paint'],unit([-1,1,-1]),.57,.16,.095)
    # Cross the key's geometric terminator with a visible surface.
    tx,ty=tangent(key)
    add('terminator',['paint','alloy','matte','rough'],unit(tx+key*.21),grid(tx,key*.17,ty*.12),('y',-90))
    # Stretch a patch down to N.V=.018 beside a bright structured reflection.
    target=key if outside else panels(55,.24)
    side,up=tangent(target)
    nv=.098
    middle=nv*target+math.sqrt(1-nv*nv)*side
    v=unit(2*nv*middle-target)
    n=grid(middle,.08*unit(v-middle*nv),.087*up)
    add('grazing',['chrome','polish','alloy','paint','rough'],v,n)
    other=panels(17,.1) if outside else panels(47,.24)
    mirror('horizon' if outside else 'window',['polish','paint','ceramic'],other,.47,.14,.17,('z',90))
    return crops


def select(patch):
    masks={'full':np.ones((WIDTH,WIDTH),dtype=bool)}
    if patch.name.startswith(('sun-','glancing-','key-','window-')):
        masks['core']=(abs(X)<=.25)&(abs(Y)<=.25)
        masks['shoulder']=~masks['core']
    if patch.name.startswith('terminator-'):
        masks['lit']=X>0
        masks['shade']=X<0
        masks['tangent']=X==0
    if patch.name.startswith('grazing-'):
        masks['rim']=X<-.5
    if patch.name.startswith(('edge-','corner-')):
        masks['seam']=X==0
    return masks


def sky_inputs(patch):
    matrix=turn(*patch.rotation)[0]
    return patch.normals@matrix,patch.view@matrix


def emit(items):
    rows=[]
    for patch in items:
        normals,v=sky_inputs(patch)
        for n in normals:
            rows.append(line([len(rows),MATERIALS[patch.material][0],*n,*v]))
    return ''.join(rows)


def read_samples(raw,count):
    if not raw.strip():
        raise ValueError('empty integral record')
    data=np.loadtxt(StringIO(raw),ndmin=2)
    if data.shape!=(4*count,23) or not np.isfinite(data).all():
        raise ValueError('bad integral record')
    rows=data.reshape(count,4,23)
    if not (np.array_equal(rows[:,:,0],np.arange(count)[:,None]*np.ones(4))
            and np.all(rows[:,:,1]==np.arange(4)) and np.all(rows[:,:,2]==COUNTS)
            and np.all(rows[:,:,3]==SEEDS) and np.min(rows[:,:,4:])>=0
            and np.all(rows[:,:,19:21].sum(axis=-1)<=1)
            and np.all(rows[:,:,21:].sum(axis=-1)<1)):
        raise ValueError('invalid refinement or energy')
    return rows[:,:,4:].transpose(1,0,2)


def terms(samples,material,filtered=None,irradiance=None):
    """Apply material and outgoing weights to independently integrated incident terms."""
    _,m,*rgb=MATERIALS[material]
    base=np.array(rgb)
    a,b=samples[...,0:3],samples[...,3:6]
    incident=samples[...,6:9]
    diffuse=samples[...,9:12]
    multiple=samples[...,12:15]
    va,vb=samples[...,15:16],samples[...,16:17]
    mean=samples[...,17:19].sum(axis=-1,keepdims=True)
    if filtered is not None:
        a,b=filtered*va,filtered*vb
        diffuse=multiple=incident=irradiance

    def k(f0):
        avg=(1+20*f0)/21
        return avg*avg*mean/(1-avg+avg*mean)
    loss=1-va-vb
    kd=k(.04)
    d=diffuse*(1-m)*base*(1-.04*va-vb-kd*loss)
    s=a*((1-m)*.04+m*base)+b
    ms=multiple*loss*((1-m)*kd+m*k(base))
    return dict(sky=d+s+ms,diffuse=d,single=s,multiple=ms,specular=s+ms,irradiance=incident)


def refine(values,limit):
    err=np.abs(np.diff(values,axis=0))/np.maximum(abs(values[1:]),.01)
    peaks=err.reshape(3,-1).max(axis=1)
    if not np.isfinite(values).all() or values.min()<0 or not (peaks<limit/4).all():
        raise ValueError(f'unresolved {peaks} at {np.unravel_index(err.argmax(),err.shape)}')
    return peaks.tolist()
