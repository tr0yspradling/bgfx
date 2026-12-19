"""Regenerate the M0 interfaces twice, without relying on pre-existing generated files."""

import argparse
import difflib
import hashlib
import io
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from baseline import BGFX, GENIE, PINS, git, require, verify_revision

WINDOWS = os.name == "nt"
GENIE_PATH = "tools/bin/windows/genie.exe" if WINDOWS else "tools/bin/linux/genie"
OUTPUTS = (
    "include/bgfx/c99/bgfx.h", "include/bgfx/bgfx.h", "include/bgfx/defines.h",
    "src/bgfx.idl.inl", "bindings/cs/bgfx.cs", "bindings/cs/bgfx_dllname.cs",
    "bindings/d/package.d", "bindings/d/impl.d", "bindings/bf/bgfx.bf",
    "bindings/zig/bgfx.zig", "bindings/c3/bgfx.c3", "bindings/py/bgfx.py",
    "bindings/py/bgfx.pyi", "bindings/java/io/github/bkaradzic/bgfx/Bgfx.java",
    "docs/bgfx.rst",
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git_bytes(repo, *args):
    return subprocess.check_output(["git", "--no-optional-locks", "-C", BGFX.parent / repo, *args])


def verify_pins():
    for repo, pin in PINS.items():
        top, shallow, head = git(repo, "rev-parse", "--show-toplevel", "--is-shallow-repository",
                                 "HEAD").splitlines()
        require(Path(top).resolve() == BGFX.parent / repo and shallow == "false",
                f"Expected the full-history M0 {repo} checkout at {pin}")
        verify_revision(repo, head, lambda *args: git(repo, *args))


def stage(root, candidate):
    """Use only registered inputs. Leave every output absent to catch skipped generation."""
    original = {}
    for repo, paths in (("bgfx", ["scripts", "makefile", *OUTPUTS]),
                        ("bx", ["scripts", GENIE_PATH]), ("bimg", ["scripts"])):
        ref = "HEAD" if candidate else PINS[repo]
        snapshot = git_bytes(repo, "archive", ref, "--", *paths)
        with tarfile.open(fileobj=io.BytesIO(snapshot)) as archive:
            for member in archive:
                if member.isdir():
                    continue
                if not member.isfile():
                    raise ValueError(f"Unexpected archive member {member.name}")
                data = archive.extractfile(member).read()
                path = root / repo / member.name
                if not path.resolve().is_relative_to(root):
                    raise ValueError(f"Unsafe archive member {member.name}")
                path.parent.mkdir(parents=True, exist_ok=True)
                if candidate and (BGFX.parent / repo / member.name).read_bytes() != data:
                    raise ValueError(f"Local input differs from HEAD: {repo}/{member.name}")
                if repo == "bgfx" and member.name in OUTPUTS:
                    original[member.name] = data
                else:
                    path.write_bytes(data)
                    path.chmod(member.mode)
    return original


def regenerate(root, runtime, log):
    tool = root / "bx" / GENIE_PATH
    env = os.environ.copy()
    for name in ("BX_DIR", "BIMG_DIR", "GENIE", "EXTRA_GENIE_ARGS", "MAKEFLAGS", "MAKEFILES"):
        env.pop(name, None)
    command = [str(tool), "idl"] if WINDOWS else ["make", "idl"]
    cwd = root / "bgfx" / "scripts" if WINDOWS else root / "bgfx"
    show_version = [str(tool), "--version"]
    if runtime:
        loader = runtime / "ld-linux-x86-64.so.2"
        for file in (loader, runtime / "libc.so.6", runtime / "libm.so.6"):
            log.write(f"{file.name} sha256={sha(file.read_bytes())}\n")
        prefix = [str(loader), "--library-path", str(runtime)]
        show_version = prefix + show_version
        # The makefile prepends ../ to GENIE from the scripts directory.
        shim = root / "bx" / "run-genie"
        shim.write_text("#!/bin/sh\nexec " + shlex.join(prefix + [str(tool)]) + ' "$@"\n')
        shim.chmod(0o755)
        env["GENIE"] = "../bx/run-genie"
        log.write("GENIE=../bx/run-genie (private ld-linux-x86-64.so.2 --library-path "
                  "<runtime> <stage>/bx/tools/bin/linux/genie)\n")
    digest = sha(tool.read_bytes())
    require(digest == GENIE["windows" if WINDOWS else "linux"], "GENie hash mismatch")
    log.write(f"{GENIE_PATH} sha256={digest}\n")
    # GENie 1203 may return 1 for its informational --version switch.
    version = subprocess.run(show_version, cwd=cwd, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True)
    log.write(f"GENie --version (exit {version.returncode})\n{version.stdout}\n")
    if "version 1203" not in version.stdout:
        raise ValueError("Expected GENie 1203")
    log.write("Run " + " ".join(command).replace(str(root), "<stage>") + "\n")
    log.flush()
    subprocess.run(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
    return {name: (root / "bgfx" / name).read_bytes() for name in OUTPUTS}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Fresh evidence/M0 path or separate cross-check directory")
    parser.add_argument("--runtime", type=Path, help="Optional private Linux glibc loader and library directory")
    args = parser.parse_args()
    if WINDOWS and args.runtime:
        parser.error("--runtime is for Linux only")
    verify_pins()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with (out / "interface-diff.txt").open("x", encoding="utf-8", newline="\n") as log:
        log.write("M0-T05 / BASE-02\n")
        for repo, pin in PINS.items():
            log.write(f"{repo} {pin}\n")
        results = {}
        for label in ("pristine", "candidate"):
            log.write(f"\n[{label}]\n")
            with tempfile.TemporaryDirectory(prefix="idl-", dir=out if WINDOWS else None) as temp:
                root = Path(temp).resolve()
                checked = stage(root, label == "candidate")
                results[label] = regenerate(root, args.runtime.resolve() if args.runtime else None, log)
        mismatch = []
        log.write("\nFile | checked in | pristine | candidate (SHA-256)\n")
        for name in OUTPUTS:
            values = [checked[name], results["pristine"][name], results["candidate"][name]]
            log.write(" | ".join([name, *map(sha, values)]) + "\n")
            for i, comparison in enumerate(("checked-in vs pristine", "pristine vs candidate")):
                if values[i] != values[i+1]:
                    mismatch.append(f"{name} ({comparison})")
                    log.writelines(difflib.unified_diff(
                        values[i].decode().splitlines(True), values[i+1].decode().splitlines(True),
                        fromfile=name, tofile=comparison))
        status = "FAIL: " + ", ".join(mismatch) if mismatch else f"PASS: all {len(OUTPUTS)} outputs byte-identical"
        log.write(f"\n{status}\n")
        print(status)
        return int(bool(mismatch))


if __name__ == "__main__":
    raise SystemExit(main())
