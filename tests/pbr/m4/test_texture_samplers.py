"""ASSET-03 native sampling from encoded images and per-use glTF state."""

import json
import math
from pathlib import Path
import platform
import tempfile
import unittest

if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
    raise unittest.SkipTest("Native sampler inspection requires Apple Silicon")

from build_asset_macos import build
import mesh_input
from sampler_cases import sampler_cases
from schema_cases import Case, encode
from texture_cases import triangle


class TextureSamplers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build()

    def test_sampler_probes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            for case, lod, expected in sampler_cases():
                with self.subTest(case=case.name, lod=lod):
                    result = mesh_input.process_textures(case.write(folder), lod=lod)
                    self.assertNotIn("error", result)
                    probe = result["scene"]["probes"][0]
                    for key, values in expected.items():
                        for channel, (actual, target) in enumerate(zip(probe[key], values, strict=True)):
                            self.assertAlmostEqual(actual, target, delta=1e-6, msg=f"{key}[{channel}]")

    def test_nearest_mip_tie_and_its_neighbors(self):
        case = next(c for c, _, _ in sampler_cases() if c.name == "sampler-min-point-tie.glb")
        with tempfile.TemporaryDirectory() as tmp:
            src = case.write(Path(tmp).resolve())
            for lod, expected in ((math.nextafter(0.5, 0), [0, 1, 0, 1]),
                                  (0.5, [0.5, 0.5, 0, 1]),
                                  (math.nextafter(0.5, 1), [0.5, 0.5, 0, 1])):
                with self.subTest(lod=lod):
                    probe = mesh_input.process_textures(src, lod=lod)["scene"]["probes"][0]
                    self.assertEqual(probe["base_color"], expected)

    def test_unsupported_sampler_modes_rejected_at_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            for key, bad in (("magFilter", 9987), ("minFilter", 0), ("wrapS", 0), ("wrapT", 0)):
                doc = json.loads(triangle("sampler.gltf").data)
                doc["samplers"][0][key] = bad
                path = Case(key + ".gltf", encode(doc)).write(Path(tmp).resolve())
                result = mesh_input.process_textures(path)
                self.assertNotIn("scene", result)
                self.assertEqual(result["error"]["code"], "sampler-value")
                self.assertEqual(result["error"]["at"], "/samplers/0/" + key)
