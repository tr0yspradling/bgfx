"""ENV-01/02/04. Compare normals and mirror rays with signed directions in the original fields."""
from itertools import product
import math
import numpy as np

from skies import fields
from sky_cases import AXIS,AXIS_RGB


def unit(a):
    return np.asarray(a,float)/np.linalg.norm(a,axis=-1,keepdims=True)


VIEW=unit([.41,.22,.89])
MARKERS=AXIS_RGB+.5+.25*AXIS
MATERIALS=[[.06,1,1,1,1],[.08,1,.83,.36,.07],[.48,0,.78,.185,.07],[.85,0,.75,.78,.88],
           [1,1,1,1,1],[.48,0,1,1,1],[.06,1,0,0,0],[.32,.43,.56,.782,.9]]
SKIES=('white','color','axes','gradient','studio','outdoor','sun')
TURNS=[('y',0),('y',90),('y',180),('y',270),('y',360),('y',-90),('x',90),('z',90),('xyz',37)]
MODES=[0,1,2,3,11,12,13,14,15,16,17,18,19,20]


def turn(label,degrees):
    """Rotation oracle uses axis-angle matrices, shader input is a local-to-world quaternion."""
    axis=unit([2,-3,1]) if label=='xyz' else np.eye(3)['xyz'.index(label)]
    x,y,z=axis
    skew=np.array([[0,-z,y],[z,0,-x],[-y,x,0]])
    angle=math.radians(degrees)
    matrix=np.eye(3)+math.sin(angle)*skew+(1-math.cos(angle))*(skew@skew)
    quaternion=[*(math.sin(angle/2)*axis),math.cos(angle/2)]
    return matrix,list(map(float,quaternion))


def probes():
    # A normal along normalize(V+A) sends a mirror ray exactly to the axis A.
    normals=[*AXIS,*unit(AXIS+VIEW)]
    groups={}
    epsilon=2**-14
    for free in range(3):
        for a,b in product((-1,1),repeat=2):
            for i,q in enumerate(np.linspace(-.97,.97,9)):
                group=[]
                for side in (-1,1):
                    d=np.roll([q,a*(1+side*epsilon),b*(1-side*epsilon)],free)
                    group.append(len(normals))
                    normals.append(unit(d))
                groups[f'edge-{free}-{a}-{b}-{i}']=group
    for signs in product((-1,1),repeat=3):
        group=[]
        for delta in np.eye(3)*epsilon:
            group.append(len(normals))
            normals.append(unit(signs*(1+delta)))
        groups['corner'+''.join('+' if x==1 else '-' for x in signs)]=group
    sun={}
    for name,spec in fields().items():
        for light in spec['lobes']:
            if light['sharpness']>=4096:
                axis=unit(light['axis'])
                sun[name]=[]
                for label,deg in TURNS:
                    sun[name].append(len(normals))
                    normals.append(turn(label,deg)[0]@axis)
    normals.extend((VIEW,-VIEW))
    return np.asarray(normals),groups,sun


def frame(sky,mode,rotation=('y',0),intensity=1.,scale=1.):
    return dict(sky=sky,mode=mode,rotation=turn(*rotation)[1],intensity=intensity,
                view=VIEW.tolist(),light=[.6,.5,.8],lux=[1.75,2.125,3.25],compensated=True,scale=scale)


def sequence():
    for sky in SKIES:
        for j,rot in enumerate(TURNS):
            modes=MODES if j==0 else (1,11,16,17,18)
            for mode in modes:
                yield (sky,j,mode,1.,1.),frame(sky,mode,rot)
        for factor,scale in [(0.,1.),(.5,1.),(2.,1.),(1.,.25)]:
            for mode in (0,1,11,12,13,14,16,17,18):
                yield (sky,1,mode,factor,scale),frame(sky,mode,TURNS[1],factor,scale)
        for mode in (0,12,13,14):
            yield (sky,1,mode,1.,1.),frame(sky,mode,TURNS[1])


def check_linear(observed,expected,limit):
    observed,expected=np.asarray(observed),np.asarray(expected)
    error=np.abs(observed-expected)/np.maximum(abs(expected),.01)
    if not np.isfinite(error).all() or not np.all(error<=limit):
        raise ValueError(f'linear response {np.max(error)} exceeds {limit} at {np.unravel_index(error.argmax(),error.shape)}')
    return float(error.max())


def check_markers(observed,local):
    if observed.shape!=(6,3) or not np.isfinite(observed).all():
        raise ValueError('invalid markers')
    labels=np.argmin(np.linalg.norm(observed[:,None,:]-MARKERS[None,:,:],axis=-1),axis=1)
    indices=(local@AXIS.T).argmax(axis=1)
    if not np.array_equal(labels,indices) or len(set(labels))!=6 or np.min(np.max(observed,axis=-1))<4:
        raise ValueError(f'wrong reflected labels {labels} expected {indices}')
    return list(map(int,labels))


def check_seams(values,groups):
    worst=0.
    for group in groups.values():
        rgb=values[group]
        worst=max(worst,check_linear(rgb,rgb.mean(axis=0),.005))
        # Measure the full cross-edge difference too.
        worst=max(worst,check_linear(rgb.max(axis=0),rgb.min(axis=0),.01))
    return worst


def check_additive(values):
    comparisons=[(0,1,11),(1,2,3),(11,12,15),(15,13,14),(19,2,12),(20,3,15),(0,19,20)]
    return max(check_linear(values[a],values[b]+values[c],1.e-5) for a,b,c in comparisons)
