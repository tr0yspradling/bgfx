"""M2-T04. Reintegrate selected grid cells and off-grid probes without accessing a baked table."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import math
import sys

from experiment import build, experiment, finite, require, run_command
from run_integration import convergence, LEVELS, ROOT, SEEDS, BUDGET

ROWS = (0,1,3,5,11,25,42,64,95,128,162,192,225,254,255)
COLS = (0,1,2,3,4,7,12,16,24,40,64,96,127,160,192,230,254,255)
ROUGH = sorted({.06+.94*j/255 for j in ROWS}|{.0601,.072,.08,.166,.48,.85})
VIEWS = sorted({(j/255)**power for j in COLS for power in (1,2)}|{.0001,.001,.003,.035,.11,.37,.62,.96})


def cells(text):
    result = []
    for line in text.splitlines():
        if line.startswith("direction "):
            v,a,b,lambert,angle = map(float,line.split()[1:])
            require(v==VIEWS[len(result)-1] and abs(lambert-1)<1e-4 and abs(angle-2*math.pi)<.001,
                    f"inconsistent angular measure {line}")
        elif line.startswith("average "):
            require(not result,"duplicate average")
            a,b = map(float,line.split()[1:])
        else:
            require(line.startswith("lobes "), "unknown output")
            continue
        require(min(finite(a),finite(b))>=0 and a+b<=1+1e-9, "nonphysical integral")
        result.append((a,b))
    require(len(result)==len(VIEWS)+1, "missing reference directions")
    return result


def measure(dest,report):
    tool = build(dest,report,"reference",[ROOT/"integration.cpp"])
    views=dest/"angles.in"
    views.write_text("\n".join(map(str,VIEWS))+"\n")
    rows = report["records"] = []

    def process(job):
        i,t,j=job
        raw=run_command(dest,report,f"grid-{i}-{t}-{j}",[tool,str(ROUGH[i]),str(SEEDS[t]),str(j)],stdin=views)
        return job,cells(raw)

    schedule=[(i,t,j) for i in range(len(ROUGH)) for t in range(2) for j in range(len(LEVELS))]
    with ThreadPoolExecutor(max_workers=6) as pool:
        runs=dict(pool.map(process,schedule))
    for i,r in enumerate(ROUGH):
        for key,v in enumerate([None,*VIEWS]):
            values,uncertainty=[],[]
            for k in (0,1):
                history=[(n,runs[i,0,j][key][k],runs[i,1,j][key][k]) for j,n in enumerate(LEVELS)]
                uncertainty.append(convergence(history))
                values.append(sum(history[-1][1:])/2)
            rows.append([r,v,*values,*uncertainty])
    report["uncertainty"]=max(max(row[-2:]) for row in rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    args=parser.parse_args()
    sources=["tests/pbr/m2/sample_basis.py","tests/pbr/m2/run_integration.py",
             *(str(ROOT/name) for name in ("brdf.h","quadrature.h","integration.cpp"))]
    request=dict(roughness=ROUGH,cosines=VIEWS,seeds=SEEDS,samples=LEVELS,limit=BUDGET,
                 columns=["roughness","cosine_or_null_for_average","A","B","uncertainty_A","uncertainty_B"])
    return experiment(args.run_id,"M2-T04","BRDF-02","reintegration.json",sources,request,measure)


if __name__=="__main__":
    sys.exit(main())
