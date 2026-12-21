"""ENV-04. A tiny view change cannot justify rotating a finite quadrature by a quarter turn."""
import argparse
import sys
import numpy as np
from environment_probe import HERE,SOURCES,capture
from experiment import experiment,require
from rotation_cases import unit,frame,check_linear
from skies import fields


def cases():
    normals=[]
    frames=[]
    pairs=[]
    sun=unit(fields()['outdoor']['lobes'][-1]['axis'])
    for sign in (-1,1):
        for side in (1,-1):
            def view(delta):
                y=sign*(.95+delta)
                return np.array([0.,y,side*np.sqrt(1.-y*y)])
            center=view(0)
            x=np.array([1.,0,0])
            y=np.cross(center,x)
            start=len(normals)
            for dx in (-.13,-.022,0,.022,.13):
                for dy in (-.07,0,.07):
                    normals.append(unit(center+x*dx+y*dy))
            target=center*np.cos(.13)+x*np.sin(.13)
            q=unit([*np.cross(sun,target),1.+sun@target]).tolist()
            for sky in ['outdoor','studio']:
                for mode in (13,14,11):
                    pairs.append([sky,mode,len(frames),start,len(normals)])
                    for d in (-2.e-7,2.e-7):
                        frames.append(dict(frame(sky,mode),view=view(d).tolist(),rotation=q))
    return np.array(normals),frames,pairs


def roll(frames):
    # World, view, emitter and surface co-rotate about Z. The native view
    # matrix tracks the same camera with respect to the subject.
    def vector(v):
        return [-v[1],v[0],v[2]]
    for f in frames:
        x,y,z,w=f['rotation']
        q=(np.array([x-y,x+y,z+w,w-z])/np.sqrt(2)).tolist()
        yield dict(f,rotation=q,view=vector(f['view']),light=vector(f['light']))


def evaluate(dest,report):
    req=report['request']
    normals,frames,pairs=cases()
    data=capture(dest,report,req['bakes'],normals,req['materials'],frames)
    require((data[...,3]==1).all() and data[...,:3].min()>=0,'invalid angular sweep')
    peaks=[]
    for sky,mode,j,first,last in pairs:
        a,b=data[j:j+2,:,first:last,:3].astype(float)
        peaks.append(dict(sky=sky,mode=mode,frame=j,absolute=float(np.max(abs(a-b))),
                          relative=check_linear(a,b,1.e6)))
    rotated=normals[:,[1,0,2]]*[-1,1,1]
    rolled=capture(dest,report,req['bakes'],rotated,req['materials'],list(roll(frames)),rolled=True)
    report['camera_roll']=check_linear(rolled,data,1.e6)
    report['pairs']=peaks
    report['worst']=max(peaks,key=lambda v:v['relative'])
    require(report['camera_roll']<=req['limit'],f"frame drift {report['camera_roll']}")
    require(report['worst']['relative']<=req['limit'],f"view discontinuity {report['worst']}")


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    parser.add_argument('--bakes',required=True)
    parser.add_argument('--package',choices=('Debug','Release'),required=True)
    parser.add_argument('--device',default='Apple M3 Max')
    req=vars(parser.parse_args())
    normals,frames,pairs=cases()
    req.update(normals=normals.tolist(),frames=frames,pairs=pairs,limit=.01,
               materials=[[r,1.,1.,1.,1.] for r in (.06,.08,.2,.33,.48,.55,.85)])
    sources=SOURCES+[HERE/f for f in ('run_angular_frame.py','rotation_cases.py','skies.py','sky_cases.py')]
    sys.exit(experiment(req['run'],'M3-T09','ENV-04','angular.json',sources,req,evaluate,level='E3'))
