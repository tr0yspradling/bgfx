"""Frozen, top-left drawable coordinates and independent checks for example 58."""

import math
from pathlib import Path
import numpy as np

from experiment import require, sha256
from images import write_png, write_exr

WIDTH, HEIGHT = 1920,1280
PAINT = [.82,.36,.10]
VIEWS = ["sphere-grid","grid-diffuse","grid-specular","grid-normals","grid-color","grid-inputs",
         "card-frontal","grid-rotated","grid-selected","grid-unlabelled","grid-repeat"]
REPEATS = ["grid-repeat"]+[f"grid-repeat-{i}" for i in range(2,10)]
VIEWS.extend(REPEATS[1:])
MODES = [0,2,3,4,5,6,0,0,6,0,0]+[0]*8


def read(path,display=False,ss=1):
    dtype = np.uint8 if display else np.float32
    image = np.fromfile(path,dtype=dtype).reshape(ss*HEIGHT,ss*WIDTH,4)
    if display:
        require((image[:,:,3]==255).all(), f"unexpected alpha in {path.name}")
        return image[:,:,[2,1,0]]
    require(np.isfinite(image).all() and image.min()>=0 and image[:,:,3].max()<=1, f"invalid pixels {path.name}")
    return image


def encoded(x):
    return np.where(x<=.0031308,x*12.92,1.055*x**(1/2.4)-.055)


def display_bytes(rgb,debug=False):
    rgb = np.asarray(rgb,np.float64)
    if not debug:
        y = np.sum(rgb*[.2126,.7152,.0722],axis=-1,keepdims=True)
        rgb = rgb/(1+y)
        gray = y/(1+y)
        high = rgb.max(axis=-1,keepdims=True)
        rgb = np.where(high>1,gray+(rgb-gray)*(1-gray)/np.maximum(high-gray,1e-30),rgb)
    return np.rint(255*encoded(np.clip(rgb,0,1)))


def check_card(scene,display,z):
    region = np.s_[1040:1100,1320:1410,:3]
    values = scene[region].astype(float)
    goal = .18*z
    ratio = float(np.max(abs(values-goal))/goal)
    difference = int(np.max(abs(display[region]-display_bytes([goal]*3))))
    require(ratio<=.01 and difference<=1, f"Lambert card failed {ratio} or display {difference}")
    return dict(expected=goal,measured=values[30,45].tolist(),peak_relative=ratio,display_delta=difference)


def check_grid_inputs(pixels):
    peak = 0.
    for i in range(11):
        for j in range(11):
            x,y = 157+98*j,211+91*i
            patch = pixels[y-18:y+18,x-18:x+18]
            delta = abs(patch-[i/10,j/10,max(.06,j/10)**2,1])
            peak = max(peak,float(delta.max()))
    require(peak<=2e-6,f"material grid mismatch {peak}")
    strip = pixels[877,1318:1824,1]
    require(strip[0]<.04 and strip[-1]>.94 and np.all(np.diff(strip)>=0)
            and np.max(np.diff(strip))<.006 and len(np.unique(strip))>300,
            f"roughness sweep incomplete {strip[0]} to {strip[-1]}")
    return dict(peak=peak,coverage=[float(strip[0]),float(strip[-1])],distinct=len(np.unique(strip)))


def check_capture(dest,cwd,report):
    from grid_reference import check_grid
    doc = report["host"]
    shots = doc["shots"]
    require(len(shots)==len(VIEWS) and [s["name"] for s in shots]==VIEWS
            and [s["mode"] for s in shots]==MODES and all(s["width"]==WIDTH and s["height"]==HEIGHT
               and s["ss"]==2 and s["ready"]==s["taken"] and s["taken"] in doc["frame_ids"]
               and s["lit_draws"]==123 and s["host_draws"]==3 for s in shots),"incomplete grid capture")
    for shot in shots:
        n = 2 if shot["name"]=="grid-normals" else 1
        require(shot["profile"]==[[1,2,124],[2,2,1],[3,0,n],[4,2,1]]
                and shot["taken"]==shot["submission"]+2,"unexpected native draw/read list")
        angle = 130 if shot["name"]=="grid-rotated" else 40
        tilt = 0 if shot["name"]=="card-frontal" else math.radians(36)
        target = [-math.sin(tilt)*math.cos(math.radians(angle)),math.sin(tilt)*math.sin(math.radians(angle)),
                  math.cos(tilt)]
        require(max(abs(np.array(shot["light"])-target))<=1e-7 and shot["azimuth"]==angle,
                "wrong directional source")
    captures = report["captures"] = {}
    primary = {}
    for name in VIEWS:
        raw,present = cwd/(name+".rgba32f"),cwd/(name+".bgra")
        image,display = read(raw),read(present,True)
        item = captures[name] = dict(hdr=sha256(raw),display=sha256(present))
        if name not in REPEATS:
            png = dest/(name+".png")
            write_png(png,display)
            item["png"] = sha256(png)
        if name in VIEWS[3:6]:
            path = dest/(name+".npz")
            np.savez_compressed(path,rgba=image)
            item["unmodified_sha256"] = sha256(path)
        if name in VIEWS[:3]:
            path = dest/(name+".exr")
            write_exr(path,image[:,:,:3])
            item["exr"] = sha256(path)
            primary[name] = image
        if name in ("sphere-grid","card-frontal"):
            item["card"] = check_card(image,display,1 if name=="card-frontal" else math.cos(math.radians(36)))
        if name=="grid-inputs":
            item["ramp"] = check_grid_inputs(image)
            require(np.max(abs(image[435,1570]-[.5,.4,.16,1]))<2e-6, "incorrect initial selection")
        if name=="grid-selected":
            require(np.max(abs(image[435,1570]-[.6,.5,.25,1]))<2e-6,"selection keys failed")
        if name=="grid-color":
            mask = image[182:1148,:1190,3]==1
            require(mask.sum()>580000 and np.max(abs(image[182:1148,:1190,:3][mask]-PAINT))<=2e-6,
                    "wrong base color or too few spheres")
        if name=="grid-unlabelled":
            fg = image[:,:,3]==1
            diff = abs(display_bytes(image[:,:,:3][fg])-display[fg])
            item["display_peak"] = float(diff.max())
            require(item["display_peak"]<=1, "tone curve, gamut or encoding mismatch")
        if name=="grid-rotated":
            delta = abs(image[:,:,:3]-primary["sphere-grid"][:,:,:3])
            item["changed"] = int((delta.max(axis=2)>.025).sum())
            require(item["changed"]>150000,"rotation did not move the lighting")
    first,hidden = captures["sphere-grid"],captures["grid-unlabelled"]
    require(first["hdr"]==hidden["hdr"] and first["display"]!=hidden["display"], "overlay leaked into HDR")
    require(all(first[k]==captures[n][k] for k in ("hdr","display") for n in REPEATS), "repeat drift")
    report["byte_identical_stills"] = 1+len(REPEATS)
    combined,diffuse,specular = primary.values()
    peak = float(np.max(abs(combined[:,:1200,:3]-diffuse[:,:1200,:3]-specular[:,:1200,:3])/
                        np.maximum(.01,combined[:,:1200,:3])))
    report["additivity"] = peak
    require(peak<2e-6,"lobe sum")
    full = cwd/"subsamples.rgba32f"
    normals = read(full,ss=2)
    report["normals_sha256"] = sha256(full)
    np.savez_compressed(dest/"subsamples.npz",rgba=normals)
    report["normals_archive_sha256"] = sha256(dest/"subsamples.npz")
    average = normals.reshape(HEIGHT,2,WIDTH,2,4).mean(axis=(1,3))
    require(np.max(abs(average-read(cwd/"grid-normals.rgba32f")))<3e-7,"2x2 resolve")
    check_grid(dest,report,normals,combined,diffuse,specular)
