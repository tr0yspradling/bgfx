"""Supplemental ENV-03 directions fixed independently of the primary comparison."""
import math
import numpy as np
from integral_cases import X,Y,Patch,limits,panels,refine,tangent,terms
from rotation_cases import turn,unit


def cases(sky):
    if sky not in limits:
        raise ValueError('unknown sky')
    outdoor=sky=='outdoor'
    # Target the sun or the second half of the divided softbox.
    key=unit([.58,.38,.72]) if outdoor else panels(-34,.31)
    result=[]

    def sweep(label,material,center,mu,roll,span,rotation):
        # Aim a spherical cap of reflected rays using angular distance from
        # the center. Roll the viewing plane independently of the sky pose.
        right,up=tangent(center)
        angle=math.radians(roll)
        side=math.cos(angle)*right+math.sin(angle)*up
        view=(2*mu**2-1)*center+2*mu*math.sqrt(1-mu**2)*side
        d=span*(X.reshape(-1,1)*side+Y.reshape(-1,1)*np.cross(center,side))
        theta=np.linalg.norm(d,axis=1,keepdims=True)
        rays=np.cos(theta)*center+np.sinc(theta/np.pi)*d
        world=turn(*rotation)[0]
        result.append(Patch(label+'-'+material,material,world@view,
                            unit(view+rays)@world.T,rotation,key))

    sweep('sun' if outdoor else 'key','chrome',key,.57,62,.021 if outdoor else .18,('xyz',119))
    sweep('glancing','polish',key,.126,-41,.033,('x',-67))
    sweep('window','alloy',panels(-116,.12) if outdoor else panels(-145,.19),
          .32,34,.23,('xyz',-108))
    sweep('bank','paint',panels(133,.29) if outdoor else panels(114,.36),.69,-78,.41,('z',-133))
    sweep('cap','rough',panels(-24,.84),.88,21,.67,('y',151))
    sweep('ground','ceramic',panels(82,-.4),.52,-28,.42,('xyz',84))
    return result


def convergence(item,data,limit):
    history={'raw':refine(data,limit)}
    for name,samples in terms(data,item.material).items():
        history[name]=refine(samples,limit)
    return history
