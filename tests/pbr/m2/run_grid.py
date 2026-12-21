"""Build example 58, replay its fixed poses, or open a previously verified sample."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

from experiment import BGFX, build, experiment, location, read_json, require, run_command, sha256
from grid_cases import check_capture, VIEWS, MODES, PAINT
from metal_test import HERE, SOURCES, check_host, prepare, stage, surface

EXAMPLE = Path("examples/58-pbr-materials")
REF = Path("tests/pbr/reference")


def display_specs():
    return {name:(EXAMPLE/"vs_screen.sc",EXAMPLE/f"fs_{name}.sc",EXAMPLE/"screen.def.sc",[])
            for name in ("resolve","display")}


def verify_sample(dest,report):
    shapes = build(dest,report,"shapes",[HERE/"shapes.cpp"],flags=["-Iinclude"])
    run_command(dest,report,"shapes",[shapes])
    labels = build(dest,report,"labels",[HERE/"type_test.mm"],flags=["-fobjc-arc"],
                   libs=["-framework","Cocoa","-framework","QuartzCore"])
    run_command(dest,report,"labels",[labels])
    prepare(dest,report,EXAMPLE/"materials_macos.mm",dict(**display_specs(),surface=surface(defines=['PBR_GEOMETRY=1']),
            card=(EXAMPLE/"vs_screen.sc",EXAMPLE/"fs_card.sc",EXAMPLE/"screen.def.sc",[])))
    with tempfile.TemporaryDirectory(prefix="pbr-grid-") as temp:
        cwd = Path(temp).resolve()
        env = stage(dest,cwd,report)
        doc = read_json(run_command(dest,report,"metal",["./probe","--capture"],cwd=cwd,env=env))
        report["host"] = doc
        check_host(doc,report)
        check_capture(dest,cwd,report)


def demo(dest,task,filename):
    doc = read_json((dest/filename).read_bytes())
    require(doc["result"]=="pass" and doc["task"]==task,"select a verified run")
    with tempfile.TemporaryDirectory(prefix="pbr-grid-") as temp:
        cwd = Path(temp).resolve()
        env = stage(dest,cwd,doc)
        return subprocess.call(["./probe","--demo"],env=env,cwd=cwd)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run_id")
    p.add_argument("--basis")
    p.add_argument("--package")
    p.add_argument("--device",default="Apple M3 Max")
    p.add_argument("--demo",action="store_true")
    args = p.parse_args()
    if args.demo:
        sys.exit(demo(location("M2",args.run_id),"M2-T06","grid.json"))
    if not args.package or not args.basis:
        p.error("use --package and --basis to build")
    req = dict(vars(args),size=[1920,1280],super_sample=2,focal_pixels=3800,eye=[0,0,0],paint=PAINT,
               world_units="meters",camera="-Z",includes=["11x11","Lambert .18","roughness","detail"],
               clips=[.05,50],transfer="sRGB",tone="luminance Y/(1+Y), gray-axis gamut compression",
               roughness="column / 10",metallic="row / 10",sample_centers="2x2 regular",repeats=10,
               orbit_degrees_s=24,seed=None,background="transparent in HDR",
               exposure=1,illuminance="pi lx",jitter=False,views=VIEWS,modes=MODES,scattering="single")
    src = [*SOURCES,EXAMPLE,HERE/"shapes.cpp",HERE/"type_test.mm",HERE/"grid_cases.py",HERE/"test_grid.py",
           HERE/"run_grid.py",HERE/"grid_reference.py",REF/"grid.cpp",REF/"brdf.h",REF/"quadrature.h"]
    sys.exit(experiment(args.run_id,"M2-T06","BRDF-04","grid.json",src,req,verify_sample,level="E3"))
