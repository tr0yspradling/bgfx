"""M2-T02. Independently converge angular coefficients, averages and white furnace lobes."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import math
from pathlib import Path
import sys

from experiment import build, experiment, finite, require, run_command, save

ROOT = Path("tests/pbr/reference")
ROUGH = (0,.05999,.06,.06001,.08,.13,.23,.36,.48,.5,.72,.85,1)
VIEWS = (0,1e-10,1e-8,.0001,.001,.003,.01,.05,.12,.25,.5,.6,.85,1)
SECOND = [(r,v) for r in (.06,.13,.48,.85,1) for v in (.001,.01,.25,.6,1)]
SEEDS = (37191,193871)
BUDGET = 2.5e-5
LEVELS = (262144,524288,1048576,2097152)
COLORS = (0,.04,.18,.22,.55,.93,1)
METALS = (0,.37,1)


def convergence(history):
    require(len(history) >= 3, "need two successive refinements")
    for i,(n,a,b) in enumerate(history):
        require(n == 262144 << i, "sample count or doubling")
        finite(a)
        finite(b)
    # Include the last two changes of both replicates and their discrepancy.
    error = max(abs(x[k]-y[k]) for x,y in zip(history[-3:-1],history[-2:]) for k in (1,2))
    error = max(error, abs(history[-1][1]-history[-1][2]))
    require(error < BUDGET, f"unresolved integral: {history}")
    return error


def check_lobes(color, metal, full, ss, ms, diffuse, symbolic):
    require(min(finite(x) for x in (ss,ms,diffuse,symbolic)) >= 0, "negative lobe")
    total = ss+ms+diffuse
    require(total <= 1.002 and symbolic <= 1.002 and abs(total-symbolic) <= BUDGET, "energy mismatch")
    require(full or ms == 0, "compensation in single-scatter mode")
    require(metal != 1 or diffuse == 0, "diffuse conductor")
    if color == 1 and (full or metal == 0):
        require(abs(total-1) <= BUDGET, "unit reflector")
    if color < 1:
        require(total < 1, "lost absorption")
    return total


def decode(text):
    records = {}
    furnace = {(v,c,m,k) for v in VIEWS if v > 0 for c in COLORS for m in METALS for k in (0,1)}
    directions = set(VIEWS)
    for line in text.splitlines():
        label,*tokens = line.split()
        data = [finite(float(x)) for x in tokens]
        if label == "average":
            a,b = data
            require("mean" not in records, "duplicate average")
            records["mean"] = (a,b)
        elif label == "direction":
            v,a,b,lambert,angle = data
            require(v in directions and abs(lambert-1)<1e-4 and abs(angle-2*math.pi)<.001,
                    f"bad angular measure {data}")
            directions.remove(v)
            records[("d",v)] = (a,b)
        else:
            require(label=="lobes", "unknown column")
            v,c,m,k,ss,ms,d,sym = data
            cell = (v,c,m,k)
            require(cell in furnace, f"unexpected furnace cell {cell}")
            furnace.remove(cell)
            total = check_lobes(c,m,k,ss,ms,d,sym)
            records[("f",*cell)] = (ss,ms,d,total,sym)
            continue
        require(min(a,b)>=0 and 0 < a+b <= 1+1e-9, f"invalid directional reflectance {a},{b}")
    require(not directions and not furnace and "mean" in records, "missing observations")
    return records


def secondary(dest,report):
    incoming = build(dest,report,"incoming",[ROOT/"incoming.cpp"])
    inp = dest/"incident.in"
    inp.write_text("".join(f"{r} {v}\n" for r,v in SECOND))
    result = run_command(dest,report,"incident",[incoming],stdin=inp)
    labels = (dest/"incident.stderr").read_text().splitlines()
    require("controls=pass" in labels[0] and "missing_cosine=" in labels[0], "incoming measure control")
    records = {}
    require(len(result.splitlines()) == len(SECOND), "coverage of second method")
    for key,line in zip(SECOND,result.splitlines()):
        a,b,n = line.split()
        require(int(n) >= sum(LEVELS[:3]), "inadequate secondary integration")
        records[key] = (finite(float(a)),finite(float(b)))
    return records


def measure(dest,report):
    for mode in ("release","sanitize"):
        binary = build(dest,report,"normalization-"+mode,[ROOT/"test_quadrature.cpp"],mode=mode)
        checks = run_command(dest,report,"checks-"+mode,[binary]).splitlines()
        require(len(checks)==272 and all(row.endswith("\tpass") for row in checks), "angular controls")
    backup = secondary(dest,report)
    tool = build(dest,report,"integrate",[ROOT/"integration.cpp"])
    inp = dest/"views.in"
    inp.write_text("\n".join(map(str,VIEWS))+"\n")

    def run(key):
        index,trial,level = key
        label = f"row-{index}-{trial}-{level}"
        raw = run_command(dest,report,label,[tool,str(ROUGH[index]),str(SEEDS[trial]),str(level)],stdin=inp)
        try:
            return key,decode(raw)
        except ValueError as exc:
            raise ValueError(f"{label} {exc}") from exc

    schedule = [(i,t,k) for i in range(len(ROUGH)) for t in (0,1) for k in range(len(LEVELS))]
    with ThreadPoolExecutor(max_workers=5) as pool:
        grids = dict(pool.map(run,schedule))
    peak = (0,None)
    worst = (0,None)
    residual = (0,None)
    energy = (0,None)
    cross = []
    rows = []
    channels = []
    for i,r in enumerate(ROUGH):
        data = grids[i,0,0]
        averaged = {}
        for cell,values in data.items():
            means,changes = [],[]
            for component in range(len(values)):
                series = [(n,grids[i,0,j][cell][component],grids[i,1,j][cell][component])
                          for j,n in enumerate(LEVELS)]
                try:
                    error = convergence(series)
                except ValueError as exc:
                    raise ValueError(f"r={r} cell={cell}, component={component}: {exc}") from exc
                if error > worst[0]:
                    worst = (error,[r,cell,component])
                changes.append(error)
                means.append(sum(series[-1][1:])/2)
            averaged[cell] = means
            if cell[0]=="f":
                v,c,m,k = cell[1:]
                channels.append([r,v,c,m,int(k),*means,max(changes)])
                ss,ms,d,total,symbolic = means
                if abs(total-symbolic)>residual[0]:
                    residual = (abs(total-symbolic),[r,v,c,m,int(k)])
                if total>energy[0]:
                    energy = (total,[r,v,c,m,int(k)])
            else:
                v = cell[1] if cell != "mean" else None
                rows.append(["directional" if v is not None else "average",r,v,*means,sum(means),*changes])
                if (r,v) in backup:
                    other = backup[r,v]
                    difference = max(abs(x-y) for x,y in zip(means,other))
                    require(difference<BUDGET, f"incoming and slope methods differ at {r},{v}")
                    cross.append([r,v,*means,*other,difference])
                    if difference>peak[0]:
                        peak = difference,[r,v]
        require(abs(sum(averaged["d",0])-1)<1e-9, "horizon normalization")
        for key in (0,1):
            h0,h1,h2 = (averaged["d",v][key] for v in (0,1e-10,1e-8))
            require(abs(h1-h0)<abs(h2-h0)<BUDGET, f"grazing limit {r},{key}")
        if r == 1:
            require(abs(sum(averaged["d",1])-(1-math.log(2)))<1e-8, "rough white")
            require(abs(sum(averaged["mean"])-4/3*(1-math.log(2)))<1e-8, "rough white average")
        if r <= .06:
            require(averaged["mean"] == grids_mean(grids,0,"mean"),"floor")
            for v in VIEWS:
                require(averaged["d",v] == grids_mean(grids,0,("d",v)),"floor direction")
    require(len(cross)==len(SECOND), "second method did not cover all cases")
    for path,title,contents in (
        ("integration.csv","kind roughness cosine A B E error_A error_B",rows),
        ("energy.csv","roughness cosine color metallic compensated ss ms diffuse total symbolic error",channels),
        ("incident.csv","roughness cosine A B incoming_A incoming_B maximum_absolute",cross)):
        with (dest/path).open("x",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(title.split())
            writer.writerows(contents)
    report.update(worst_uncertainty=worst,worst_crosscheck=peak,maximum_energy=energy,
                  worst_symbolic_difference=residual,angular_rows=len(rows),furnace_rows=len(channels),
                  secondary_cells=len(cross),controls=272)


def grids_mean(grids,i,cell):
    a,b=(grids[i,t,len(LEVELS)-1][cell] for t in (0,1))
    return [(x+y)/2 for x,y in zip(a,b)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    args=parser.parse_args()
    sources = ["tests/pbr/m2/run_integration.py",
               *(str(ROOT/name) for name in ("brdf.h","incoming.cpp","quadrature.h",
                                             "test_quadrature.cpp","integration.cpp"))]
    request = dict(roughness=ROUGH,cosines=VIEWS,colors=COLORS,metallic=METALS,compensation=[False,True],
        seeds=SEEDS,substreams="seed + 0..7 for independently jittered Gauss partitions",
        samples_per_integral=LEVELS,maximum_change=BUDGET,maximum_rho=1.002,
        uncertainty="max of last two successive changes per replicate and final replicate discrepancy",
        independent_incident_angles=SECOND,precision="double, contraction disabled",
        primary="half-vector slope quadrature with separate angular averages and integrated broad lobes",
        secondary="incoming zenith/azimuth quadrature, 4-point Gauss, sinh mapping around mirror")
    return experiment(args.run_id,"M2-T02","BRDF-02","reference.json",sources,request,measure)


if __name__=="__main__":
    sys.exit(main())
