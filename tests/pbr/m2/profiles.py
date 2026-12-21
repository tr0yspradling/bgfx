"""M2-T06 normal-incidence specular profiles for unit white conductors."""

import argparse
import csv
import math
import sys

import numpy as np
from experiment import experiment, require, sha256
from images import metrics
from metal_test import HERE, SWATCH, frame, swatches

LIMIT = .02
ROWS = [0,.06,.08] + [i/10 for i in range(1,11)]


def angles():
    # Relative angular spacing near the floor, dense absolute spacing
    # across broader lobes. Never interpolate across the horizon jump.
    side = sorted(set(np.geomspace(.001,89.99,768).tolist()+[i/4 for i in range(1,361)]+[91.,105.]))
    return [-t for t in reversed(side)]+[0.]+side


def normal(t):
    return (math.sin(math.radians(t)),0,0 if abs(t)==90 else math.cos(math.radians(t)))


def reference(r,t):
    # With L=V=H and F=1, the projected cosine cancels the corresponding
    # correlated visibility factor. Incident pi cancels the NDF's pi.
    if abs(t)>=90:
        return 0.
    a2 = max(r,.06)**4
    x = math.radians(t)
    c2, s2 = math.cos(x)**2, math.sin(x)**2
    return a2/(4*(s2+a2*c2)**2*math.sqrt(c2+a2*s2))


def profile(x,y):
    lit = [(t,float(value)) for t,value in zip(x,y) if abs(t)<90]
    location,peak = max(lit,key=lambda pair:(pair[1],-abs(pair[0])))
    require(peak>0,"missing highlight")
    center = lit.index((location,peak))

    def crossing(side):
        for (a,p),(b,q) in zip(side,side[1:]):
            if q<=peak/2:
                return a+(b-a)*(peak/2-p)/(q-p)
        return None

    left = crossing(lit[center::-1])
    right = crossing(lit[center:])
    missing = "both" if left is None and right is None else (
        "left" if left is None else "right" if right is None else None)
    return dict(location=location,peak=peak,left=left,right=right,boundary=missing,
                width=None if missing else right-left,minimum=min(v for _,v in lit))


def compare(x,observed,expected):
    ref, test = profile(x,expected), profile(x,observed)
    failures = []
    if abs(test["peak"]/ref["peak"]-1)>LIMIT:
        failures.append("peak")
    if test["boundary"]!=ref["boundary"] or (
            ref["width"] is not None and abs(test["width"]/ref["width"]-1)>LIMIT):
        failures.append("width")
    if ref["minimum"]/ref["peak"]>1-1e-12:
        # A flat lit hemisphere has no distinguished peak angle.
        if test["minimum"]/test["peak"]<1-LIMIT:
            failures.append("flat")
        test["location"] = ref["location"] = None
    elif abs(test["location"]-ref["location"])>LIMIT*(ref["width"] or 180):
        failures.append("location")
    return dict(reference=ref,observed=test,failures=failures)


def cases(args):
    x = angles()
    return dict(vars(args),angles_deg=x,normals=[normal(t) for t in x],
                materials=[(r,1,1,1,1,1,0) for r in ROWS],
                frames=[frame("specular",lux=(math.pi,)*3,variant=k) for k in ("surface","linear")],
                scattering="single",limit=LIMIT,
                location="closest tied peak to zero, tolerance 2% FWHM or 3.6 degrees if censored",
                boundary="No half-peak crossing before the one-sided lit limit, +/-89.99 degrees",
                flat="no unique location, maximum relative range 2% on lit samples")


def measure(dest,report):
    x = report["request"]["angles_deg"]
    correct,linear = swatches(dest,report)
    lit = np.abs(x)<90
    for image in (correct,linear):
        require(np.isfinite(image).all() and (image>=0).all() and (image[:,:,3]==1).all(),
                "invalid sample or missing coverage")
        require(not image[:,~lit,:3].any(),"unlit response")
    report.update(rows=[],failed=[],peak_nrms=0.,linear_rejected=[])
    path = dest/"profiles.csv"
    with path.open("x") as out:
        writer = csv.writer(out)
        writer.writerow(["r","angle_deg","reference","R","G","B","linear_R","linear_G","linear_B"])
        for i,r in enumerate(ROWS):
            expected = np.array([reference(r,t) for t in x])
            truth = np.repeat(expected[:,None],3,axis=1)
            values,mutant = correct[i,:,:3],linear[i,:,:3]
            for j,t in enumerate(x):
                writer.writerow([r,t,expected[j],*values[j],*mutant[j]])
            stats = metrics(values[None],truth[None],lit[None])
            record = dict(roughness=r,channels={})
            report["rows"].append(record)
            for c,name in enumerate("RGB"):
                result = compare(x,values[:,c],expected)
                result["metrics"] = stats[name]
                result["linear"] = compare(x,mutant[:,c],expected)
                record["channels"][name] = result
                error = stats[name]["nrms"]
                report["peak_nrms"] = max(report["peak_nrms"],error)
                if error>LIMIT:
                    result["failures"].append("nrms")
                if result["failures"]:
                    report["failed"].append([r,name,result["failures"]])
                if {"peak","width"}.issubset(result["linear"]["failures"]):
                    report["linear_rejected"].append([r,name])
    report["profiles_csv_sha256"] = sha256(path)
    require(all([.5,c] in report["linear_rejected"] for c in "RGB"),
            "linear roughness mutation escaped peak or width check")
    require(not report["failed"],f"profile mismatch {report['failed'][:4]}")
    for c in "RGB":
        rows = [row["channels"][c]["observed"] for row in report["rows"]]
        require(rows[0]==rows[1],"roughness floor mismatch")
        require(all(a["peak"]>b["peak"] for a,b in zip(rows[1:],rows[2:])),"peak reversal")
        widths = [row["width"] for row in rows[1:] if row["width"] is not None]
        require(all(a<b for a,b in zip(widths,widths[1:])),"width reversal")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--basis",required=True)
    parser.add_argument("--package",required=True)
    parser.add_argument("--device",default="Apple M3 Max")
    args = parser.parse_args()
    sources = [*SWATCH,HERE/"profiles.py",HERE/"test_profiles.py"]
    sys.exit(experiment(args.run_id,"M2-T06","BRDF-04","profiles.json",sources,cases(args),measure,level="E3"))
