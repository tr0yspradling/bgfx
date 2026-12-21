"""Continuity oracle in world directions. No production face projection code."""
from itertools import combinations,product
import numpy as np
from sky_cases import AXIS,LABEL,AXIS_RGB

EPSILON=2**-22
LIMIT=.01
HEADER='input lod kind feature points jump_unscaled jump_relative direction_radiance_error'.split()


def probes():
    requests=[]
    for label,d in zip(LABEL,AXIS):
        requests.append(('center',label,np.array([[d]],dtype=float)))
    def feature(d,ids):
        label=''.join(('+' if d[i]>0 else '-')+'XYZ'[i] for i in ids)
        inc=1+EPSILON*np.eye(3)[list(ids)]
        return label,inc
    for i,j in combinations(range(3),2):
        for a,b in product([-1,1],repeat=2):
            d=np.zeros((33,3))
            d[:,i],d[:,j]=a,b
            d[:,3-i-j]=np.linspace(-.99999,.99999,len(d))
            label,inc=feature(d[0],(i,j))
            requests.append(('edge',label,d[:,None,:]*inc))
    for signs in product([-1,1],repeat=3):
        label,inc=feature(signs,(0,1,2))
        requests.append(('corner',label,(inc*signs)[None,:,:]))
    return requests


def query(chain_length):
    d=np.concatenate([v.reshape(-1,3) for _,_,v in probes()])
    return np.concatenate([np.column_stack((np.full(len(d),level*.5),d))
                           for level in range(2*chain_length-1)])


def compare(name,data,length,source=True):
    q=query(length)
    if data.shape!=(len(q),6) or not np.isfinite(data).all() or data.min()<0:
        raise ValueError('invalid samples')
    observed=data[:,:3].reshape(2*length-1,-1,3)
    expected=.5*(observed[::2][1:]+observed[::2][:-1])
    if not np.allclose(expected,observed[1::2],rtol=1e-9,atol=1e-10):
        raise ValueError('wrong fractional level')
    dirs=q[:,1:]/np.linalg.norm(q[:,1:],axis=1)[:,None]
    if name=='gradient' and source:
        if not np.allclose(data[:,3:],.5+.45*dirs,atol=.00075,rtol=0):
            raise ValueError('source orientation')
    if name=='axes':
        if not np.allclose(observed[0,:6],AXIS_RGB+.5+.25*AXIS,rtol=.01,atol=.001):
            raise ValueError('axis markers')
    rows=[]
    for i,at_lod in enumerate(observed):
        begin=0
        for kind,label,vectors in probes():
            end=begin+vectors.size//3
            values=at_lod[begin:end].reshape(vectors.shape)
            signed=np.ptp(values,axis=1)
            jump=float(np.max(signed))
            relative=float(np.max(signed/np.maximum(values.mean(axis=1),.01)))
            if relative>LIMIT:
                raise ValueError(f'{name} {kind} {label} at {i/2}: relative jump {relative}')
            deviation=''
            if name=='gradient':
                d=vectors/np.linalg.norm(vectors,axis=2,keepdims=True)
                truth=.5+.45*d
                deviation=float(np.max(abs(values-truth)))
                if i==0 and np.max(abs(values-truth)/truth)>LIMIT:
                    raise ValueError('base direction')
            rows.append([name,i/2,kind,label,len(vectors),jump,relative,deviation])
            begin=end
    return rows
