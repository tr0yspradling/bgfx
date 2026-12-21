"""M2-T03. Check factors, sampled products and context lifetime through the public API."""
import argparse
import csv
from pathlib import Path
import sys

from experiment import BGFX, build, experiment, finite, require, run_command
from check_macos import FRAMEWORKS
from dev_macos import libraries, package_lock, verify_package

TOLERANCE = 2e-7
COLUMNS = ("r g b alpha metallic roughness effective ggx_alpha nx ny nz").split()
SOURCE = Path("tests/pbr/m2")
CORE = ["src/pbr.cpp","src/pbr","include/bgfx/pbr.h"]
MOCK = ["tests/pbr/m1/mock_device.h","tests/pbr/m1/context.cpp"]


def expected():
    def value(color, m, r, normal=(0,0,1)):
        return [*color,m,r,max(r,.06),max(r,.06)**2,*normal]
    base = [.8,.6,.4,.2]
    mapped = [.21404114048223255,.0031308049535603713,.0015479876160990713,.75]
    mixed = [x*y for x,y in zip(base,mapped)]
    tilt = (0,.6,.8)
    return {
        "opaque":value([1,1,1,1],1,1),
        "mixed":value(mixed,.68,.13,tilt),
        "dielectric":value(base,0,0),
        "low":value(base,0,.05999),
        "at":value(base,0,.06),
        "above":value(base,0,.06001),
        "factor":value(mapped,.85,.26),
        "mapped":value(mapped,.85,.26),
        "swapped":value(mixed,.208,.425,tilt),
        "large":value(base,.8,.5,tilt),
        "boundary":value([.003035269835488375,.003346535763899161,.21586050011389926,64/255],11/255,10/255),
    }


def compare(records):
    targets = expected()
    require(records.keys()==targets.keys(), "missing or extra material samples")
    peak=0
    for name,want in targets.items():
        require(len(records[name])==len(want),f"{name} data layout")
        for column,actual,target in zip(COLUMNS,records[name],want):
            error = abs(finite(actual)-target)
            require(error<=TOLERANCE,f"{name} {column} {actual} != {target}")
            peak=max(peak,error)
    return peak


@package_lock()
def measurements(dest,report):
    package = BGFX/".build/pbr"/report["request"]["package"]
    require(package.resolve()==package and package.parent==BGFX/".build/pbr","invalid package")
    manifest = verify_package(package)
    report["package"]={k:manifest[k] for k in ("commit","compatibility","build_id","sha256")}
    captures={}
    for mode in ("debug","release","sanitize","package"):
        if mode=="package":
            config=manifest["inputs"]["mode"]
            binary=build(dest,report,"package-products",[SOURCE/"texels.cpp"],
                         mode=config.lower(),
                         flags=["-DPBR_MATERIAL_PACKAGE", "-I",package/"include"],
                         libs=[*(package/path for path in libraries(config)),*FRAMEWORKS])
        else:
            def fixture(name,path):
                return build(dest,report,mode+"-"+name,[path,"src/pbr.cpp"],mode=mode,
                             flags=["-DBGFX_CONFIG_PBR=1","-DBGFX_PBR_MOCK_DEVICE=1","-Iinclude","-x","objective-c++"])
            context=fixture("context","tests/pbr/m1/context.cpp")
            require(run_command(dest,report,mode+"-context",[context])=="context lifecycle passed\n",
                    "M1 regression")
            program=fixture("lifetime",SOURCE/"material.cpp")
            checks = run_command(dest,report,mode+"-lifetime",[program]).splitlines()
            states = {key:outcome for key,outcome in (row.split("\t") for row in checks)}
            require(len(checks)==len(states)==75 and set(states.values())=={"pass"}
                    and states==report.setdefault("lifetime",states), "missing or failed material lifetime cases")
            binary=fixture("products",SOURCE/"texels.cpp")
        step=mode+"-products"
        raw=run_command(dest,report,step,[binary])
        require((dest/(step+".stderr")).read_text()=="74 invalid channel and normal inputs rejected\n",
                "negative channel tests")
        rows=list(csv.reader(raw.splitlines()))
        records = {row[0]:list(map(float,row[1:])) for row in rows}
        require(len(rows)==len(records),"duplicate case")
        report.setdefault("peak_absolute",{})[mode]=compare(records)
        captures[mode]=records
        require(records["mapped"] == records["factor"], "constant texture equivalence")
        try:
            compare(dict(records,mixed=records["swapped"]))
        except ValueError:
            pass
        else:
            raise ValueError("swapped metallic and roughness channels escaped detection")
    with (dest/"material-inputs.csv").open("x",newline="") as f:
        output=csv.writer(f)
        output.writerow(["configuration","case",*COLUMNS])
        for mode,records in captures.items():
            for name,row in records.items():
                output.writerow([mode,name,*row])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--package",required=True)
    args=parser.parse_args()
    sources=[*CORE,*MOCK,"tests/pbr/m1/package_id.py","tests/pbr/m1/check_macos.py",
             *(str(SOURCE/name) for name in ("material.cpp","texels.cpp","run_materials.py"))]
    request=dict(expected=expected(),package=args.package,seed=None,maximum_absolute=TOLERANCE,
        scope="single raw texels, CPU factors and normal, shader and sampler checks are separate",
        policy="opaque, reject invalid domains, preserve authored roughness, clamp evaluation at 0.06",
        channels="sRGB color before multiplication, linear alpha, linear data G roughness and B metallic",
        references=["Khronos glTF 2.0.1 sections 3.9 and 5.22","IEC 61966-2-1:1999 sRGB"])
    return experiment(args.run_id,"M2-T03","BRDF-03","materials.json",sources,request,measurements)


if __name__=="__main__":
    sys.exit(main())
