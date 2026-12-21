"""Geometric normal fallback on a known +Z plane with controlled perturbations."""
import argparse
import sys
import numpy as np

from environment_probe import HERE, SOURCES, capture
from experiment import experiment, require


def measure(dest,report):
    r=report['request']
    n=r['normals']
    poses=r['poses']
    rows=capture(dest,report,r['bakes'],n,r['materials'],poses)
    report['values']=rows.tolist()
    for i,count in enumerate((2,3)):
        diagnostics,normals,direct,sky,total=rows[i*5:i*5+5]
        target=np.array(n)
        target[1:count+1]=target[0]
        require(np.max(abs(normals[...,:3]*2-1-target))<1.e-5,'wrong geometric normal')
        expected=np.zeros_like(diagnostics[...,:3])
        expected[:,1:count+1,2]=.5
        require(np.array_equal(diagnostics[...,:3],expected),'wrong fallback diagnostics')
        for term in (direct,sky,total):
            require((term[:,0,:3]>0).all() and
                    np.allclose(term[:,1:count+1],term[:,0:1],rtol=1.e-6,atol=1.e-7),
                    'normal fallback did not reach every lighting term')
    tiny=capture(dest,report,r['bakes'],n,r['materials'],poses,tiny=True)
    report['tiny']=tiny.tolist()
    require(np.allclose(tiny,rows,atol=1.e-6,rtol=1.e-6),'plane changed with world units')
    # A smooth normal pointing above the shading horizon must not
    # admit a source tangent to or behind the actual +Z triangle.
    lights=[[1,0,0],[1,0,-.1],[-1,0,.1],[1,0,.1]]
    crossing=capture(dest,report,r['bakes'],[n[3]],r['materials'],
        [dict(poses[0],light=light,mode=m) for light in lights for m in (1,11,8)])
    report['incidence']=crossing.tolist()
    require(not crossing[:9:3,:,:,:3].any() and (crossing[9,:,:,:3]>0).all(),
            'nonpositive geometric or shading incidence leaked direct light')
    require(np.all(crossing[1::3]==crossing[1]),'geometric horizon changed ambient')
    require(np.all(crossing[2::3,:,:,1]==np.array([.5,.5,1.,0.])[:,None,None]),
            'missing geometric light diagnostic')
    # The explicit test eye lies exactly in the swatch plane. A geometric
    # fallback is impossible, so the diagnostic must flag it before encoding.
    tangent=capture(dest,report,r['bakes'],[n[0]],r['materials'],
                    [dict(poses[0],view=[1,0,0])])
    report['tangent']=tangent.tolist()
    require(np.all(tangent[...,:3]==[1,1,0]),'unresolved view horizon')
    bad=capture(dest,report,r['bakes'],[n[3]],r['materials'],
        [dict(row,view=[1,0,0]) for row in poses[:5]])
    report['invalid_plane']=bad.tolist()
    require(np.all(bad[0,:,:,0]==1) and not bad[2:,:,:,:3].any(),
            'a shading normal cannot rescue an edge-on geometric plane')
    invalid=capture(dest,report,r['bakes'],[n[0],n[0]],r['materials'],poses[:5],cancellation=True)
    report['cancelled']=invalid.tolist()
    require(np.all(invalid[0,:,1,:3]==[1,1,0]) and not invalid[2:,:,1,:3].any(),
            'a cancelled normal must remain invalid')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run')
    p.add_argument('--bakes',required=True)
    p.add_argument('--package',choices=['Release','Debug'],required=True)
    p.add_argument('--device',default='Apple M3 Max')
    args=p.parse_args()
    poses=[dict(sky='studio',mode=m,view=v,light=[0,0,1],lux=[2,2,2],compensated=True,
                scale=1.,rotation=[0,0,0,1],intensity=1.)
           for v in ([0,0,1],[-.9,0,np.sqrt(.19)]) for m in (8,4,1,11,0)]
    req=dict(vars(args),geometry=True,normals=[[0,0,1],[0,0,-1],[1,0,0],[.8,0,.6],[0,.6,.8]],
             materials=[[.48,0,.58,.052,.026],[.08,1,.93,.56,.215]],poses=poses)
    sys.exit(experiment(args.run,'M3-T10','ENV-04','horizon.json',[*SOURCES,HERE/'run_horizon.py'],
                        req,measure,level='E3'))
