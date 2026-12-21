"""M2-T04. Check the original directional baker against separately integrated cells and averages."""

import argparse
from array import array
import csv
import math
from pathlib import Path
import struct
import sys

from experiment import (BGFX, build, experiment, finite, location, read_json, require, run_command,
                        sha256, verify)
from sample_basis import ROUGH, VIEWS, LEVELS, SEEDS, BUDGET

SIZE = 256
ENTRY = 4*SIZE*SIZE
LIMITS = (0.0005,0.0005,0.0001,0.0001)
LOSS_LIMIT = .02
SOURCE = Path("tools/pbr-bake")
HEADER = ("roughness cosine reference_A reference_B reference_mean_A reference_mean_B "
          "A B mean_A mean_B abs_A abs_B abs_mean_A abs_mean_B relative_mean_deficit").split()


def interpolate(grid, r, v, layout):
    require(0<=finite(v)<=1 and 0<=finite(r)<=1 and layout in ("linear","sqrt"),"invalid lookup")
    x = (v if layout=="linear" else math.sqrt(v))*(SIZE-1)
    y = (max(.06,r)-.06)/.94*(SIZE-1)
    i,j = min(int(x),SIZE-2),min(int(y),SIZE-2)
    dx,dy = x-i,y-j
    def axis(row,k):
        offset=4*(row*SIZE+i)+k
        return (1-dx)*grid[offset]+dx*grid[offset+4]
    return tuple((1-dy)*axis(j,k)+dy*axis(j+1,k) for k in range(4))


def mean_weights(layout):
    # Integrate linear hat functions analytically on each interval. Use
    # x=v for the original grid and x=sqrt(v) for the second candidate.
    n=SIZE-1
    power=1 if layout=="linear" else 3
    weights=[0.]*SIZE
    for i in range(n):
        for k in range(power+1):
            c=math.comb(power,k)*i**(power-k)*(power+1)/n**(power+1)
            weights[i]+=c/((k+1)*(k+2))
            weights[i+1]+=c/(k+2)
    require(abs(sum(weights)-1)<1e-12,"mean measure")
    return weights


def float32(value):
    return struct.unpack("<f",struct.pack("<f",value))[0]


def check_grid(grid,layout):
    require(len(grid)==ENTRY and layout in ("linear","sqrt"),"dimension or layout")
    weights=mean_weights(layout)
    peak=0.
    for y in range(SIZE):
        start=y*SIZE*4
        mean=grid[start+2:start+4]
        require(sum(mean)<1,"unresolved average deficit")
        for i in range(start,start+4*SIZE,4):
            a,b,ma,mb=grid[i:i+4]
            require(0<=a<=1 and 0<=b<=1 and 0<=ma<=1 and 0<=mb<=1 and a+b<=1+1e-7
                    and float32(a+b)<=1 and ma==mean[0] and mb==mean[1],f"nonphysical grid entry {i//4}")
        for k in (0,1):
            integrated=math.fsum(grid[start+4*x+k]*w for x,w in enumerate(weights))
            peak=max(peak,abs(integrated-mean[k]))
    require(peak<8e-8,"wrong cosine-weighted average")
    return peak


def error_row(want,actual,normal=False):
    require(len(actual)==len(want)==4,"coefficient count")
    errors=tuple(abs(finite(a)-finite(b)) for a,b in zip(want,actual))
    require(all(d<=limit for d,limit in zip(errors,LIMITS)),"coefficient error")
    if normal:
        require(abs(sum(want[:2])-sum(actual[:2])) <= LOSS_LIMIT*(1-sum(want[:2])),
                "normal incidence deficit")
    return errors


def reference(run_id):
    folder=location("M2",run_id)
    path=folder/"reintegration.json"
    doc=read_json(path.read_text())
    verify(BGFX,folder/"sources.zip",doc["archive"])
    require(doc["task"]=="M2-T04" and doc["result"]=="pass" and doc["uncertainty"]<BUDGET
            and doc["request"]["samples"]==list(LEVELS) and doc["request"]["seeds"]==list(SEEDS),
            "unverified reference")
    values={}
    for r,v,a,b,da,db in doc["records"]:
        require((r,v) not in values and min(a,b)>=0 and a+b<=1+1e-9 and 0<=max(da,db)<BUDGET,"bad reference")
        values[r,v]=(a,b)
    require(values.keys()=={(r,v) for r in ROUGH for v in [None,*VIEWS]},"reference grid incomplete")
    return values,sha256(path)


def metrics(grid,layout,ref):
    rows,failures=[],[]
    for r in ROUGH:
        for v in VIEWS:
            want=(*ref[r,v],*ref[r,None])
            actual=interpolate(grid,r,v,layout)
            error=tuple(abs(finite(a)-finite(b)) for a,b in zip(want,actual))
            relative_loss=abs(sum(actual[2:])-sum(want[2:]))/(1-sum(want[2:]))
            rows.append([r,v,*want,*actual,*error,relative_loss])
            try:
                error_row(want,actual,normal=v==1)
                require(relative_loss<=LOSS_LIMIT,"hemispherical loss")
            except ValueError as exc:
                failures.append([r,v,str(exc)])
    summary={}
    for index in range(10,15):
        worst=max(rows,key=lambda row:row[index])
        summary[HEADER[index]]=dict(value=worst[index],roughness=worst[0],cosine=worst[1])
    worst=max((abs(sum(row[2:4])-sum(row[6:8]))/(1-sum(row[2:4])),row[0])
              for row in rows if row[1]==1)
    return rows,dict(errors=summary,normal_deficit_error=worst,failed=len(failures),first=failures[:8])


def grid_data(path,element="f"):
    data=array(element)
    data.frombytes(path.read_bytes())
    if sys.byteorder!="little":
        data.byteswap()
    require(len(data)==ENTRY,"unexpected data length")
    return data


def exercise_tool(dest,report,tool,count,layout):
    for name,n,mode,workers in (("few",4095,layout,4),("no-workers",4096,layout,0),
                                ("excess",1048577,layout,1),("unknown",4096,"bad",1)):
        target=dest/name
        run_command(dest,report,name,[tool,target,str(n),mode,str(workers)],expected=2)
        require(not target.exists(),"published invalid output")
    for workers,name in ((7,"table"),(3,"repeat")):
        path=dest/(name+".bin")
        log=run_command(dest,report,name,[tool,path,str(count),layout,str(workers)])
        fields=dict(item.split("=",1) for item in log.split())
        require(fields["samples"]==str(count) and fields["workers"]==str(workers)
                and fields["layout"]==layout and fields["seed"]=="0"
                and float(fields["grazing_delta"])<1e-6 and float(fields["max_E"])<=1+1e-12,
                "incorrect integration settings")
        report.setdefault("bakes",{})[name]=fields
        hashes=[sha256(path),sha256(str(path)+".f64")]
        require(hashes==report.setdefault("payloads",hashes),"nondeterministic table")
    path=dest/"table.bin"
    run_command(dest,report,"conflict",[tool,path,str(count),layout,"4"],expected=1)
    require(report["payloads"]==[sha256(path),sha256(str(path)+".f64")],"overwrote existing table")


def assess(dest,report):
    settings=report["request"]
    layout=settings["layout"]
    ref,digest=reference(settings["reference"])
    report.update(reference_sha256=digest)
    require(digest==settings["reference_sha256"],"changed comparison data")
    tool=build(dest,report,"basis",[SOURCE/"basis.cpp"])
    exercise_tool(dest,report,tool,settings["samples"],layout)
    raw=grid_data(dest/"table.bin.f64","d")
    packed=grid_data(dest/"table.bin")
    require(packed==array("f",raw),"incorrect quantization")
    report["peak_pack_error"]=max(abs(a-b) for a,b in zip(raw,packed))
    for label,grid in (("unquantized",raw),("packed",packed)):
        peak=check_grid(grid,layout)
        rows,summary=metrics(grid,layout,ref)
        report[label]=dict(summary,mean_consistency=peak)
        path=dest/("basis.csv" if label=="packed" else "unquantized.csv")
        with path.open("x",newline="") as stream:
            writer=csv.writer(stream)
            writer.writerow(HEADER)
            writer.writerows(rows)
    # Preserve the initially proposed 16-bit failure. A single nonphysical
    # average or vanished nonzero deficit is sufficient to reject this format.
    quantized=[]
    for i in range(0,ENTRY,4*SIZE):
        p=raw[i+2]+raw[i+3]
        h=sum(struct.unpack("<2e",struct.pack("<2e",raw[i+2],raw[i+3])))
        quantized.append([i//(4*SIZE),p,h,(1-h)/(1-p)])
    with (dest/"half.csv").open("x",newline="") as stream:
        writer=csv.writer(stream)
        writer.writerow(["row","average","half_average","relative_deficit"])
        writer.writerows(quantized)
    wrong_axis=metrics(packed,"sqrt" if layout=="linear" else "linear",ref)[1]["failed"]
    swapped=packed[:]
    swapped[0::4],swapped[1::4]=packed[1::4],packed[0::4]
    wrong_channel=metrics(swapped,layout,ref)[1]["failed"]
    report["negative_controls"]=dict(half_nonpositive_deficits=sum(x[2]>=1 for x in quantized),
                                     wrong_coordinates=wrong_axis,wrong_channels=wrong_channel)
    require(wrong_axis and wrong_channel and any(x[2]>=1 for x in quantized),
            "missed layout, precision or channel control")
    top=interpolate(packed,1,1,layout)
    report["rough_white"]=sum(top[:2])
    require(abs(report["rough_white"]-(1-math.log(2)))<.0005,"rough white normalization")
    require(report["packed"]["failed"]==report["unquantized"]["failed"]==0,
            "lookup errors exceed reference budget, see basis.csv")
    require(reference(settings["reference"])[1]==digest,"changed reference during bake")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--reference",required=True)
    parser.add_argument("--samples",type=int,required=True)
    parser.add_argument("--layout",choices=("linear","sqrt"),required=True)
    args=parser.parse_args()
    sources=[str(SOURCE/"basis.cpp"),str(SOURCE/"basis.h"),"tests/pbr/m2/run_basis.py",
             "tests/pbr/m2/sample_basis.py","tests/pbr/m2/run_integration.py"]
    request=dict(reference=args.reference,reference_sha256=reference(args.reference)[1],layout=args.layout,
        size=SIZE,samples=args.samples,method="visible GGX normals via spherical cap",seed=0,
        channels=["A","B","cosine_average_A","cosine_average_B"],absolute_limits=LIMITS,
        mean_deficit_relative=LOSS_LIMIT,normal_deficit_relative=LOSS_LIMIT,
        format="RGBA32F, little endian, row order, no transfer function")
    return experiment(args.run_id,"M2-T04","BRDF-02","basis.json",sources,request,assess)


if __name__=="__main__":
    sys.exit(main())
