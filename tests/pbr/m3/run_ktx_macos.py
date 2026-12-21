"""ENV-02. Check GPU samples against the exact typed KTX1 payloads staged by this runner."""
import argparse
import os
import re
import stat
from pathlib import Path
import struct
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"m2"))
from experiment import BGFX, ENV, experiment, read_json, require, run_command, sha256
from programs import check_folder, compile_programs, verify_programs
from renderer_macos import hardware
from sample_macos import build_sample, validate_host

HERE = Path("tests/pbr/m3")
VERTEX = Path("tests/pbr/m1/shaders")
CASES = dict(specular=(256,256,7,6,4), source=(512,512,10,6,4), diffuse=(32,32,1,6,4),
             basis=(256,256,1,1,4), compact=(512,128,1,1,1))


def layout(name):
    w,h,count,faces,channels = CASES[name]
    scalar,size,internal = (0x140b,2,0x881a) if faces==6 else (0x1406,4,0x8814 if channels==4 else 0x822e)
    fmt = 0x1908 if channels==4 else 0x1903
    header = struct.pack("<12s13I", b"\xabKTX 11\xbb\r\n\x1a\n",0x04030201,scalar,size,fmt,internal,
                         fmt,w,h,0,0,faces,count,0)
    levels = [(faces,h>>i,w>>i,channels) for i in range(count)]
    return header, np.dtype(f"<f{size}"), levels


def length(name):
    header,dtype,levels = layout(name)
    return len(header)+sum(4+int(np.prod(shape))*dtype.itemsize for shape in levels)


def pattern(name):
    header,dtype,levels = layout(name)
    raw = bytearray(header)
    for level,shape in enumerate(levels):
        faces,h,w,c = shape
        a = np.empty(shape,dtype)
        y,x = np.ogrid[:h,:w]
        a[...,0] = .5+(y*w+x)*2.**-24 if faces==1 else 2.**np.arange(1,7)[:,None,None]
        if c==4:
            a[...,1] = level+.25
            a[...,2] = x/256
            a[...,3] = (y+1)/512
        raw.extend(struct.pack("<I",a[0].nbytes))
        raw.extend(a.tobytes())
    return bytes(raw)


def parse(name,raw):
    header,dtype,levels = layout(name)
    require(len(raw)==length(name) and raw.startswith(header), f"{name} extent or header")
    pos = len(header)
    result = []
    for level,shape in enumerate(levels):
        n = int(np.prod(shape))
        require(struct.unpack_from("<I",raw,pos)[0]==n*dtype.itemsize//shape[0], f"{name} level {level} size")
        a = np.frombuffer(raw,dtype,n,pos+4).reshape(shape)
        require(np.isfinite(a).all(), f"{name} level {level} nonfinite")
        result.append(a)
        pos += 4+a.nbytes
    return result


def check_points(sample,expected):
    require(sample.shape==expected.shape and np.array_equal(sample,expected), "wrong point sample")


def landmarks(a):
    # Center, left, right, top and bottom midpoints. At an edge each
    # incident face contributes half of its own boundary sample.
    a = a.astype(float)
    n = a.shape[1]
    middle = slice((n-1)//2,n//2+1)
    taps = np.stack([a[:,middle,middle].mean((1,2)), a[:,middle,0].mean(1),
                     a[:,middle,-1].mean(1), a[:,0,middle].mean(1), a[:,-1,middle].mean(1)],1)
    for f,i,g,j in [(0,1,4,2),(0,2,5,1),(0,3,2,2),(0,4,3,2),
                    (1,1,5,2),(1,2,4,1),(1,3,2,1),(1,4,3,1),
                    (2,3,5,3),(2,4,4,3),(3,3,4,4),(3,4,5,4)]:
        taps[f,i] = taps[g,j] = (taps[f,i]+taps[g,j])*.5
    return taps


def linear_probes(levels,index):
    return (landmarks(levels[index])+landmarks(levels[index+1]))*.5


def compare(dest,report,staged):
    doc = report["host"]
    reads = iter(doc["reads"])
    for name,levels in staged.items():
        path = dest/(name+".rgba")
        row = report["textures"][name]
        row.update(capture_sha256=sha256(path),points=[],midpoints=[])

        def read(shape,lod,linear=False):
            n = int(np.prod(shape[:-1]))*16
            ready,frame,count,level,filtered = next(reads, (None,)*5)
            require(ready==frame and frame in doc["frame_ids"] and count==n and level==lod
                    and filtered is linear, f"{name} invalid read at {lod}")
            raw = stream.read(n)
            require(len(raw)==n, "short capture")
            return np.frombuffer(raw,"<f4").reshape(-1,4)[:,:shape[-1]].reshape(shape)

        with path.open("rb") as stream:
            for i,expected in enumerate(levels):
                sample = read(expected.shape,i)
                check_points(sample,expected)
                if name=="specular" and i==1 and not report["request"]["directory"]:
                    # Compare the actual driver capture with two incorrect oracles.
                    wrong = expected.copy()
                    wrong[3] = expected[3,::-1]
                    row["rejected"] = []
                    for defect,control in [("flipped -Y",wrong),("wrong mip",levels[0][:,::2,::2])]:
                        try:
                            check_points(sample,control)
                        except ValueError:
                            row["rejected"].append(defect)
                        else:
                            raise ValueError(f"accepted {defect}")
                row["points"].append(dict(level=i,shape=list(sample.shape),max_abs=0))
            for i in range(len(levels)-1):
                expected = linear_probes(levels,i)
                sample = read(expected.shape,i+.5,True)
                require(np.isfinite(sample).all(), "nonfinite linear sample")
                error = np.abs(sample-expected)
                row["midpoints"].append(dict(lod=i+.5,center=float(error[:,0].max()),
                                             edge=float(error[:,1:].max())))
                # Allow half precision interpolation for the 16F cube.
                require(np.allclose(sample,expected,rtol=2**-10,atol=2**-24), f"{name} midpoint {i+.5}")
            if name=="specular":
                check_points(read(levels[-1].shape,8),levels[-1])
                row["lod8_matches_level6"] = True
            require(not stream.read(1), "trailing capture bytes")
    require(next(reads,None) is None, "extra readback")


def identity(directory,key,index):
    if directory is None:
        require(key is None and index is None, "digests require --directory")
        return []
    require(all(isinstance(x,str) and re.fullmatch("[0-9a-fA-F]{64}",x) for x in (key,index)),
            "--directory requires --key and --index-sha256 of 64 hex digits each")
    return [key.lower(),index.lower()]


def bounded(path,size):
    require(path.resolve(strict=True)==path.absolute(), f"redirected input {path}")
    fd = os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_size==size, str(path))
        raw = stream.read(size+1)
        require(len(raw)==size, str(path))
        return raw


def measure(dest,report):
    req = report["request"]
    expected = identity(req["directory"],req["key"],req["index_sha256"])
    if expected:
        index = dest/"environment.bin"
        index.write_bytes(bounded(Path(req["directory"])/index.name,436))
        require(sha256(index)==expected[1], "wrong index digest")
    staged = {}
    report["textures"] = {}
    for name in CASES:
        file = name+".ktx"
        if expected:
            raw = bounded(Path(req["directory"])/file,length(name))
        else:
            raw = pattern(name)
        staged[name] = parse(name,raw)
        (dest/file).write_bytes(raw)
        report["textures"][name] = dict(bytes=len(raw),sha256=sha256(dest/file))

    report["numpy"] = np.__version__
    report["hardware"] = hardware(req["device"])
    probe = build_sample(dest,BGFX/".build/pbr"/req["package"],HERE/"ktx_macos.mm",report)
    specs = {name:(VERTEX/"vertex.sc", HERE/"shaders/ktx.sc", VERTEX/"varying.def.sc",[f"CUBE={i}"])
             for i,name in enumerate(("plane","cube"))}
    compile_programs(dest,report["package"]["build_id"],specs,report)
    check_folder(dest/"metal",report)
    env = {**ENV,"PBR_PROGRAMS_SHA256":report["programs_sha256"]}
    doc = read_json(run_command(dest,report,"metal",[probe,*expected],cwd=dest,env=env))
    report["host"] = doc
    validate_host(doc,report)
    verify_programs(doc,report)
    require(doc["caps"]["rgba32f"] & 0x1001 == 0x1001, "missing float target support")
    require(len(doc["before"])==11 and doc["before"]==doc["after"], "resource count mismatch")
    for name,row in report["textures"].items():
        require(sha256(dest/(name+".ktx"))==row["sha256"], "input changed")
    if expected:
        require(doc.get("transaction")==["initial","payload","key","index","preserved","reloaded","retired"]
                and sha256(index)==expected[1], "environment replacement failure")
        prior = doc["prior_reads"]
        require(len(prior)==len(doc["reads"]) and all(
            ready==frame and frame in doc["frame_ids"] and frame<current[0] and metadata==current[2:]
            for (ready,frame,*metadata),current in zip(prior,doc["reads"])), "prior readback mismatch")
        for name in CASES:
            require(sha256(dest/(name+".prior.rgba"))==sha256(dest/(name+".rgba")), f"{name} reload mismatch")
    compare(dest,report,staged)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--package",choices=["Release"],required=True)
    parser.add_argument("--directory",type=lambda p:str(Path(p).absolute()))
    parser.add_argument("--key")
    parser.add_argument("--index-sha256")
    parser.add_argument("--device",default="Apple M3 Max")
    args = parser.parse_args()
    try:
        identity(args.directory,args.key,args.index_sha256)
    except ValueError as exc:
        parser.error(str(exc))
    sources = ["examples/pbr-common/environment_macos.h",HERE/"run_ktx_macos.py", HERE/"test_ktx_macos.py", HERE/"ktx_macos.mm", HERE/"shaders/ktx.sc",
               VERTEX/"vertex.sc", VERTEX/"varying.def.sc", "src/bgfx_shader.sh","tests/pbr/common/programs.py",
               "tests/pbr/common/sample_macos.py", "tests/pbr/common/readback.h","tests/pbr/m1/renderer_macos.py",
               "examples/pbr-common/metal_host.h","examples/pbr-common/programs.h"]
    sys.exit(experiment(args.run,"M3-T07","ENV-02","ktx.json",sources,vars(args),measure,level="E3"))
