"""Prespecified all-texel and independent sparse ENV-03 measurements."""
import numpy as np

SAMPLES=6144
# On each face four corners, four edges, four interior and four center probes.
POINTS=[(0,0),(0,31),(31,0),(31,31),(0,15),(15,31),(31,16),(16,0),
        (8,8),(23,23),(8,23),(23,8),(15,15),(16,15),(16,16),(15,16)]
IDS=np.array([f*32*32+y*32+x for f in range(6) for y,x in POINTS])
LIMIT=.01
PEAK=.02


def directions():
    s,t=np.meshgrid(np.arange(32)/16-31/32,np.arange(32)/16-31/32)
    f=np.ones_like(s)
    data=np.stack([(f,-t,-s),(-f,-t,s),(s,f,t),(s,-f,-t),(s,-t,f),(-s,-t,-f)],axis=-1)
    # Index in face-major texel order.
    d=np.moveaxis(data,-1,0).transpose(0,2,3,1).reshape(-1,3)
    return d/np.linalg.norm(d,axis=1)[:,None]


def analytical(name):
    if name=='white':
        return np.ones((SAMPLES,3))
    if name=='color':
        return np.broadcast_to([.125,.5,2.],(SAMPLES,3))
    if name=='gradient':
        return .5+.3*directions()
    raise ValueError('no closed form')


def stats(expected,actual):
    a,b=np.asarray(expected,float),np.asarray(actual,float)
    if a.shape!=b.shape or len(a.shape)!=2 or a.shape[1]!=3 or not len(a):
        raise ValueError('RGB extent')
    if not np.isfinite(a).all() or not np.isfinite(b).all() or min(a.min(),b.min())<0:
        raise ValueError('invalid radiance')
    delta=b-a
    relative=np.abs(delta)/np.maximum(.01,a)
    rms=np.sqrt((delta**2).mean(axis=0))/np.maximum(.01,np.sqrt((a**2).mean(axis=0)))
    return dict(nrms=rms.tolist(),peak=float(relative.max()),worst=list(map(int,np.unravel_index(
            relative.argmax(),relative.shape))),absolute=float(np.max(np.abs(delta))))


def accept(name,expected,actual):
    r=stats(expected,actual)
    if r['peak']>PEAK or max(r['nrms'])>LIMIT:
        raise ValueError(f'{name}: {r}')
    if name in ('white','color') and r['absolute']!=0:
        raise ValueError('constant sky changed')
    return r
