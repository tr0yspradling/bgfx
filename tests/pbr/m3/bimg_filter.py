"""Audit bimg's centered projection agreement and RGB homogeneity at each GGX level."""
from pathlib import Path

import numpy as np

from skies import fields, panorama


def compare(stage,level,reference,observed,note):
    if (reference.shape!=observed.shape or not np.isfinite(reference).all()
            or not np.isfinite(observed).all() or observed.min()<0):
        raise ValueError("invalid RGB payload")
    error=np.abs(observed.astype(float)-reference)
    relative=float((error/np.maximum(np.abs(reference),.01)).max())
    return dict(stage=stage,level=level,samples=int(error.size),maximum=float(error.max()),
                relative=relative,limit=.01,status="pass" if relative<=.01 else "fail",note=note)


def centered(a):
    """Double precision texel-center reference with periodic longitude and clamped rows."""
    h,w,_=a.shape
    n=h//2
    s,t=np.meshgrid((np.arange(n)+.5)*2/n-1,(np.arange(n)+.5)*2/n-1)
    f=np.ones_like(s)
    x,y,z=np.array([(f,-t,-s),(-f,-t,s),(s,f,t),(s,-f,-t),(s,-t,f),(-s,-t,-f)]).transpose(1,0,2,3)
    phi=np.where((x==0)&(z==0),0.,np.arctan2(x,z))
    u=(.5+phi/(2*np.pi))*w-.5
    v=np.arccos(y/np.sqrt(1+s*s+t*t))*h/np.pi-.5
    i,j=np.floor(u).astype(int),np.floor(v).astype(int)
    p,q=(u-i)[...,None],(v-j)[...,None]
    def row(k):
        r=np.clip(k,0,h-1)
        return (1-p)*a[r,i%w]+p*a[r,(i+1)%w]
    return (1-q)*row(j)+q*row(j+1)


def audit(dest,report,libs):
    from experiment import BGFX,build,require,run_command,sha256
    src=BGFX.parent/"bimg/src/image_cubemap_filter.cpp"
    info=report["bimg_filter"]=dict(source_sha256=sha256(src),numpy=np.__version__,
                                    layout="float32 RGB, conversion then GGX levels 0..6, face/y/x/channel",
                                    files={})
    binary=build(dest,report,"bimg-filter",[Path(__file__).with_suffix(".cpp"),src],
                 flags=["-DBX_CONFIG_DEBUG=0","-isystem","../bx/include","-isystem","../bimg/include"],
                 libs=libs)

    def probe(name,rgb,filtering):
        path=dest/(name+".rgba32f")
        rgba=np.ones((*rgb.shape[:2],4),np.float32)
        rgba[:,:,:3]=rgb
        with path.open("xb") as stream:
            rgba.tofile(stream)
        target=dest/(name+".rgb32f")
        run_command(dest,report,name,[binary,"ggx" if filtering else "convert",target],stdin=path)
        info["files"][target.name]=sha256(target)
        data=np.fromfile(target,np.float32)
        sizes=[64,64,32,16,8,4,2,1] if filtering else [65]
        require(target.stat().st_size==sum(72*n*n for n in sizes),"wrong RGB extent")
        ends=np.cumsum([18*n*n for n in sizes])
        return [block.reshape(6,n,n,3) for block,n in zip(np.split(data,ends[:-1]),sizes)]

    skies=fields()
    rows=[]
    gradient=panorama(skies["gradient"],130)
    actual,=probe("filter-gradient",gradient,False)
    expected=centered(gradient)
    rows.append(compare("gradient",0,expected,actual,"centered bilinear RGB across six faces"))
    # Signs of the dominant channel and both independent tangents identify each face.
    def orientation(cube):
        center=cube[:,32,32]-.5
        right=cube[:,32,48]-cube[:,32,16]
        down=cube[:,48,32]-cube[:,16,32]
        basis=np.stack([center,right,down])
        return np.sign(basis)*np.eye(3)[np.abs(basis).argmax(axis=2)]
    rows.append(compare("orientation",0,orientation(expected)+1,orientation(actual)+1,
                        "dominant signed center, column and row axes encoded as 0/1/2"))
    seam=panorama(skies["sun"],130)
    # Asymmetric shoulders on either side of -Z distinguish a wrap from a clamp.
    seam[:,0]*=2
    wrapped,=probe("filter-seam",seam,False)
    ref=centered(seam)[5,32,32]
    info["wrapped_center"]=dict(expected=ref.tolist(),observed=wrapped[5,32,32].tolist())
    rows.append(compare("wrap",0,ref,wrapped[5,32,32],"centered -Z sun, first column doubled"))

    for label,sky in (("constant","color"),("bright","outdoor")):
        pano=panorama(skies[sky],128)
        base=probe("filter-"+label,pano,True)
        high=probe("filter-"+label+"-2x",2*pano,True)
        rows.append(compare("convert-"+label,0,2*base[0],high[0],"bilinear conversion scaling"))
        for chain in (base,high):
            require(np.array_equal(chain[0],chain[1]),"unexpected GGX base copy")
        for level,(low,doubled) in enumerate(zip(base[1:],high[1:])):
            if sky=="color":
                rows.append(compare("constant-value",level,np.broadcast_to(pano[0,0],low.shape),low,
                                    "RGB preservation of uniform sky"))
            rows.append(compare("ggx-"+label,level,2*low,doubled,
                                "copied base scaling" if level==0 else "GGX RGB scaling"))
    return rows
