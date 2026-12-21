"""Original analytic radiance fields for development, in linear sRGB / D65.

Every term admits an independent full-sphere integral. The exported
parameters are the definition of the source, including the axis glyphs.
No photographs, textures or external fonts are inputs to these skies.
"""
import math

import numpy as np


def field(rgb, slope=0):
    return dict(base=list(rgb),slope=(np.eye(3)*slope).tolist(),lobes=[],panels=[])


def lamp(sky, axis, sharpness, rgb):
    sky['lobes'].append(dict(axis=list(map(float,axis)),sharpness=sharpness,rgb=list(rgb)))


def panel(sky, rgb, azimuth, half_width, y, h, edge, feather):
    sky['panels'].append(dict(phi=math.radians(azimuth),half_phi=math.radians(half_width),
                              y=y,half_y=h,soft_phi=math.radians(edge),soft_y=feather,rgb=list(rgb)))


def band(sky, rgb, y, h, feather):
    # Two complementary intervals sum to one, including at their shared seams.
    for phi in (-90,90):
        panel(sky,rgb,phi,90,y,h,4,feather)


def axes():
    sky=field([.5]*3,.25)
    letters=('+X','-X','+Y','-Y','+Z','-Z')
    colors=[[9,1,1],[1,7,7],[1,9,1],[7,1,7],[1,1,9],[7,7,1]]
    # Tiny luminous dot-matrix glyphs below each center. The asymmetry
    # reveals flips even when a center color is unchanged.
    dots={'+':[0,2,7,2,0],'-':[0,0,7,0,0],'X':[17,10,4,10,17],
          'Y':[17,10,4,4,4],'Z':[31,2,4,8,31]}
    for face,name in enumerate(letters):
        n=np.eye(3)[face//2]*(1-2*(face%2))
        down=np.array([0,0,n[1]]) if n[1] else np.array([0,-1,0])
        right=np.cross(n,down)
        lamp(sky,n,170,colors[face])
        for index,letter in enumerate(name):
            for j,row in enumerate(dots[letter]):
                width,start=(3,-4) if index==0 else (5,0)
                for i in range(width):
                    if row & (1<<(width-1-i)):
                        axis=n+right*((i+start)*.065)+down*(.26+j*.065)
                        lamp(sky,axis,2350,[6.5,6.5,6.5])
    return sky


def studio():
    """An asymmetric warm key, cool ribbon windows, ceiling bounce and floor."""
    sky=field([.048,.054,.069])
    lamp(sky,[-.51,.51,.78],6.8,[.64,.50,.36])
    lamp(sky,[.85,.36,-.45],4.7,[.23,.38,.64])
    lamp(sky,[0,-1,0],1.7,[.23,.195,.17])
    lamp(sky,[.36,.9,.15],15,[.62,.67,.68])
    # Broad overhead silk, divided camera-left softbox and a gold return.
    panel(sky,[2.4,2.65,3.0],12,82,.796,.115,9,.057)
    for az in (-53,-34):
        panel(sky,[4.8,4.14,3.25],az,8.15,.31,.372,1.9,.039)
    panel(sky,[1.5,.62,.28],-92,12,.155,.48,4,.08)
    for az in (47,55,63):
        panel(sky,[1.6,2.75,4.5],az,2.45,.24,.43,.78,.035)
    panel(sky,[1.9,2.52,3.5],114,28,.36,.31,4.8,.09)
    panel(sky,[.51,.51,.48],172,66,.053,.025,2.5,.011)
    panel(sky,[2.6,1.72,.84],-145,6,.19,.37,1.5,.07)
    return sky


def outdoor():
    """A blue sky, a bank of warm clouds, distant ridges and a small bright sun."""
    sky=field([.043,.056,.060])
    lamp(sky,[0,1,0],2.2,[.14,.38,.85])
    lamp(sky,[.47,.41,.77],3.5,[.42,.32,.215])
    lamp(sky,[0,-1,0],1.6,[.139,.094,.054])
    band(sky,[.17,.286,.49],.465,.422,.041)
    band(sky,[.74,.58,.385],.121,.066,.061)
    band(sky,[.028,.076,.056],-.153,.096,.046)
    # Broken cloud banks and bands of shadow between receding ridges.
    for i in range(14):
        a=math.radians(i*26-168)
        y=.27+.079*math.sin(3*a)+.049*math.cos(7*a)
        t=math.acos(y)
        strength=.53+.41*math.cos(4*a)
        lamp(sky,[math.sin(a)*math.sin(t),y,math.cos(a)*math.sin(t)],
             48+13*(i%5),[strength,.944*strength,.882*strength])
        panel(sky,[.063,.099,.128],i*26-168,15,
              -.018+.033*math.sin(5*a),.061,7,.021)
    sun=[.58,.38,.72]
    lamp(sky,sun,102,[3.8,2.37,.95])
    lamp(sky,sun,11200,[614,491,294])
    return sky


def fields():
    seam=field([.025,.031,.049])
    lamp(seam,[0,0,-1],24000,[250,130,52])
    return dict(white=field([1]*3),color=field([.125,.5,2]),
                gradient=field([.5]*3,.45),axes=axes(),sun=seam,
                studio=studio(),outdoor=outdoor())


def validate(spec):
    def vec(v):
        a=np.asarray(v,dtype=float)
        return a.shape==(3,) and np.isfinite(a).all()
    if set(spec)!={'base','slope','panels','lobes'} or not vec(spec['base']):
        raise ValueError('bad source definition')
    slope=np.asarray(spec['slope'],dtype=float)
    if (slope.shape!=(3,3) or not np.isfinite(slope).all()
            or np.any(spec['base']<np.linalg.norm(slope,axis=1))):
        raise ValueError('negative baseline or invalid slope')
    for light in spec['lobes']+spec['panels']:
        if not vec(light['rgb']) or min(light['rgb'])<0:
            raise ValueError('invalid light color')
    for s in spec['lobes']:
        if not (vec(s['axis']) and 0<np.linalg.norm(s['axis'])<math.inf
                and 0<s['sharpness']<math.inf):
            raise ValueError('invalid lobe')
    for p in spec['panels']:
        if not (math.isfinite(p['phi']) and 0<p['soft_phi']<=p['half_phi']
                and p['half_phi']+p['soft_phi']<=math.pi and 0<p['soft_y']<=p['half_y']
                and abs(p['y'])+p['half_y']+p['soft_y']<=1):
            raise ValueError('invalid panel')


def radiance(spec, directions):
    validate(spec)
    d=np.asarray(directions,dtype=np.float64)
    if (d.ndim==0 or d.shape[-1]!=3 or not np.isfinite(d).all()
            or np.any(np.abs(np.einsum('...i,...i->...',d,d)-1)>1e-10)):
        raise ValueError('expected unit directions')
    result=spec['base']+np.einsum('...j,ij->...i',d,np.asarray(spec['slope']))
    for light in spec['lobes']:
        axis=light['axis']/np.linalg.norm(light['axis'])
        exponent=light['sharpness']*(np.einsum('...i,i->...',d,axis)-1)
        result+=np.exp(exponent)[...,None]*light['rgb']
    if spec['panels']:
        phi=np.arctan2(d[...,0],d[...,2])
        def gate(dx,w,b):
            return np.clip(.5+(w-np.abs(dx))/(2*b),0,1)
        for p in spec['panels']:
            delta=(phi-p['phi']+math.pi)%(2*math.pi)-math.pi
            weight=gate(delta,p['half_phi'],p['soft_phi'])*gate(d[...,1]-p['y'],p['half_y'],p['soft_y'])
            result+=weight[...,None]*p['rgb']
    return result


def panorama(spec,height):
    if type(height)!=int or height<=0:
        raise ValueError("invalid height")
    width=2*height
    phi=(np.arange(width)+.5)*(math.pi/height)-math.pi
    theta=(np.arange(height)+.5)*(math.pi/height)
    result=np.empty((height,width,3),np.float32)
    for start in range(0,height,64):
        t=theta[start:start+64,None]
        xyz=np.stack(np.broadcast_arrays(np.sin(t)*np.sin(phi),np.cos(t),np.sin(t)*np.cos(phi)),axis=-1)
        result[start:start+64]=radiance(spec,xyz)
    return result
