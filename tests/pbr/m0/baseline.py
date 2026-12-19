"""M0 source gate and evidence helpers. All generated data stays in .build/m0/."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
BGFX = HERE.parents[2]
ROOT = BGFX.parent
PINS = {
    "bgfx": "480b30456b652d39d5bff0e2cdba07755f3bb910",
    "bx": "dd48339d99bc5e5e54e16747779c909c8c95bb61",
    "bimg": "8ac8ecf85671fb4923bf8e4ca53c1af38563298a",
}
GENIE = {
    "windows": "72461c6a69742dcb66f30470f98faf6dfe47d86333fc360e2fa9ca024ee2297a",
    "linux": "5aafea94cb093670aa3de4eb79ff47e64a18aaf856f736257d7405ac2908f59a",
}
CORE = ("bgfx_init", "bgfx_frame", "bgfx_shutdown", "bgfx_get_interface")


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def file_id(path):
    return {"bytes": path.stat().st_size, "sha256": digest(path)}


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def output(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, encoding="utf-8", errors="replace",
                                   stderr=subprocess.STDOUT).rstrip()


def git(repo, *args):
    return output("git", "--no-optional-locks", "-C", ROOT / repo, *args)


def verify_revision(repo, head, query):
    """A committed harness is allowed. Every upstream build input must still match."""
    pin = PINS[repo]
    query("merge-base", "--is-ancestor", pin, head)
    if head == pin:
        return
    delta = query("diff", "--no-ext-diff", "--no-renames", "--name-only", pin, head).splitlines()
    require(repo == "bgfx" and delta and all(p.startswith("tests/pbr/m0/") for p in delta),
            f"{repo}: expected {pin} with only M0 tests added, found {head}")


def harness_inputs():
    return {p.relative_to(HERE).as_posix(): file_id(p)
            for p in sorted(HERE.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


def verify():
    """Refuse a shallow, substituted or changed source tree before any generation."""
    facts = {}
    for repo, pin in PINS.items():
        top, inside = git(repo, "rev-parse", "--show-toplevel", "--is-inside-work-tree").splitlines()
        require(inside == "true" and Path(top).resolve() == ROOT / repo, f"unexpected root for {repo}")
        status = git(repo, "status", "--porcelain=v1", "--untracked-files=all", "--no-renames").splitlines()
        head = git(repo, "rev-parse", "HEAD")
        shallow = git(repo, "rev-parse", "--is-shallow-repository")
        remotes = git(repo, "remote").splitlines()
        require(shallow == "false", f"{repo}: full history required")
        verify_revision(repo, head, lambda *args: git(repo, *args))
        other = [s for s in status if repo != "bgfx" or not s[3:].startswith("tests/pbr/m0/")]
        require(not other, f"unexpected changes in {repo}: {other}")
        facts[repo] = {
            "head": head, "reviewed_ancestor": pin, "is_shallow": False,
            "tree": git(repo, "rev-parse", "HEAD^{tree}"),
            "branch": git(repo, "branch", "--show-current") or "detached",
            "remote_names": remotes, "commits": int(git(repo, "rev-list", "--count", "HEAD")),
            "merge_base": git(repo, "merge-base", pin, "HEAD"),
            "committed_diff": git(repo, "diff", "--stat", pin, "HEAD"),
            "status_at_check": status, "license": file_id(ROOT / repo / "LICENSE"),
        }
    for name in ("include/bgfx/bgfx.h", "scripts/bgfx.idl", "src/bgfx.cpp", "makefile", "examples"):
        require((BGFX / name).exists(), f"missing {name}")
    require("version(178)" in (BGFX / "scripts/bgfx.idl").read_text(encoding="utf-8"), "unexpected API")
    require("#define BGFX_SHADER_BIN_VERSION 14\n" in
            (BGFX / "tools/shaderc/shaderc.cpp").read_text(encoding="utf-8"), "unexpected shader format")
    for os_name, expected in GENIE.items():
        path = ROOT / "bx/tools/bin" / os_name / ("genie.exe" if os_name == "windows" else "genie")
        require(digest(path) == expected, f"wrong {os_name} GENie")
    return facts


def inventory(directory, facts):
    directory.mkdir(parents=True, exist_ok=True)
    write_json(directory / "source.json", {"checked_utc": utc(), "repositories": facts})
    write_json(directory / "harness-inputs.json", harness_inputs())
    lines = ["M0-T01 / BASE-01", "Read-only Git verification at " + utc(),
             "Each reviewed commit is an ancestor of HEAD. No source edits in the build inputs.",
             "Only tests/pbr/m0 may differ. Builds use the reviewed Git objects."]
    notices = {}
    for name, fact in facts.items():
        lines.extend(["", name, *(f"{k}: {v}" for k, v in fact.items())])
        tree = git(name, "ls-tree", "-r", "--full-tree", PINS[name])
        (directory / f"{name}-tree.txt").write_text(tree + "\n", encoding="utf-8")
        for name_in_tree in git(name, "ls-files").splitlines():
            if re.match(r"(?i)^(licen[cs]e|copying|copyright|notice|authors)([._ -].*)?$",
                        Path(name_in_tree).name):
                notices[name + "/" + name_in_tree] = digest(ROOT / name / name_in_tree)
    (directory / "ancestry.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    write_json(directory / "notice-hashes.json", notices)


def extract(dst):
    """Use Git objects, never a recursive copy of a developer's working directory."""
    dst.mkdir(parents=True, exist_ok=False)
    for repo, sha in PINS.items():
        path = dst / repo
        path.mkdir()
        with subprocess.Popen(["git", "-C", ROOT / repo, "archive", "--format=tar", sha],
                              stdout=subprocess.PIPE) as archive:
            subprocess.run(["tar", "-xf", "-", "-C", path], stdin=archive.stdout, check=True)
            require(archive.wait() == 0, f"archive failed for {repo}")
    return dst / "bgfx"


def run_dir(name):
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,23}", name), "use a short fresh run ID")
    base = BGFX / ".build" / "m0"
    run = base / name
    require(run.resolve() == run, "refusing redirected build directory")
    return run


class Log:
    """Save the exact invocation, full output, exit status and elapsed time, including failures."""
    def __init__(self, root):
        self.root = root
        self.ev = root / "evidence/M0"
        self.logs = self.ev / "logs"
        self.logs.mkdir(parents=True, exist_ok=True)

    def call(self, label, args, cwd, *, env=None, expected=(0,), timeout=None):
        args = [str(a) for a in args]
        path = self.logs / (label + ".log")
        record = {"label": label, "utc": utc(), "cwd": str(cwd), "argv": args}
        print(f"{record['utc']} {label}", flush=True)
        with path.open("xb") as log:
            start = time.perf_counter()
            try:
                p = subprocess.run(args, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                   env=env, timeout=timeout)
                record["exit_code"] = p.returncode
            except (OSError, subprocess.TimeoutExpired) as exc:
                record["failure"] = str(exc)
                raise
            finally:
                record["elapsed_s"] = round(time.perf_counter() - start, 4)
                write_json(self.logs / (label + ".json"), record)
        if p.returncode not in expected:
            print(path.read_text(encoding="utf-8", errors="replace")[-2000:], file=sys.stderr)
            raise RuntimeError(f"{label} exited {p.returncode}, see {path}")
        return record


if __name__ == "__main__":
    sources = verify()
    if len(sys.argv) == 2:
        target = run_dir(sys.argv[1]) / "evidence/M0"
        require(not (target / "source.json").exists(), "use a fresh run ID")
        inventory(target, sources)
    print("Verified full histories, pinned build inputs, tool hashes, API 178 and shader format 14.")
