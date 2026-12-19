"""Build the fixed Vulkan workload from a verified Linux baseline run. No GPU launch."""
import argparse
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "linux"))
import build
from baseline import Log, PINS, digest, file_id, require, run_dir, verify, write_json


def compile_stress(run, jobs):
    verify()
    path = run_dir(run)
    scratch = Path((path / "scratch.txt").read_text().strip()).resolve(strict=True)
    require(scratch.parent == Path("/var/tmp") and scratch.name.startswith("bgfx-m0-linux."),
            "expected an isolated Linux run")
    log = Log(path)
    env = build.environment(scratch)
    build.verify_tools(env, log, "stress-before")
    recorded = (log.ev / "archives.sha256").read_text().splitlines()
    expected = {p: h for h, p in (row.split("  ") for row in recorded)}
    for repo in PINS:
        archive = "archives/" + repo + ".tar"
        require(digest(scratch / archive) == expected[archive], "source archive changed")
    source = build.unpack(scratch, "stress")
    log.call("stress-prepare", [sys.executable, "-B", HERE / "prepare.py", source], source, env=env)
    log.call("stress-gen", build.gen_args("ordinary", env), source, env=env)
    log.call("stress-build", ["make", f"-j{jobs}", "verbose=1", build.MAP, "-R", "-C",
                               ".build/projects/gmake-linux-gcc", "config=release64",
                               "example-17-drawstress"], source, env=env, timeout=7200)
    _, folder, cfg = build.paths(scratch, "stress")
    exe = folder / ("example-17-drawstress" + cfg)
    build.verify_tools(env, log, "stress-after")
    target = log.ev / "stress"
    target.mkdir()
    for src in (source.parent / "instrumentation.json", exe.with_suffix(".map")):
        shutil.copyfile(src, target / src.name)
    write_json(target / "build.json", {"executable": str(exe), **file_id(exe),
               "libraries": {p.name: file_id(p) for p in folder.glob("*.a")}})
    print(exe)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    require(sys.platform == "linux" and 1 <= args.jobs <= 64, "use Linux and a positive job count up to 64")
    compile_stress(args.run, args.jobs)
