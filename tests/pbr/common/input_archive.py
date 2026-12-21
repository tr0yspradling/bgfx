"""Bind a result to the exact local sources used for its calculations and acceptance checks."""
import hashlib
from pathlib import Path
import zipfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def freeze(root, archive, paths):
    root = root.resolve()
    files = {}
    for relative in paths:
        path = root / relative
        if path.resolve() != path or not path.is_relative_to(root) or not path.exists():
            raise ValueError(f"invalid input {relative}")
        for item in sorted(path.rglob("*")) if path.is_dir() else [path]:
            if item.is_symlink():
                raise ValueError(f"unexpected source symlink {item}")
            if item.is_file() and "__pycache__" not in item.parts and item.suffix != ".pyc":
                files[item.relative_to(root).as_posix()] = item.read_bytes()
    if not files:
        raise ValueError("no inputs to archive")
    with zipfile.ZipFile(archive, "x") as z:
        for name, data in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
    return dict(file=archive.name, sha256=digest(archive.read_bytes()),
                sources={name: digest(value) for name,value in sorted(files.items())})


def verify(root, archive, record):
    root = root.resolve()
    if archive.name != record["file"] or digest(archive.read_bytes()) != record["sha256"]:
        raise ValueError("changed archive")
    with zipfile.ZipFile(archive) as z:
        if z.namelist() != sorted(record["sources"]):
            raise ValueError("different source inventory")
        for name, expected in record["sources"].items():
            path = root / Path(name)
            if path.resolve() != path or not path.is_relative_to(root) or digest(z.read(name)) != expected:
                raise ValueError(f"changed archive input {name}")
            if digest(path.read_bytes()) != expected:
                raise ValueError(f"input changed during run {name}")
