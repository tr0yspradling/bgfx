"""M2-T07. Probe both sides of each numerical boundary with the normal direct-light path."""
import argparse
import csv
import math
from pathlib import Path
import sys

import numpy as np
from experiment import build, experiment, require, run_command, save
from images import metrics, write_exr, write_png
from metal_test import SWATCH, HERE, frame, swatches

REF = Path("tests/pbr/reference")
LIMIT = .02
SMOOTH = (0,.00001,.04,.059999,.06,.060001,.061,.08,.2,1)
GRAZING = (1e-7,4.9e-7,5.1e-7,1e-6,.00001,.0001,.0007,.001,.005,.02,.05,.15,.5)
ANGLES = [i*.0125 for i in range(-16,17)]
SUN = (11,11,11)


def tilt(angle):
    theta = math.radians(angle)
    return math.sin(theta),0,math.cos(theta)


def cases(args):
    x = [0,1e-7,1e-6,1e-5,1e-4,1e-3,.01,.1,.5,.85]
    normals = [(a,0.,math.sqrt(1-a*a)) for a in x+[-i for i in x[1:]]]
    normals += [(1,0.,0.),(0.,0.,-1.),(-1.,0.,0.),(.6,.8,0.)]
    normals += [tilt(d) for d in ANGLES]
    rows = [[r,1,1,1,1,1,0] for r in SMOOTH]
    rows += [[.9,1,.0001,.007,.3,1,0],[0,0,.02,.18,.79,1,0],[.37,.5,.9,.6,.33,1,0],[1,0,1,1,1,1,0]]
    series = [frame("combined",lux=SUN),frame("combined",lux=SUN,half=True,scale=.5),
              frame("combined",lux=SUN,half=True),frame("combined",light=(1,0,0)),
              frame("combined",light=(-1,0,0))]
    for z in GRAZING:
        x = math.sqrt(1-z*z)
        series.append(frame("combined",(x,0,z),(-x,0,z)))
    diagnostics = len(series)
    series.extend([frame("diagnostics",f["view"],f["light"]) for f in series[5:diagnostics]])
    motion = len(series)
    for variant in ("surface","narrow"):
        for degree in ANGLES:
            series.append(frame("specular",view=tilt(degree),variant=variant))
    return dict(vars(args),materials=rows,normals=normals,frames=series,diagnostics=diagnostics,motion=motion,
                limit=LIMIT,scattering="single",invalid_normals=6,negative_only=[2],orders=[128,256,512],
                reference="unit directions from round-tripped float input, double math",
                lower_floor="specular distribution only, no use of below-domain reflectance",
                illumination="11 lx normal, 1 lx angular",half_scale=.5,angles=ANGLES,grazing=GRAZING)


def positive(image):
    require(np.isfinite(image).all() and image.min()>=0 and (image[:,:,3]==1).all(),
            "negative, nonfinite or missing radiance")


def half_storage(full,stored,scale):
    positive(full)
    positive(stored)
    decoded = stored[:,:,:3]/scale
    delta = abs(decoded-full[:,:,:3])
    lit = full[:,:,:3]>0
    bright = float(full[0,0,0])
    require(bright>65504 and abs(bright-11/(4*math.pi*.06**4))<.002*bright,"missing over-range control")
    require((decoded[lit]>0).all() and not decoded[~lit].any(),"lost shadow or introduced light")
    budget = 2**-10*full[:,:,:3]+2**-24/scale
    require((delta<=budget).all(), "half target clipped or precision loss")
    darkest = np.unravel_index(np.where(lit,full[:,:,:3],np.inf).argmin(),delta.shape)
    return dict(scale=scale,bright=bright,recovered=float(decoded[0,0,0]),dark_index=list(map(int,darkest)),
                darkest=float(full[darkest]),recovered_dark=float(decoded[darkest]),
                max_relative=float((delta[lit]/full[:,:,:3][lit]).max()),max_absolute=float(delta.max()))


def reference(dest,report):
    req = report["request"]
    binary = build(dest,report,"stability-reference",[REF/"direct.cpp"])
    rows = req["materials"]
    normals = req["normals"]
    frames = req["frames"][:req["diagnostics"]]
    inputs = dest/"angular.txt"
    np.savetxt(inputs,np.array([[*row[:5],*normal,*f["view"],*f["light"],*f["lux"]]
                for f in frames for row in rows for normal in normals],dtype=np.float32),fmt="%.17g")
    prior = None
    report["refinements"] = []
    for order in req["orders"]:
        step = "cpu-"+str(order)
        run_command(dest,report,step,[binary,"--order",str(order)],stdin=inputs)
        terms = np.loadtxt(dest/(step+".stdout"))
        require(terms.shape==(len(frames)*len(rows)*len(normals),9) and np.isfinite(terms).all()
                and (terms>=0).all() and not terms[:,3:6].any(),"reference failed")
        truth = (terms[:,:3]+terms[:,6:]).reshape(len(frames),len(rows),len(normals),3)
        if prior is not None:
            change = float(np.max(abs(truth-prior)/np.maximum(truth,.01)))
            report["refinements"].append(change)
            require(change<LIMIT/4, "unresolved stability reference")
        prior = truth
    return truth


def check_motion(dest,report,images):
    # At a fixed surface normal, rotate V in uniform angular increments.
    # For the lower-floor trial only the single-scatter weight is inspected.
    first = report["request"]["motion"]
    report["camera_motion"] = results = []
    with (dest/"floor-motion.csv").open("x") as f:
        writer = csv.writer(f)
        writer.writerow(["floor","view_degrees","observed","expected"])
        for r,start,row in [(.04,first+len(ANGLES),0),(.06,first,0),(.08,first,7)]:
            a2 = r**4
            values,expected = [],[]
            for i,theta in enumerate(ANGLES):
                angle = math.radians(theta)
                v = math.cos(angle)
                width = math.sin(angle/2)**2+a2*math.cos(angle/2)**2
                q = math.sqrt(a2+(1-a2)*v*v)
                want = a2/(2*math.pi*width*width*(q+v))
                actual = float(images[start+i][row,0,0])
                values.append(actual)
                expected.append(want)
                writer.writerow([r,theta,actual,want])
            peak = max(values)
            relative = float(np.max(abs(np.array(values)/expected-1)))
            step = float(np.max(abs(np.diff(values)))/peak)
            results.append(dict(floor=r,peak=peak,relative=relative,max_step_fraction=step))
            require(relative<LIMIT and values.index(peak)==len(ANGLES)//2 and
                    np.all(np.diff(values[:len(ANGLES)//2+1])>0) and
                    np.all(np.diff(values[len(ANGLES)//2:])<0),"motion spike or peak drift")
    require(all(a["peak"]>b["peak"] and a["max_step_fraction"]>b["max_step_fraction"]
                for a,b in zip(results,results[1:])), "floor controls insensitive")


def check(dest,report,images,truth):
    req = report["request"]
    require(len(images)==len(req["frames"]),"missing stability samples")
    for i,image in enumerate(images):
        if i not in req["negative_only"]:
            positive(image)
    report["storage"] = half_storage(images[0],images[1],.5)
    try:
        half_storage(images[0],images[2],1)
    except ValueError as e:
        report["unscaled_control"] = dict(reason=str(e),nonfinite=int((~np.isfinite(images[2])).sum()),
                                          peak=str(images[2][0,0,0]))
    else:
        raise ValueError("half target accepted out-of-range radiance")
    require(np.array_equal(images[0][:5],np.broadcast_to(images[0][0],images[0][:5].shape))
            and abs(images[0][5,0,0]/images[0][4,0,0]-1)<.0001
            and images[0][5,0,0]<images[0][4,0,0],"roughness floor discontinuity")
    for sign,index in ((1,3),(-1,4)):
        # Ascending small positive incidence, then the same negative cosines.
        start = 1 if sign==1 else 10
        dark = 10 if sign==1 else 1
        require(not images[index][:,0,:3].any() and not images[index][:,dark:dark+9,:3].any(),
                "light below the horizon")
        approach = images[index][:,start:start+5,:3]
        require((np.diff(approach,axis=1)>=0).all() and (approach[:,0]<1e-6).all(),
                "spike near the light horizon")
    failed = []
    stats = {}
    errors = []
    diagnostic = req["diagnostics"]
    for i,z in enumerate(GRAZING):
        flags = images[diagnostic+i][:,0,:3]
        require((flags==[0,0,int(z<.5e-6)]).all(),"missing degenerate half-vector diagnostic")
        require((images[5+i][0,0,0]==0)==(z<.5e-6), "degenerate half-vector response")
    with (dest/"stability.csv").open("x") as f:
        writer = csv.writer(f)
        writer.writerow(["index","view_z","light_x","row","roughness","metallic","column","nx","nz",
                         "R","G","B","ref_R","ref_G","ref_B","peak_scaled_error"])
        for i,ref in enumerate(truth):
            if i==2:
                continue
            actual = images[i][:,:,:3]/req["frames"][i]["scale"]
            error = abs(actual-ref)/np.maximum(.01,ref)
            errors.append(error)
            for j,row in enumerate(req["materials"]):
                score = stats[f"{i}-{j}"] = metrics(actual[j:j+1],ref[j:j+1])
                if max(value["nrms"] for value in score.values())>LIMIT or error[j].max()>LIMIT:
                    failed.append([i,j,int(np.argmax(error[j].max(axis=1))),float(error[j].max())])
                for k,n in enumerate(req["normals"]):
                    writer.writerow([i,req["frames"][i]["view"][2],req["frames"][i]["light"][0],
                                     j,*row[:2],k,n[0],n[2],*actual[j,k],*ref[j,k],max(error[j,k])])
    save(dest/"stability-regions.json",stats)
    picture = np.concatenate(errors)
    write_exr(dest/"stability-scaled-error.exr",picture)
    write_png(dest/"stability.png",np.uint8(np.repeat(np.repeat(
        np.clip(picture/LIMIT,0,1)**.4,3,axis=0),12,axis=1)*255+.5))
    report["peak_scaled_error"] = float(picture.max())
    report["peak_nrms"] = max(v["nrms"] for row in stats.values() for v in row.values())
    report["regions"] = len(stats)
    report["failed"] = failed
    require(not failed, f"stability mismatch {failed[:5]}")
    check_motion(dest,report,images)


def measure(dest,report):
    from floor_precision import check as precision
    images = swatches(dest,report)
    require(report["host"].get("invalid_normals")==report["request"]["invalid_normals"],
            "invalid normal controls missing")
    precision(dest,report)
    check(dest,report,images,reference(dest,report))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run_id")
    p.add_argument("--basis",required=True)
    p.add_argument("--package",required=True)
    p.add_argument("--device",default="Apple M3 Max")
    a = p.parse_args()
    sources = [*SWATCH,HERE/"stability.py",HERE/"test_stability.py",HERE/"floor_precision.py",HERE/"test_floor_precision.py",
               REF/"direct.cpp",REF/"floor.cpp",REF/"brdf.h",REF/"quadrature.h"]
    sys.exit(experiment(a.run_id,"M2-T07","BRDF-04","stability.json",sources,cases(a),measure,level="E3"))
