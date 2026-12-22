"""Require complete ASSET-03 captures, independently replayable probes and controls."""

from copy import deepcopy
import csv
from pathlib import Path
import platform
import tempfile
import unittest

if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
    raise unittest.SkipTest("The native texture builder requires Apple Silicon")

from run_mesh import build, check_report, sources, SUITE
from run_textures import TEXTURES
from texture_checks import CSV, compare, measure, verify_cases


class TextureReport(unittest.TestCase):
    def test_reject_looser_threshold_or_missing_inputs(self):
        request = dict(TEXTURES.contract, run="texture", result="blocked", max_abs_error=0.001)
        with self.assertRaisesRegex(ValueError, "request"):
            check_report(Path("."), "texture", request, {}, TEXTURES)
        tool = {"config": {"dependencies": {"image": {"tools/pbr-assetc/image.cpp": "hash"}}}}
        inventory = sources(set(), tool, TEXTURES)
        self.assertIn("tools/pbr-assetc/image.cpp", inventory)
        for name in ("texture_cases.py", "texture_checks.py", "sampler_cases.py", "run_textures.py",
                     "test_texture_codecs.py", "test_texture_samplers.py", "test_textures.py"):
            self.assertIn(str(SUITE / name), inventory)

    def test_strict_types_and_channels(self):
        for bad in (0, 1, None, "yes"):
            with self.assertRaises(ValueError):
                list(compare("front.color", bad, True))
        for bad in ([0, 1], [0, 1, 0, 1], [0, 1, False], [0, 1, float("nan")]):
            with self.assertRaises(ValueError):
                list(compare("normal_ts", bad, [0, 1, 0]))

    def test_exact_replay_csv_and_faults(self):
        build()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            result = measure(folder)
            verify_cases(folder, result)
            with self.assertRaises(FileExistsError):
                measure(folder)
            self.assertEqual(result["counts"]["sampler"], 54)
            self.assertLessEqual(result["max_abs_error"], 1e-6)
            self.assertEqual(result["counts"]["coverage"], 15)
            for level, width in enumerate((8, 4, 2, 1)):
                kept = max(1, width//2)
                self.assertEqual(result["cutout"][level], dict(lod=level, texels=width,
                                 color=kept, shadow=kept, coverage=kept/width))
            self.assertEqual(result["counts"]["jpeg"], 3)
            self.assertEqual(set(result["controls"]), {"swapped-gb", "double-decode"})
            faults = result["controls"]["swapped-gb"]
            self.assertEqual(len(faults), 12)
            self.assertEqual({r["field"] for r in faults}, {"roughness", "metallic"})
            self.assertTrue(all(r["error"] > 1e-6 for r in faults))
            self.assertTrue(result["controls"]["double-decode"])
            path = folder / CSV
            with path.open() as src:
                rows = list(csv.DictReader(src))
            self.assertEqual(len(rows), result["samples"])
            self.assertTrue({"base_color.a", "roughness", "metallic", "occlusion", "normal_ts.y",
                             "front.shadow", "back.shadow", "back.normal.z", "emissive.b"}
                            <= {r["field"] for r in rows})
            data = path.read_bytes()
            path.write_bytes(data.splitlines(keepends=True)[0])
            with self.assertRaisesRegex(ValueError, "CSV"):
                verify_cases(folder, result)
            path.write_bytes(data)
            missing = deepcopy(result)
            missing["controls"].pop("swapped-gb")
            with self.assertRaises(ValueError):
                verify_cases(folder, missing)
            asset = folder / "fixtures" / "material.glb"
            asset.write_bytes(asset.read_bytes()[:-1])
            with self.assertRaisesRegex(ValueError, "Changed input"):
                verify_cases(folder, result)
