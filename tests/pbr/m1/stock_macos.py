"""Select a pinned M0 archive and verify the M1-T03 negative link on Apple Silicon."""

import hashlib
import json
from pathlib import Path

from build_macos import DEPENDENCIES, OUTPUT, sha256
from package_id import UPSTREAM


# Digest of evidence/M0/build-matrix.json from the accepted mac01 archive.
MATRIX_SHA256 = "47054a77c043016f0fe3f448f3f9998b4cc507dcc4b2e500a330b4eb2267edc6"


def stock_archive(baseline: Path, mode: str) -> Path:
    """Use the ordinary stock library, swapping only bgfx in each probe link."""
    label = {"Debug": "dbg", "Release": "ref"}.get(mode)
    if not label:
        raise ValueError(f"unsupported stock configuration: {mode}")
    data = (baseline / "evidence/M0/build-matrix.json").read_bytes()
    if hashlib.sha256(data).hexdigest() != MATRIX_SHA256:
        raise ValueError("unexpected M0 mac01 matrix digest")
    matrix = json.loads(data)
    if matrix.get("run") != "mac01" or matrix.get("pins") != dict(bgfx=UPSTREAM, **DEPENDENCIES):
        raise ValueError("expected the M0 mac01 matrix at the reviewed pins")
    row = matrix["rows"].get(label, {})
    if row.get("status") != "pass" or row.get("mode") != mode:
        raise ValueError(f"expected a passing M0 {mode} row at {label}")
    archive = baseline / label / "bgfx" / OUTPUT / f"libbgfx{mode}.a"
    artifact = row["artifacts"].get(archive.name, {})
    if artifact.get("arch") != "arm64" or artifact.get("sha256") != sha256(archive):
        raise ValueError(f"expected the recorded arm64 stock archive at {archive}")
    return archive


def check_stock_failure(returncode: int, diagnostic: str) -> None:
    """Fail closed if Apple ld reports any other missing symbol or link error."""
    lines = [line.strip() for line in diagnostic.splitlines() if line.strip()]
    if returncode != 1 or lines != [
        "Undefined symbols for architecture arm64:",
        '"bgfx::pbr::getBuildInfo()", referenced from:',
        "_main in build_id.o",
        "ld: symbol(s) not found for architecture arm64",
        "clang++: error: linker command failed with exit code 1 (use -v to see invocation)",
    ]:
        raise ValueError("expected only an unresolved bgfx::pbr::getBuildInfo() from build_id.o")
