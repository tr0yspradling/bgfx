"""Build the public Metal sample against one verified package and recover scene-linear samples."""

from pathlib import Path
import re
import shutil
import struct
import tempfile

import numpy as np
from experiment import BGFX, ENV, location, read_json, require, run_command, sha256
from programs import compile_programs, stage_programs, verify_programs
from renderer_macos import hardware
from sample_macos import build_sample, validate_host

HERE = Path("tests/pbr/m2")
SHADERS = Path("shaders/pbr")
SOURCES = ["include/bgfx/pbr.h","src/bgfx.cpp","src/pbr.cpp","src/pbr","tests/pbr/common/programs.py",
           "tests/pbr/common/sample_macos.py","tests/pbr/m1/renderer_macos.py",
           "tests/pbr/common/readback.h","examples/pbr-common/metal_host.h",
           "examples/pbr-common/programs.h",HERE/"images.py", HERE/"metal_test.py", SHADERS]
SWATCH = [*SOURCES,HERE/"swatch.mm","tests/pbr/m1/shaders"]
MODES = ("combined","direct","diffuse","specular","normal","base","inputs","basis","diagnostics",
         "direct_ss","direct_ms","environment","env_diffuse","env_ss","env_ms","env_specular")
VARIANTS = ("surface","linear","swapped","narrow")


def surface(fragment=None, defines=()):
    return (SHADERS/"vs_surface.sc", fragment or SHADERS/"fs_surface.sc",
            SHADERS/"varying.def.sc",list(defines))


def controls(dest):
    # No deliberate defects or conditional test hooks in the shipping shader.
    src = (SHADERS/"fs_surface.sc").read_text()
    m1 = Path("tests/pbr/m1/shaders")
    pairs = {"surface":surface(), "textured":(m1/"vertex.sc",m1/"textured.sc",m1/"varying.def.sc",[])}
    for name,before,after in [("linear","float alpha = roughness * roughness;","float alpha = roughness;"),
                              ("swapped","data.bg","data.gb"),
                              ("narrow","float alpha = roughness * roughness;",
                               "float trial = max(.04, authored.y); float alpha = trial * trial;")]:
        require(src.count(before)==1, f"unavailable defect injection {name}")
        path = dest/f"{name}.sc"
        path.write_text(src.replace(before,after))
        pairs[name] = surface(path)
    bad = src.replace("SAMPLER2D(s_pbrBase, 0);","SAMPLERCUBE(s_pbrBase, 0);")
    bad = bad.replace("texture2D(s_pbrBase, v_uv)","textureCube(s_pbrBase, vec3(v_uv,1.0))")
    require("SAMPLERCUBE(s_pbrBase" in bad and "textureCube(s_pbrBase" in bad, "cube mutation missing")
    path = dest/"dimension-control.sc"
    path.write_text(bad)
    pairs["dimension-control"] = surface(path)
    return pairs


def basis_for(request):
    folder = location("M2",request["basis"])
    record = read_json((folder/"basis.json").read_bytes())
    path = folder/"table.bin"
    req = record["request"]
    require(record["task"]=="M2-T04" and record["run"]==request["basis"] and record["result"]=="pass"
            and req["size"]==256 and req["samples"]==32768 and req["layout"]=="sqrt"
            and sha256(path)==record["payloads"][0] and path.stat().st_size==256*256*16,
            "expected validated v2 256-square sqrt RGBA32F table")
    return path


def prepare(dest,report,source,specs):
    req = report["request"]
    require(re.fullmatch("[a-zA-Z0-9_-]{1,64}",req["package"]), "invalid package name")
    report["numpy"] = np.__version__
    report["hardware"] = hardware(req["device"])
    build_sample(dest,BGFX/".build/pbr"/req["package"],source,report)
    compile_programs(dest,report["package"]["build_id"],specs,report)
    table = basis_for(req)
    report["basis_manifest_sha256"] = sha256(table.with_name("basis.json"))
    report["table_sha256"] = sha256(table)
    shutil.copyfile(table,dest/"table.bin")
    require(report["table_sha256"] == sha256(dest/"table.bin"), "basis changed")


def stage(dest,cwd,report):
    env = {**ENV,**stage_programs(dest,cwd,report)}
    for name,key in [("probe","probe_sha256"),("table.bin","table_sha256")]:
        shutil.copy2(dest/name,cwd/name)
        require(sha256(cwd/name)==report[key],f"staged {name} differs")
    return env


def check_host(doc,report):
    validate_host(doc,report)
    verify_programs(doc,report)
    require(doc["caps"]["rgba32f"] & 0x1001 == 0x1001, "missing float target support")
    require(len(doc["before"])==11 and doc["before"]==doc["after"], "resource count mismatch")


def frame(mode,view=(0,0,1),light=(0,0,1),lux=(1,1,1),scale=1,half=False,variant="surface"):
    return dict(mode=mode,view=view,light=light,lux=lux,scale=scale,half=half,variant=variant)


def swatches(dest,report):
    req = report["request"]
    prepare(dest,report,HERE/"swatch.mm",controls(dest))
    series = req["frames"]
    w,h = len(req["normals"]),len(req["materials"])
    with (dest/"swatches.bin").open("xb") as out:
        out.write(struct.pack("<3I",w,h,len(series)))
        for n in req["normals"]:
            out.write(struct.pack("<3f",*n))
        for m in req["materials"]:
            out.write(struct.pack("<7f",*m))
        for f in series:
            out.write(struct.pack("<4I13f",VARIANTS.index(f["variant"]),MODES.index(f["mode"]),
                                  int(f["half"]),int(f.get("compensated",False)),*f["view"],*f["light"],
                                  *f["lux"],f["scale"],*f.get("sky",(0,0,0))))
    report["swatches_sha256"] = sha256(dest/"swatches.bin")
    with tempfile.TemporaryDirectory(prefix="pbr-linear-") as temp:
        cwd = Path(temp).resolve()
        env = stage(dest,cwd,report)
        shutil.copy2(dest/"swatches.bin",cwd/"swatches.bin")
        try:
            doc = read_json(run_command(dest,report,"metal",["./probe"],cwd=cwd,env=env))
        finally:
            if (cwd/"pixels.bin").exists():
                shutil.copy2(cwd/"pixels.bin",dest/"pixels.bin")
        require(sha256(cwd/"table.bin")==report["table_sha256"] and
                sha256(cwd/"swatches.bin")==report["swatches_sha256"], "changed probe input")
    report["host"] = doc
    check_host(doc,report)
    require(doc.get("uniform_collision_rejected") is True and doc.get("wrong_program_rejected") is True
            and doc.get("wrong_dimension_rejected") is True,
            "incompatible lighting shader or uniform name accepted")
    require(len(series)==len(doc["reads"]), "missing readback")
    report["pixels_sha256"] = sha256(dest/"pixels.bin")
    images = []
    with (dest/"pixels.bin").open("rb") as data:
        for f,(finish,current,count,generation) in zip(series,doc["reads"]):
            size = 2 if f["half"] else 4
            require(finish==current and current in doc["frame_ids"] and count==w*h*4*size and generation>0,
                    "incomplete read or wrong mip")
            rgba = np.frombuffer(data.read(count),dtype=f"<f{size}").astype(float).reshape(h,w,4)
            images.append(rgba)
        require(not data.read(1),"unexpected pixels")
    return images
