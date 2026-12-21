"""ENV-02. Directional and fractional response of a resolved bright source."""
import math
import numpy as np
from prefilter_oracle import sun

SIZE=(128,512)
PEAK_LIMIT=.005
REGION_LIMIT=.01
ENERGY_LIMIT=.005
PROBES=np.unique(np.r_[0,np.geomspace(.0001,.15,48),np.arange(.16,1.54,.03),
                         np.pi/2+np.linspace(-.04,.04,17),2.,np.pi])
ROUGHNESSES=np.unique(np.r_[np.linspace(.06,1,49),np.geomspace(.06,1,32)])


def require_curve(peak,reference):
    err=peak/reference-1
    if not np.isfinite(err) or abs(err)>PEAK_LIMIT:
        raise ValueError('inaccurate compact source peak')
    return err


def check_energy(row,k,red):
    err=row['energy']/(2*np.pi*red/k)-1
    if not np.isfinite(err) or abs(err)>ENERGY_LIMIT:
        raise ValueError('inaccurate source energy')
    return err


def reconstruct(table,angles,r):
    if table.shape!=SIZE or not np.isfinite(table).all() or table.min()<0 or table.max()>1:
        raise ValueError('invalid profile')
    x=np.sqrt(np.sin(.5*angles))*(SIZE[1]-1)
    y=np.clip(math.log(r/.06)/math.log(1/.06),0,1)*(SIZE[0]-1)
    lo=x.astype(int)
    j=int(y)
    def row(j):
        return table[j,lo]*(1-(x-lo))+table[j,np.minimum(lo+1,SIZE[1]-1)]*(x-lo)
    return row(j)*(1-(y-j))+row(min(j+1,SIZE[0]-1))*(y-j)


def comparisons(k,peak,table):
    spec=dict(base=[0.,0.,0.],slope=np.zeros((3,3)),panels=[],lobes=[
        dict(axis=[0,0,1],sharpness=k,rgb=peak)])
    omega=np.cos(PROBES)
    for r in ROUGHNESSES:
        expected=sun(spec,omega,r,64)
        refined=np.max(np.abs(sun(spec,omega,r,32)-expected))
        if not np.isfinite(refined) or refined>1.e-8:
            raise ValueError(f'unresolved polar integral {refined}')
        stored=np.outer(reconstruct(table,PROBES,r),peak)
        err=require_curve(stored[0,0],expected[0,0])
        yield float(r),float(refined),float(err),stored,expected
