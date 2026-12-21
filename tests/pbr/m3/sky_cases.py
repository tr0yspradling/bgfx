"""Analytical checks with independent coordinates, in incident linear radiance."""
import numpy as np

AXIS = np.array([[1,0,0],[-1,0,0],[0,1,0],[0,-1,0],[0,0,1],[0,0,-1]],float)
LABEL = ['+X','-X','+Y','-Y','+Z','-Z']
AXIS_RGB = np.array([[9,1,1],[1,7,7],[1,9,1],[7,1,7],[1,1,9],[7,7,1]],float)
MOMENT_LIMIT=5e-5


def check_axes(rgb):
    reference=AXIS_RGB+.5+.25*AXIS
    if np.shape(rgb)!=(6,3) or not np.allclose(rgb,reference,rtol=0,atol=2e-5):
        raise ValueError('wrong axis label or radiance')


def check_face(d,rgb):
    if np.shape(d)!=np.shape(rgb) or not np.allclose(rgb,.5+.45*d,rtol=0,atol=1e-6):
        raise ValueError('face direction mismatch')


def integrate_panorama(pixels):
    """Exact cell area with the sampled radiance and direction at each midpoint."""
    a=np.asarray(pixels)
    if a.ndim!=3 or a.shape[2]!=3 or not a.size or a.shape[1]!=2*a.shape[0]:
        raise ValueError("panorama dimensions")
    if not np.isfinite(a).all() or a.min()<0:
        raise ValueError("invalid radiance")
    h,w,_=a.shape
    elevation=np.linspace(np.pi/2,-np.pi/2,h+1)
    angle=.5*(elevation[1:]+elevation[:-1])
    width=2*np.pi/w
    area=-width*np.diff(np.sin(elevation))
    longitude=(np.arange(w)+.5)*width-np.pi
    # Separate the azimuth and elevation factors. The sine difference
    # already includes the latitude Jacobian.
    rows=np.sum(a,axis=1,dtype=np.float64)
    return np.stack((area@rows,
                     (area*np.cos(angle))@np.einsum('ijk,j->ik',a,np.sin(longitude)),
                     (area*np.sin(angle))@rows,
                     (area*np.cos(angle))@np.einsum('ijk,j->ik',a,np.cos(longitude))))


def measure(expected,actual):
    ref,obs=np.asarray(expected),np.asarray(actual)
    if ref.shape!=(4,3) or obs.shape!=ref.shape or np.any(ref[0]<=0):
        raise ValueError('invalid integrated sky')
    # The full integrated radiance bounds each signed directional moment.
    scaled=np.abs(obs-ref)/ref[0]
    if not (scaled.max()<=MOMENT_LIMIT):
        raise ValueError(f"full-sphere moment mismatch {scaled.max()}")
    return float(scaled.max())
