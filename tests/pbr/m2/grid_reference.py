"""M2-T06 CPU comparison at captured subsample normals, before display mapping."""

import csv
import io
import math

import numpy as np
from experiment import build, require, run_command, sha256
from images import metrics, write_exr, write_png

LIMIT = .02
RADIUS = 37
COLOR = np.array([.82,.36,.10])
POLAR, AZIMUTH = map(math.radians,(36,40))
LIGHT = np.array([-math.sin(POLAR)*math.cos(AZIMUTH),
                  math.sin(POLAR)*math.sin(AZIMUTH), math.cos(POLAR)])


def curves(dest,report):
    binary = build(dest,report,"grid-curves",["tests/pbr/reference/grid.cpp"])
    rows = np.loadtxt(io.StringIO(run_command(dest,report,"grid-curves",[binary])))
    require(rows.shape==(11,1029) and np.isfinite(rows).all()
            and rows.min()>=0 and rows.max()<=1,"invalid dielectric reference curves")
    changes = rows[:,:2].max(axis=0)
    midpoint = float(rows[:,2].max())
    # For pi lux, diffuse is C*l*(1-Sv)*(1-Sl)/(1-Savg). Conservatively
    # propagate the measured coefficient errors through both numerator
    # factors and the average. Use even the darkest NRMS denominator.
    denom = 1-float(rows[:,3].max())-max(changes)
    require(denom>.9,"insufficient diffuse budget")
    estimate = float(COLOR.max()*(2*(midpoint+max(changes))/denom+max(changes)/denom**2))
    report["grid_reference"] = dict(orders=[128,256,512],knots=1025,midpoints_per_curve=1024,
        reintegrated_per_curve=33,max_changes=changes.tolist(),max_midpoint=midpoint,
        estimated_diffuse_error=estimate,dark_budget=.01*LIMIT/4,limit=LIMIT,
        radius=RADIUS,light=LIGHT.tolist(),color=COLOR.tolist(),illuminance=math.pi,
        scattering="single",input="decoded measured normals at 2x2 subsamples")
    require(max(changes)<1e-6 and estimate<.01*LIMIT/4,"grid curve precision")
    return rows[:,3:]


def unit(x):
    return x/np.linalg.norm(x,axis=-1,keepdims=True)


def center(i,j):
    return 157+98*j,211+91*i


def sphere_planes(normal):
    """Recover face normals for the 96 × 48 sphere without screen derivatives."""
    step = math.pi/48
    def midpoint(angle):
        return step*(np.floor(angle/step)+.5)

    azimuth = midpoint(np.arctan2(normal[...,0],normal[...,2]))
    x,z = np.sin(azimuth),np.cos(azimuth)
    # Both triangles lie on one plane. In a side view along the
    # azimuth bisector, every ring radius shrinks by cos(step/2).
    # Undo that scale to identify the band. The normal transforms by
    # the inverse transpose, giving the factor on its Y component.
    scale = math.cos(step/2)
    radial = normal[...,0]*x + normal[...,2]*z
    polar = midpoint(np.arctan2(radial/scale,normal[...,1]))
    return unit(np.stack((np.sin(polar)*x,scale*np.cos(polar),np.sin(polar)*z),axis=-1))


def check_occlusion(lit,visible,mask,observed):
    """Require zero where every smooth-normal contribution is blocked."""
    h,w = mask.shape
    def count(samples):
        return samples.reshape(h,2,w,2).sum(axis=(1,3))
    blocked = count(lit & ~visible)
    affected = mask & (blocked>0)
    dark = affected & (count(lit & visible)==0)
    require(not np.any(observed[dark]),"direct light on a fully blocked grid pixel")
    return int(blocked[mask].sum()),int(affected.sum()),int(dark.sum())


def predict(i,j,patch,curve,visible=None):
    cx,cy = center(i,j)
    y,x = (np.indices(patch.shape[:2])+.5)/2-RADIUS
    view = unit(np.stack([960-cx-x,cy+y-640,np.full_like(x,3800)],axis=-1))
    normal = unit(2*patch[:,:,:3].astype(float)-1)
    half = unit(view+LIGHT)

    def cosine(a,b):
        return np.clip(np.sum(a*b,axis=-1),0.,1.)

    v,l,h,t = cosine(normal,view),cosine(normal,LIGHT),cosine(normal,half),cosine(view,half)
    lit = (v>0)&(l>0)
    if visible is not None:
        lit &= visible
    m = i/10
    a2 = max(.06,j/10)**4

    # Unit pi illuminance cancels the NDF and weighted Lambert pi.
    q = lambda u: np.sqrt(a2+(1-a2)*u*u)
    denominator = 2*(l*q(v)+v*q(l))*((1-h)*(1+h)+a2*h*h)**2
    projected = np.divide(a2*l,denominator,out=np.zeros_like(l),where=lit)
    f0 = (1-m)*.04+m*COLOR
    ss = projected[...,None]*(f0+(1-f0)*(1-t[...,None])**5)

    knots = np.linspace(0,1,len(curve)-1)
    budget = lambda u: 1-np.interp(np.sqrt(u),knots,curve[1:])
    factor = np.where(lit,l*budget(v)*budget(l)/(1-curve[0]),0.)
    diffuse = (1-m)*COLOR*factor[...,None]

    def resolve(image):
        return image.reshape(2*RADIUS,2,2*RADIUS,2,3).mean(axis=(1,3))
    return resolve(diffuse),resolve(ss)


def check_grid(dest,report,normals,combined,diffuse,specular):
    captures = (combined,diffuse,specular)
    require(normals.shape==(2560,3840,4) and all(a.shape==(1280,1920,4) for a in captures),
            "incorrect grid capture dimensions")
    data = curves(dest,report)
    summary = report["grid_reference"]
    y,x = np.indices((RADIUS*2,RADIUS*2))+.5-RADIUS
    mask = x*x+y*y<=RADIUS**2
    full = mask.repeat(2,0).repeat(2,1)
    peak, worst, failed = -1,None,[]
    face_peak, face_worst, face_failed = -1,None,[]
    blocked = np.zeros(3,dtype=np.int64)
    # Preserve the original top-left origin. Compute residuals in double
    # precision before EXR conversion, including errors below one FP32 ULP.
    reference,observed,difference = np.zeros((3,1180,1200,4),np.float32)
    path = dest/"grid-reference.csv"
    faces = dest/"grid-faces.csv"
    fields = ["nrms","mean","p95","max","dark_max","dark_count","count"]
    with path.open("x") as out, faces.open("x") as extra:
        writer,face_writer = csv.writer(out),csv.writer(extra)
        for table in (writer,face_writer):
            table.writerow(["m","r","lobe","channel",*fields,"x","y","expected","observed"])
        for i in range(11):
            for j in range(11):
                cx,cy = center(i,j)
                x0,y0 = cx-RADIUS,cy-RADIUS
                roi = np.s_[y0:cy+RADIUS,x0:cx+RADIUS]
                patch = normals[2*y0:2*(cy+RADIUS),2*x0:2*(cx+RADIUS)]
                lengths = np.linalg.norm(2*patch[full,:3].astype(float)-1,axis=1)
                require((patch[full,3]==1).all() and np.max(abs(lengths-1))<.002,
                        f"missing or invalid grid normals {i},{j}")
                # Keep the original smooth-sphere score. Also evaluate
                # one-sided geometric visibility before the 2 × 2 resolve.
                n = 2*patch[:,:,:3].astype(float)-1
                visible = sphere_planes(n) @ LIGHT > 0
                blocked += check_occlusion(n@LIGHT>0,visible,mask,combined[roi][:,:,:3])
                d,s = predict(i,j,patch,data[j])
                fd,fs = predict(i,j,patch,data[j],visible)
                for name,image,expected,clipped in zip(("combined","diffuse","specular"),
                                                       captures,(d+s,d,s),(fd+fs,fd,fs)):
                    values = image[roi]
                    require((values[mask,3]==1).all() and (values[mask,:3]>=0).all(),
                            f"missing or negative {name} grid pixels {i},{j}")
                    stats = metrics(values[:,:,:3],expected,mask)
                    face_stats = metrics(values[:,:,:3],clipped,mask)
                    if name=="combined":
                        for canvas,rgb in ((reference,expected),(observed,values[:,:,:3]),
                                           (difference,np.abs(values[:,:,:3]-expected))):
                            canvas[roi][mask,:3] = rgb[mask]
                            canvas[roi][mask,3] = 1
                    for c,ch in enumerate("RGB"):
                        row = stats[ch]
                        ix,iy = row["xy"]
                        key = [i/10,j/10,name,ch]
                        writer.writerow([*key,*[row[k] for k in fields],ix+x0,iy+y0,
                                         expected[iy,ix,c],values[iy,ix,c]])
                        if row["nrms"]>peak:
                            peak,worst = row["nrms"],key
                        if row["nrms"]>LIMIT:
                            failed.append(key)
                        face = face_stats[ch]
                        ix,iy = face["xy"]
                        face_writer.writerow([*key,*[face[k] for k in fields],ix+x0,iy+y0,
                                              clipped[iy,ix,c],values[iy,ix,c]])
                        if face["nrms"]>face_peak:
                            face_peak, face_worst = face["nrms"],key
                        if face["nrms"]>LIMIT:
                            face_failed.append(key)
    hashes = {}
    for name,canvas in (("grid-reference.exr",reference),("grid-observed.exr",observed),
                        ("grid-difference.exr",difference)):
        write_exr(dest/name,canvas)
        hashes[name] = sha256(dest/name)
    gain = 1000
    linear = np.minimum(1,gain*difference[:,:,:3])
    srgb = np.where(linear<=.0031308,12.92*linear,1.055*linear**(1/2.4)-.055)
    preview = np.empty(difference.shape,np.uint8)
    preview[:,:,:3] = np.uint8(255*srgb+.5)
    preview[:,:,3] = np.uint8(255*difference[:,:,3])
    name = "grid-difference.png"
    write_png(dest/name,preview)
    hashes[name] = sha256(dest/name)
    summary["images"] = dict(sha256=hashes,width=1200,height=1180,origin="top left",
        alpha="one inside measured disks, zero elsewhere",
        exr="combined scene-linear RGB, difference = abs(observed - reference) before FP32 storage",
        png=f"round(255 * sRGB(min(1, {gain} * difference))) per RGB channel")
    summary.update(peak_nrms=peak,worst=worst,failed=failed,regions=121*3,
                   pixels_per_sphere=int(mask.sum()),csv_sha256=sha256(path))
    summary["faces"] = dict(peak_nrms=face_peak,worst=face_worst,failed=face_failed,regions=121*3,
                            blocked_samples=int(blocked[0]),affected_pixels=int(blocked[1]),
                            fully_blocked=int(blocked[2]),csv_sha256=sha256(faces))
    require(not failed,f"grid mismatch {worst}, NRMS {peak}")
    require(not face_failed,f"grid face mismatch {face_worst}, NRMS {face_peak}")
    require(blocked[2]>0,"grid never exercised complete geometric rejection")
