"""ENV-03. Fixed uniform-radiance and directional illumination cases."""
import numpy as np

BUDGET=.02
ONES=(1,1,1)
COLOR=(.83,.32,.07)
SKIES=(ONES,(.1875,1.625,.5625))
LUX=(1.75,2.125,3.25)
LIGHTS=((0,0,1),(-.6,0,.8))
# Include both sides of the proposed interpolation boundary and the
# grazing region where the small compensated term is most sensitive.
GRAZING=(9.5,8.51,8.001,8,7.999,7.52,6.39,5.5,4.75,3.6,2.5,1.68,.5,.25)
COSINES=(1,.9,.5,.1,.025,.003,*((x/255)**2 for x in GRAZING),.0001,0,-.05)
NORMALS=tuple((float(np.sqrt(1-z*z)),0,z) for z in COSINES)
ROUGH=(0,.06,.08,.21,.48,.85,1)
TYPES=((1,ONES),(1,COLOR),(0,ONES),(0,(0,0,0)),(.43,COLOR))
MATERIALS=tuple((r,m,*color,1,0) for r in ROUGH for m,color in TYPES)
TERMS=('direct_ss','direct_ms','direct_diffuse','env_ss','env_ms','env_diffuse')
MODES=('combined','direct','diffuse','specular','direct_ss','direct_ms','environment',
       'env_diffuse','env_ss','env_ms','env_specular')
ROWS=len(MATERIALS)
WIDTH=len(COSINES)


def cases():
    # Keep a one-to-one index shared only by the inputs and results.
    return [[j*ROWS*WIDTH+y*WIDTH+x,*m[:5],*n,0,0,1,*LIGHTS[j],*LUX,*sky]
            for j,sky in enumerate(SKIES) for y,m in enumerate(MATERIALS)
            for x,n in enumerate(NORMALS)]


def combine(terms):
    a,b,c,d,e,f=terms
    return (a+b+c+d+e+f,a+b+c,c,a+b,a,b,d+e+f,f,d,e,d+e)


def validate(planes,sky,enabled):
    if planes.shape!=(len(MODES),ROWS,WIDTH,3) or not np.isfinite(planes).all() or planes.min()<0:
        raise ValueError('invalid radiance')
    combined,direct,di,sp,ss,ms,sky_sum,sd,sa,sb,st=planes
    for a,b in [(combined,direct+sky_sum),(direct,di+sp),(sp,ss+ms),(sky_sum,sd+st),(st,sa+sb)]:
        if np.max(abs(a-b)/np.maximum(.01,abs(a)))>1.e-5:
            raise ValueError('isolated responses do not add up')
    if planes[:,:,-2:].any():
        raise ValueError('back-facing or tangent response')
    if di[::5].any() or sd[1::5].any() or sd[3::5].any():
        raise ValueError('diffuse energy leak')
    if not enabled:
        if ms.any() or sb.any() or np.max(abs(sky_sum[-5,0]/sky-(1-np.log(2))))>.0005:
            raise ValueError('wrong single-scattering convention')
        return
    for values in (sky_sum[::5,:-2],sky_sum[2::5,:-2]):
        if np.max(abs(values/sky-1))>BUDGET:
            raise ValueError('lossless furnace outside energy budget')
    if np.any(sky_sum[:,:-2]/sky>1.002) or np.any(sky_sum[1::5,0]/sky>=.99):
        raise ValueError('lost absorption')
    if not (np.all(sb[-5,0]/sky>.69) and np.all(ms[-5,0]>0)):
        raise ValueError('missing compensation')
    if not np.all(np.diff(sky_sum[-4,0]/sky)<0):
        raise ValueError('lost color')


def relative(a,b):
    if a.shape!=b.shape or not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError('invalid reference')
    return float(np.max(abs(a-b)/np.maximum(.01,abs(b))))
