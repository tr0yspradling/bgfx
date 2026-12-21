"""Run the CPU rejection matrix against one complete environment directory."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PACKAGE = None
if __name__ == "__main__" and len(sys.argv) == 2:
    PACKAGE = Path(sys.argv.pop()).resolve()


@unittest.skipUnless(PACKAGE, "requires a baked environment directory")
class PackageValidation(unittest.TestCase):
    def test_controls(self):
        with tempfile.TemporaryDirectory() as scratch:
            exe = Path(scratch)/"probe"
            subprocess.run(["xcrun", "clang++", "-std=c++20", "-Wall", "-Wextra", "-Werror",
                            "-pedantic", "-O3", "-fno-exceptions", "-fno-rtti", "-ffp-contract=off",
                            "-DBGFX_CONFIG_PBR=1", "-DBGFX_PBR_MOCK_DEVICE=1", "-Iinclude",
                            "-x", "objective-c++", HERE/"package_validation.cpp", "src/pbr.cpp",
                            "-o", exe], cwd=ROOT, check=True)
            subprocess.run([exe, PACKAGE], check=True, timeout=240)


if __name__ == "__main__":
    if PACKAGE is None:
        raise SystemExit("expected one package directory")
    unittest.main()
