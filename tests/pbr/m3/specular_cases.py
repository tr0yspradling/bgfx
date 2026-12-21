"""Geometry and quality gates for the normalized GGX radiance kernel."""
import numpy as np

EDGES=(256,128,64,32,16,8,4)
ROUGH=tuple(.06+.94*j/6 for j in range(7))
ENERGY=2*np.pi*250/24000
ENERGY_LIMIT=.05
KERNEL_LIMIT=.05
GRADIENT_LIMIT=.01


def unpack(path,edges=EDGES):
    a=np.fromfile(path,'<f4')
    if a.size!=sum(18*n*n for n in edges) or not np.isfinite(a).all() or a.min()<0:
        raise ValueError('invalid specular file')
    cuts=np.cumsum([18*n*n for n in edges])
    return [chunk.reshape(6,n,n,3) for chunk,n in zip(np.split(a,cuts[:-1]),edges)]


def directions(n):
    q=(2*np.arange(n)+1)/n-1
    u,v=np.meshgrid(q,q)
    o=np.ones_like(u)
    grid=np.stack([np.stack(c,axis=-1) for c in
                  [(o,-v,-u),(-o,-v,u),(u,o,v),(u,-o,-v),(u,-v,o),(-u,-v,-o)]])
    return grid/np.linalg.norm(grid,axis=-1)[...,None]


def sun_probes(n):
    # Fixed inner square, two diameters and a secondary diagonal reaching
    # the horizon. All offsets refer to actual stored directions.
    off=np.arange(n)-n//2
    s,t=np.meshgrid(off,off)
    local=((s>=-5)&(s<5)&(t>=-5)&(t<5))
    diag=(s==t)&(s%max(1,n//32)==0)
    radii=((s==0)&(t%max(1,n//32)==0))|((t==-1)&(s%max(1,n//32)==0))
    return local|diag|radii


def scaling(low,high):
    if low.shape!=high.shape or not np.isfinite(high).all():
        raise ValueError('invalid doubled filter')
    d=float(np.max(abs(2*low-high)/np.maximum(2*low,.01)))
    if d>.01:
        raise ValueError(f'nonlinear filter {d}')
    return d


def quality(rows):
    if len(rows)!=49:
        raise ValueError('fractional coverage')
    for i,row in enumerate(rows):
        if abs(row['level']-i/8)>1e-9 or abs(row['roughness']-(.06+.94*i/48))>1e-9:
            raise ValueError('roughness axis')
        if not all(np.isfinite(row[k]) and row[k]>0 for k in ('width_deg','energy','variance','peak')):
            raise ValueError('nonpositive or nonfinite curve')
        if abs(row['energy']/ENERGY-1)>ENERGY_LIMIT:
            raise ValueError('radiance integral')
        if i:
            pre=rows[i-1]
            if row['width_deg']<pre['width_deg']*.99 or row['peak']>pre['peak']*1.01:
                raise ValueError('reflection width or peak reversal')
            if row['variance']>pre['variance']*1.01:
                raise ValueError('variance reversal')
