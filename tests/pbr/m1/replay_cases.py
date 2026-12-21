"""Platform-neutral input sequence and independent display and HDR predicates for Example 57."""
import math

from frame_cases import CASES, sample_mixed
from hdr_cases import check_sample, patches
from orientation_cases import MINT, WHITE, expected, measure
from renderer_macos import require
from targets_macos import integers


def expected_sequence():
    for width in (2560, 3440):
        for name, (distance, views) in CASES.items():
            yield dict(width=width, height=1440, name=name, distance=distance, host_first=views[0] == 21,
                       angle=0, reflected=False)
        for name, angle in (("reflected", 0), ("quarter", 90), ("reverse-quarter", -90)):
            yield dict(width=width, height=1440, name=name, distance=9, host_first=False, angle=angle,
                       reflected=angle == 0)


def check_sequence(rows, frames):
    require(isinstance(rows, list) and len(rows) == 14, "missing replay poses")
    previous = -1
    for row, pose in zip(rows, expected_sequence()):
        require(all(type(row.get(k)) is type(v) and row[k] == v for k,v in pose.items()), f"pose {pose}")
        world = [21, 20] if pose["host_first"] else [20, 21]
        require(row["profile"] == [[v, 0 if v == 25 else 2, 1] for v in (*world, 23, 25, 30, 40, 50)]
                and all(integers(v, 3) for v in row["profile"]), "unexpected view execution")
        submitted, ready, accessed = row["read"]
        require(integers(row["read"], 3, 1 << 32) and all(i in frames for i in row["read"])
                and previous < submitted < ready <= accessed, "readback completion")
        previous = accessed


def check_motion(data, width, angle):
    require(abs(angle) == 90 and len(data) == width*1440*4, "unexpected rotation or image size")
    observations = {}
    def rotated(name, x, y, color):
        # Project an exact quarter turn in square pixels, preserving the vertical FoV.
        scale = 0.625 if angle > 0 else -0.625
        u = math.floor(width/2 - y*scale)
        v = math.floor(720 - x*scale)
        index = (v*width+u)*4
        b, g, r, a = data[index:index+4]
        require(a == 255 and max(abs(m-n) for m,n in zip((r,g,b),color)) <= 1,
                f"rotated {name} at {u},{v} expected {color}, got {(r,g,b)}")
        observations[name] = [u,v,r,g,b]
    for name, sample in expected(width, False)["samples"].items():
        if name[0] in "ABCD":
            u, v = sample["xy"]
            rotated(name, u-width/2, 720-v, sample["rgb"])
    rotated("disk", -360, 0, MINT)
    rotated("arrow", 890, 0, WHITE)
    return observations


def verify_capture(row, data, linear):
    width = row["width"]
    require(len(linear) == 8*width*1440 == 2*len(data), "wrong complete mip")
    result = {}
    if row["angle"]:
        result["rotated"] = check_motion(data, width, row["angle"])
    else:
        result["orientation"] = measure(data, width, row["reflected"])
        if not row["reflected"]:
            result["mixed"] = sample_mixed(data, width, row["name"])
    # Leave the complete reflected disk visible. The application's cross
    # uses the opposite side in the mirror shot and stays out of HDR.
    x = width//2 + (-572 if row["reflected"] else 572)
    for u,v in ((x,772), (x+38,772), (x-38,772), (x,734), (x,810)):
        offset = v*width+u
        require(data[4*offset:4*offset+4] == b"\xff"*4, f"missing overlay at {u},{v}")
    samples = []
    for x,y,value in patches(width, row["distance"]):
        offset = y*width+x
        rgba = check_sample(value, linear[offset*8:offset*8+8], data[offset*4:offset*4+4])
        samples.append([x,y,value,*rgba])
    result["linear"] = samples
    return result
