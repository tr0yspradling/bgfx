"""Optional audit of final MSVC example executables and DLLs, using local LLVM PDB tools."""
from pathlib import Path
import re
import shutil
import struct
import sys
import uuid

from baseline import CORE, Log, file_id, output, require, run_dir, write_json
from windows import BIN, EXAMPLES, config

CPP = ("init", "frame", "shutdown")


def inspect(tool, binary, row):
    pdb = binary.with_suffix(".pdb")
    report = output(tool, "dump", "-summary", "-modules", "-publics", pdb)
    # A stale or mismatched PDB cannot attest the final image.
    guid = uuid.UUID(re.search(r"GUID:\s+(\{[0-9A-Fa-f-]+\})", report).group(1))
    age = int(re.search(r"Age:\s+(\d+)", report).group(1))
    record = b"RSDS" + guid.bytes_le + struct.pack("<I", age)
    require(binary.read_bytes().count(record) == 1, f"mismatched PDB for {binary.name}")
    modules = re.findall(r"Mod \d+ \| \x60[^\x60]*\\bgfx(?:-shared-lib)?\\(bgfx|amalgamated)\.obj\x60", report)
    require(modules == ["amalgamated" if row in ("amg", "adbg") else "bgfx"], f"core modules: {modules}")
    functions = re.findall(r"S_PUB32 [^\n]*\x60([^\x60]+)\x60\n\s+flags = function, addr = (\S+)", report)
    retained = {}
    for sym in (*CORE, *CPP):
        addresses = [a for name, a in functions if name == sym or name.startswith("?" + sym + "@bgfx@@")]
        require(len(addresses) <= 1, f"duplicate public definition of {sym} in {binary.name}")
        if addresses:
            retained[sym] = addresses[0]
    # Release linking may fold equivalent C/C++ names and discard unreferenced
    # wrappers. Require each directly used API rather than all unused wrappers.
    needed = CORE if binary.suffix == ".dll" else CORE[:3] if "25-c99" in binary.name else CPP
    require(all(k in retained for k in needed), f"missing entry in {binary.name}: {retained}")
    return {"image": file_id(binary), "matched_program_database": file_id(pdb), "module": modules[0],
            "retained_public_functions": retained}


def check_pdb(log):
    tool = shutil.which("llvm-pdbutil-14") or shutil.which("llvm-pdbutil") or shutil.which("llvm-pdbutil.exe")
    require(tool, "local llvm-pdbutil is required")
    identity = {"path": tool, "version": output(tool, "--version"), **file_id(Path(tool))}
    result = {}
    for row in ("ref", "ord", "dbg", "fulldbg", "amg", "adbg", "combined", "stress"):
        folder = log.root / row / "bgfx" / BIN
        targets = ["bgfx-shared-lib", *EXAMPLES]
        if row == "stress":
            targets = ["example-17-drawstress"]
        if row == "combined":
            targets = ["bgfx-shared-lib", "example-25-c99", "example-17-drawstress", "examples"]
        for name in targets:
            path = folder / (name + config(row) + (".dll" if name == "bgfx-shared-lib" else ".exe"))
            result[row + "/" + path.name] = inspect(tool, path, row)
        print(row, "verified matching PDB and core definitions", flush=True)
    write_json(log.ev / "exports" / "msvc-images.json", {"tool": identity, "images": result})


if __name__ == "__main__":
    check_pdb(Log(run_dir(sys.argv[1])))
