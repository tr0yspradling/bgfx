"""M2-T05 native isolated lobe comparisons. All swatches are foreground samples."""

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
LOBE = ("combined","diffuse","specular")
COLOR = (0.71,0.38,0.16)
LUX = (math.pi,2.7,4.1)


def unit(deg):
    angle = math.radians(deg)
    return math.sin(angle),0,math.cos(angle)


def decode(c):
    x = c/255.
    return x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4


def linear(m):
    r,metal,*c = m
    if c[4]:
        return [r*73/255,metal*203/255,*[a*decode(b) for a,b in zip(c,[10,11,128])],c[3]*64/255]
    return m[:6]


def cases(args):
    angles = (-104,-89.9,-86,-78,-62,-40,-28,-19,-9,-4,-2,-.6,-.18,-.08,-.025,0,.025,.08,.18,.6,
              2,4,9,18,27,32,51,71,82,88.5,89.9,103)
    normals = [unit(x) for x in angles]+[(.6,.8,0),(.24,.32,math.sqrt(.84)),(-.28,.96,0)]
    mats = [(r,m,*COLOR,1,0) for r in (0,.06,.08,.13,.21,.35,.48,.64,.85,1) for m in (0,.45,1)]
    texel = (.81,.95,.7,.6,.8,.9,1)
    mats += [(1,1,1,1,1,1,0),(.34,0,0,0,0,1,0),(*linear(texel),0),texel]
    cameras = [(unit(0),unit(0)),(unit(0),unit(36)),(unit(-71),unit(71)),
               ((.6,.48,.64),(-.3,.4,math.sqrt(.75)))]
    frames = [frame(mode,v,l,LUX) for v,l in cameras for mode in LOBE]
    frames += [frame(mode,lux=LUX) for mode in ("direct","normal","base","inputs","basis","diagnostics")]
    frames += [frames[0]]*9
    frames += [frame("specular",lux=LUX,variant="linear"),frame("inputs",variant="swapped")]
    return dict(vars(args), normals=normals,materials=mats,frames=frames,cameras=cameras,
                scattering="single",orders=[128,256,512],limit=LIMIT,repeat_count=10)


def oracle(dest,report):
    req = report["request"]
    oracle_bin = build(dest,report,"reference",[REF/"direct.cpp"])
    inputs = dest/"samples.txt"
    samples = [[*linear(m)[:5],*n,*v,*l,*LUX] for v,l in req["cameras"]
               for m in req["materials"] for n in req["normals"]]
    np.savetxt(inputs,np.asarray(samples),fmt="%.17g")
    prior = None
    report["convergence"] = []
    for order in req["orders"]:
        path = f"reference-{order}"
        run_command(dest,report,path,[oracle_bin,"--order",str(order)],stdin=inputs)
        values = np.loadtxt(dest/(path+".stdout"))
        require(values.shape==(len(samples),9) and np.isfinite(values).all()
                and (values>=0).all() and not values[:,3:6].any(),"invalid single scatter reference")
        if prior is not None:
            error = float(np.max(abs(values-prior)/np.maximum(.01,np.abs(values))))
            report["convergence"].append(error)
            require(error<LIMIT/4,"reference refinements did not converge")
        prior = values
    values = values.reshape(len(req["cameras"]),len(req["materials"]),len(req["normals"]),9)
    return [term for row in values for term in (row[:,:,:3]+row[:,:,6:],row[:,:,6:],row[:,:,:3])]


def worst(stats):
    return max(v["nrms"] for v in stats.values())


def check(dest,report,images,truth):
    req = report["request"]
    total = len(truth)
    require(len(images)==len(req["frames"]) and total==12, "incomplete angular sweep")
    for i,image in enumerate(images):
        require(np.isfinite(image).all() and (image>=0).all(),f"invalid radiance {i}")
        if req["frames"][i]["mode"] not in ("base","basis"):
            require((image[:,:,3]==1).all(),f"missing geometry or wrong opacity {i}")
    require(all(np.array_equal(image,images[0]) for image in [images[12],*images[18:27]]),
            "direct-only or identical repeated still changed")
    rows = req["materials"]
    constant = lambda a: np.repeat(np.asarray(a)[:,None,:],len(req["normals"]),axis=1)
    expected = [linear(m) for m in rows]
    base = constant([m[2:] for m in expected])
    channels = constant([(m,r,max(.06,r)**2) for r,m,*_ in expected])
    normal = (np.asarray(req["normals"])+1)*.5
    report["inputs"] = dict(base=float(np.max(abs(images[14]-base))),
                            channels=float(np.max(abs(images[15][:,:,:3]-channels))),
                            normal=float(np.max(abs(images[13][:,:,:3]-normal))))
    swapped = float(np.max(abs(images[-1][:,:,:3]-channels)))
    wrong = worst(metrics(images[-2][:,:,:3],truth[2]))
    report["controls"] = dict(linear_alpha_nrms=wrong,swapped_channels=swapped)
    require(wrong>LIMIT and swapped>.1,"insensitive mutation")
    require(report["inputs"]["base"]<=.001 and report["inputs"]["channels"]<=2e-6
            and report["inputs"]["normal"]<=2e-6,"failed material decode")
    # The point-sampled four-tap interpolation must use square-root view coordinates.
    table = np.fromfile(dest/"table.bin","<f4").astype(float).reshape(256,256,4)
    def basis(x,y):
        x,y = min(255.,x*255),min(255.,max(0.,y*255))
        i,j = min(254,int(x)),min(254,int(y))
        a,b = x-i,y-j
        return ((1-a)*table[j,i]+a*table[j,i+1])*(1-b)+((1-a)*table[j+1,i]+a*table[j+1,i+1])*b
    want = np.asarray([[basis(math.sqrt(max(0,n[2])),(m[0]-.06)/.94) for n in req["normals"]] for m in expected])
    report["basis_max"] = float(np.max(abs(images[16]-want)))
    require(report["basis_max"]<=5e-6, "incorrect GPU lookup")
    radiance = np.concatenate([a[:,:,:3] for a in images[:total]])
    reference = np.concatenate(truth)
    write_exr(dest/"direct.exr",radiance)
    write_exr(dest/"direct-reference.exr",reference)
    diff = abs(radiance-reference)
    write_exr(dest/"direct-difference.exr",diff)
    # Per-channel absolute error relative to max(0.01,reference), white at 2%.
    error = diff/np.maximum(.01,reference)
    picture = np.uint8(255*np.clip(error/LIMIT,0,1)**.35+.5)
    write_png(dest/"direct-difference.png",np.repeat(np.repeat(picture,2,axis=0),16,axis=1))
    records = {}
    peak = ("",0)
    errors = []
    with (dest/"direct.csv").open("x") as f:
        writer = csv.writer(f)
        writer.writerow(["region","material","r","m","channel","nrms","mean","p95","max","dark_max",
                         "max_column","N.V","N.L","reference","observed"])
        for i,ref in enumerate(truth):
            test = images[i][:,:,:3]
            lit = np.array([min(np.dot(n,req["frames"][i]["view"]),np.dot(n,req["frames"][i]["light"]))>0
                            for n in req["normals"]])
            if np.any(test[:,~lit]!=0):
                errors.append(f"{i} unlit hemisphere")
            for y,m in enumerate(expected):
                key = f"{i//3}-{LOBE[i%3]}-{y}"
                stats = records[key] = metrics(test[y:y+1],ref[y:y+1])
                for c,(ch,data) in enumerate(stats.items()):
                    x = data["xy"][0]
                    n = req["normals"][x]
                    writer.writerow([key,y,*m[:2],ch,*[data[k] for k in ("nrms","mean","p95","max","dark_max")],
                                     x,np.dot(n,req["frames"][i]["view"]),np.dot(n,req["frames"][i]["light"]),
                                     ref[y,x,c],test[y,x,c]])
                    if data["nrms"]>peak[1]:
                        peak = (key+ch,data["nrms"])
                    if data["nrms"]>LIMIT:
                        errors.append(key+ch)
    save(dest/"regions.json",records)
    report.update(peak_nrms=peak,failed=errors,regions=len(records),max_absolute=float(diff.max()),
                  max_scaled_absolute=float(error.max()),repeat_max=0)
    require(not errors, f"linear direct comparison failed {errors[:6]} worst {peak}")


def measure(dest,report):
    from metal_test import basis_for
    for mode in ("debug","release","sanitize"):
        for name in ("lighting","float_frame"):
            step = f"{mode}-{name}"
            program = build(dest,report,step,[HERE/(name+".cpp"),"src/pbr.cpp"],mode=mode,
                            flags=["-DBGFX_CONFIG_PBR=1","-DBGFX_PBR_MOCK_DEVICE=1","-Iinclude","-x","objective-c++"])
            args = [basis_for(report["request"])] if name=="lighting" else []
            run_command(dest,report,step,[program,*args])
    truth = oracle(dest,report)
    check(dest,report,swatches(dest,report),truth)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run_id")
    p.add_argument("--basis",required=True)
    p.add_argument("--package",required=True)
    p.add_argument("--device",default="Apple M3 Max")
    a = p.parse_args()
    sources = [*SWATCH,HERE/"run_direct.py",HERE/"lighting.cpp",HERE/"float_frame.cpp",
               "tests/pbr/m1/mock_device.h",REF/"direct.cpp",REF/"brdf.h",REF/"quadrature.h"]
    sys.exit(experiment(a.run_id,"M2-T05","BRDF-03","direct.json",sources,cases(a),measure,level="E3"))
