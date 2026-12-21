"""The T03 archive selects historical, mutually consistent inputs, never the live revision-2 header."""
import json
import os
from pathlib import Path
import unittest
import zipfile

from renderer_macos import package_inputs
from run import BGFX, metadata


class HistoricalPackageTest(unittest.TestCase):
    def test_t03(self):
        cwd = Path.cwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(BGFX)
        archive = BGFX/".build/m1/t03-mac02/M1-T03-mac02.zip"
        if not archive.is_file():
            self.skipTest("requires the private M1-T03 archive")
        info = metadata()
        current = info["git"]["bgfx"]["head"]
        digest = "3ab4d51d32dd6186f19ae14a3427a21607076fad31e1cd025790708f95342cd5"
        with self.assertRaisesRegex(ValueError, "digest"):
            package_inputs(archive, "0"*64, info)
        include, libs, build = package_inputs(archive, digest, info)
        with zipfile.ZipFile(archive) as z:
            record = json.loads(z.read("evidence/M1/link-maps/ordinary-on/Release-package.json"))
        self.assertEqual(record, info["package"])
        self.assertEqual(info["git"]["bgfx"]["head"], current)
        self.assertEqual(build["commit"], "c86043ec8d573a93355e5d087beafe0088db30ee")
        self.assertEqual(build["compatibility"], "pbr-1/bgfx-178/shader-14/environment-0/asset-0")
        self.assertEqual(build["build_id"], "5ad0ec26a8e86d70f59ef40c8a10c3180e35d3a9f65449a3238abf0613fbc532")
        self.assertEqual(len(libs), 3)
        self.assertFalse((include/"bgfx/pbr.h").samefile(BGFX/"include/bgfx/pbr.h"))

if __name__ == "__main__":
    unittest.main()
