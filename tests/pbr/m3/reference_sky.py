"""Pass only the authored field parameters to the independent CPU quadrature."""
import numpy as np
from skies import validate


def line(row):
    return ' '.join(format(float(x),'.17g') for x in row)+'\n'


def serialize(spec):
    validate(spec)
    result=line(spec['base'])+line(np.asarray(spec['slope']).ravel())
    result+=f"{len(spec['lobes'])} {len(spec['panels'])}\n"
    for lamp in spec['lobes']:
        result+=line([*lamp['axis'],lamp['sharpness'],*lamp['rgb']])
    for p in spec['panels']:
        result+=line([p[k] for k in ('phi','half_phi','y','half_y','soft_phi','soft_y')]+list(p['rgb']))
    return result
