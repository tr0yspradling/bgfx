"""Native ASSET-03 checks from encoded glTF and GLB through material evaluation."""

import json
import math
from pathlib import Path
import platform
import struct
import tempfile
import unittest

if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
    raise unittest.SkipTest("Native texture inspection requires Apple Silicon")

from build_asset_macos import build
from mesh_input import process_textures
from schema_cases import Case, encode
from texture_cases import COLORS, gray_jpeg, painted, png, triangle


class Textures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()

    def inspect(self, case, lod=0):
        return process_textures(case.write(self.folder), lod=lod)

    def load(self, case, lod=0):
        result = self.inspect(case, lod)
        self.assertNotIn("error", result)
        self.assertIn("probes", result["scene"], "Missing native texture measurements")
        return result["scene"]

    def vector(self, actual, expected):
        for a, e in zip(actual, expected, strict=True):
            self.assertAlmostEqual(a, e, delta=1e-6)

    def test_srgb_and_linear_roles_from_one_image(self):
        scene = self.load(triangle("material.gltf"))
        self.assertEqual(scene, self.load(triangle("material.glb")))
        first, second, third = scene["probes"][:3]
        # RGB values on both sides of the sRGB breakpoint. Alpha stays linear.
        self.vector(first["base_color"], [0.001517635, 0.107930250, 0.138358202, 127/255])
        self.assertAlmostEqual(second["base_color"][0], 0.003346536, delta=1e-6)
        self.assertAlmostEqual(first["roughness"], 64/255, delta=1e-6)
        self.assertAlmostEqual(first["metallic"], 223/1020, delta=1e-6)
        self.assertAlmostEqual(first["occlusion"], 0.25+7.5/255, delta=1e-6)
        self.vector(first["emissive"], [0.5, 0.005181517, 0.14439511])
        self.assertLess(third["roughness"], 0.06)  # Model floor belongs to lighting.

    def test_linear_alpha_cutoff_and_shadow_agree(self):
        rows = self.load(triangle("mask.glb"))["probes"]
        self.assertEqual(len(rows), 6)
        for row, keep in zip(rows, [False, True, True]*2, strict=True):
            for face in ("front", "back"):
                self.assertIs(row[face]["color"], keep)
                self.assertIs(row[face]["shadow"], keep)
        self.assertEqual(rows[1]["base_color"][3], 0.5)

    def test_normal_scale_uv_and_both_sides_of_a_reflection(self):
        rows = self.load(triangle("normal.glb"))["probes"]
        # Texel (64,171,250) on UV1, with half-strength X and Y.
        v = [-63.5, 43.5, 245]
        n = [c / math.hypot(*v) for c in v]
        for index, xsign in ((0, 1), (3, -1)):
            row = rows[index]
            self.vector(row["normal_ts"], n)
            expected = [xsign*n[0], n[1], n[2]]
            self.vector(row["front"]["normal"], expected)
            self.vector(row["back"]["normal"], [-c for c in expected])

    def test_opaque_ignores_alpha_and_single_sided_back_is_culled(self):
        material = painted()
        material.update(doubleSided=False, alphaMode="OPAQUE")
        for row in self.load(triangle("opaque.gltf", material=material))["probes"]:
            self.assertIsNone(row["back"])
            self.assertTrue(row["front"]["color"])
            self.assertTrue(row["front"]["shadow"])

    def test_color_mip_averages_linear_texels(self):
        pixels = [(0, 0, 0, 0), (255, 255, 255, 255)] * 2
        material = dict(alphaMode="MASK", pbrMetallicRoughness=dict(baseColorTexture=dict(index=0)))
        case = triangle("half.glb", pictures=[png(pixels)], material=material, colors=None,
                        samplers=[dict(minFilter=9984, magFilter=9728)])
        for row in self.load(case, 1)["probes"]:
            self.vector(row["base_color"], [0.5]*4)
            self.assertIs(row["front"]["color"], True)
            self.assertIs(row["front"]["shadow"], True)

    def test_jpeg_decodes_to_neutral_opaque_texels(self):
        material = dict(pbrMetallicRoughness=dict(baseColorTexture=dict(index=0)))
        scene = self.load(triangle("gray.glb", material=material, pictures=[gray_jpeg()], colors=None))
        for row in scene["probes"]:
            self.vector(row["base_color"], [0.21586050]*3 + [1])

    def test_reject_bad_pixel_streams_without_partial_scene(self):
        for name, raw in (("png", png(COLORS)[:-12]), ("jpeg", gray_jpeg()[:-2])):
            with self.subTest(codec=name):
                result = self.inspect(triangle(name+".glb", pictures=[png(COLORS), raw]))
                self.assertNotIn("scene", result)
                self.assertEqual(result["error"]["code"], "image-decode")
                self.assertEqual(result["error"]["at"], "/images/1")

    def test_defaults_with_vec3_color_and_no_maps(self):
        colors = [(0.125, 0.25, 0.5)] * 3
        case = triangle("defaults.glb", material={}, pictures=[], colors=colors,
                        tangent=False, uv0=None, uv1=None)
        for row in self.load(case)["probes"]:
            self.vector(row["base_color"], [*colors[0], 1])
            self.vector(row["emissive"], [0]*3)
            self.vector(row["front"]["normal"], [0, 0, 1])
            self.assertFalse(row["normal_fallback"])
            self.assertEqual([row[key] for key in ("occlusion", "roughness", "metallic")], [1]*3)

    def test_zero_length_filtered_normal_reports_unperturbed_fallback(self):
        material = dict(normalTexture=dict(index=0))
        image = png([(0, 0, 255, 255), (255, 255, 0, 0)])
        case = triangle("zero.glb", material=material, pictures=[image], samplers=[],
                        uv0=((0.5, 0.5), (0.25, 0.5), (0.75, 0.5)))
        scene = self.load(case)
        self.assertEqual(scene["normal_fallbacks"], 2)
        for row in scene["probes"]:
            self.assertEqual(row["normal_fallback"], row["vertex"] == 0)
            if row["normal_fallback"]:
                self.vector(row["front"]["normal"], [0, 0, 1])

    def test_generated_uv1_frame_and_normal_mip(self):
        material = dict(normalTexture=dict(index=0, texCoord=1), doubleSided=True,
                        pbrMetallicRoughness=dict(metallicRoughnessTexture=dict(index=0)))
        pixels = [(255, 255, 255, 0), (0, 0, 255, 100), (255, 255, 0, 200), (255, 0, 255, 255)]
        case = triangle("generated.glb", material=material, pictures=[png(pixels)], tangent=False,
                        samplers=[dict(minFilter=9985)])
        # The UV1 basis is +Y, -X, +Z. The four signed texels average to (.5,0,.5).
        for row in self.load(case, 1)["probes"]:
            self.vector(row["normal_ts"], [math.sqrt(0.5), 0, math.sqrt(0.5)])
            self.vector(row["front"]["normal"], [0, math.sqrt(0.5), math.sqrt(0.5)])
            self.vector(row["back"]["normal"], [0, -math.sqrt(0.5), -math.sqrt(0.5)])
            self.assertEqual(row["roughness"], 0.5)
            self.assertEqual(row["metallic"], 0.75)

    def test_linear_factor_cutoff_and_unoccluded_emission(self):
        material = painted()
        material["alphaCutoff"] = 0.25
        material["pbrMetallicRoughness"]["baseColorFactor"][3] = 0.5
        a = self.load(triangle("ao.glb", material=material))["probes"]
        material["occlusionTexture"]["strength"] = 0
        b = self.load(triangle("open.glb", material=material))["probes"]
        for x, y, keep in zip(a, b, [False, True, True]*2, strict=True):
            self.assertEqual(x["front"]["color"], keep)
            self.assertEqual(x["back"]["shadow"], keep)
            self.assertEqual(y["occlusion"], 1)
            self.assertEqual(dict(x, occlusion=1), y)

    def test_cutout_minification_does_not_gamma_correct_or_premultiply(self):
        material = dict(alphaMode="MASK", pbrMetallicRoughness=dict(baseColorTexture=dict(index=0)))
        pixels = [(255, 0, 0, 0), (0, 0, 255, 255)]
        for alpha, keep in ((254, False), (255, True)):
            pixels[1] = (0, 0, 255, alpha)
            case = triangle(f"cutout-{alpha}.glb", material=material, pictures=[png(pixels)],
                            samplers=[], colors=None)
            for row in self.load(case, 2)["probes"]:
                self.vector(row["base_color"], [0.5, 0, 0.5, alpha/510])
                self.assertEqual(row["front"]["color"], keep)
                self.assertEqual(row["front"]["shadow"], keep)

    def test_small_signed_normal_preserves_direction(self):
        # Signed components have ratio 1:-1:3 for both source precisions.
        for bits in (8, 16):
            with self.subTest(bits=bits):
                mid = 1 << (bits-1)
                image = png([(mid, mid-1, mid+1, 0)], width=1, bits=bits)
                case = triangle(f"small-{bits}.glb", pictures=[image], material=dict(normalTexture=dict(index=0)))
                row = self.load(case)["probes"][0]
                self.vector(row["normal_ts"], [v/math.sqrt(11) for v in (1, -1, 3)])
                self.assertFalse(row["normal_fallback"])

    def test_small_nonzero_xy_scale_is_not_a_zero_vector(self):
        pixels = [(255, 0, 0, 0), (255, 0, 255, 0)]
        material = dict(normalTexture=dict(index=0, scale=1e-12))
        case = triangle("tiny-scale.glb", pictures=[png(pixels)], samplers=[], material=material)
        for row in self.load(case, 1)["probes"]:
            self.vector(row["normal_ts"], [math.sqrt(0.5), -math.sqrt(0.5), 0])
            self.assertFalse(row["normal_fallback"])

    def test_alpha_equality_uses_material_precision(self):
        cutoff = 192 * 0.75 / 255
        bits, = struct.unpack("<I", struct.pack("<f", cutoff))
        for offset in (-1, 0, 1):
            with self.subTest(offset=offset):
                target, = struct.unpack("<f", struct.pack("<I", bits+offset))
                material = dict(alphaMode="MASK", alphaCutoff=target, pbrMetallicRoughness=dict(
                    baseColorTexture=dict(index=0), baseColorFactor=[1, 1, 1, 0.75]))
                case = triangle(f"cut-{offset}.glb", material=material, colors=None,
                                pictures=[png([(0, 0, 0, 192)], width=1)])
                row = self.load(case)["probes"][0]
                self.assertEqual(row["front"]["color"], offset <= 0)
                self.assertEqual(row["front"]["shadow"], offset <= 0)

    def test_per_use_uv_and_wrap_on_a_shared_image(self):
        material = painted()
        pbr = material["pbrMetallicRoughness"]
        pbr["metallicRoughnessTexture"] = dict(index=1, texCoord=1)
        material["normalTexture"] = dict(index=0)
        material["occlusionTexture"] = dict(index=0, texCoord=1)
        material["emissiveTexture"] = dict(index=1)
        case = triangle("roles.glb", material=material, pictures=[png(COLORS)],
                        samplers=[dict(magFilter=9728, wrapS=33071), dict(magFilter=9728, wrapS=10497)],
                        textures=[dict(source=0, sampler=i) for i in (0, 1)],
                        uv0=[(-0.25, 0.25)]*3, uv1=[(1.25, 0.75)]*3)
        scene = self.load(case)
        self.assertEqual({v["role"] for v in scene["views"]}, {"color", "data", "normal"})
        self.assertEqual(len(scene["views"]), 3)
        self.assertEqual(scene["pixels"], 4)
        row = scene["probes"][0]
        self.assertAlmostEqual(row["base_color"][0], 0.001517635, delta=1e-6)
        self.assertAlmostEqual(row["emissive"][0], 0.003346536/2, delta=1e-6)
        self.assertAlmostEqual(row["roughness"], 8/255, delta=1e-6)
        self.assertAlmostEqual(row["metallic"], 50/255, delta=1e-6)
        self.assertEqual(row["occlusion"], 0)
        self.vector(row["normal_ts"], [v/math.hypot(-235, 1, 191) for v in (-235, 1, 191)])

    def test_truncation_limits_probes_across_instances(self):
        doc = json.loads(triangle("repeated.gltf").data)
        doc["nodes"] = [dict(mesh=0) for _ in range(86)]
        doc["scenes"][0]["nodes"] = list(range(86))
        scene = self.load(Case("repeated.gltf", encode(doc)))
        self.assertTrue(scene["truncated"])
        self.assertEqual(scene["max_probes"], 256)
        self.assertEqual(len(scene["probes"]), 256)
        self.assertEqual(scene["probes"][-1]["node"], 85)
        self.assertEqual(scene["pixels"], 8)

    def test_bad_references_never_resolve_into_embedded_extra_views(self):
        doc = json.loads(triangle("mixed.gltf").data)
        doc["images"][1] = dict(bufferView=len(doc["bufferViews"]), mimeType="image/png")
        result = self.inspect(Case("mixed.gltf", encode(doc)))
        self.assertEqual(result["error"]["code"], "reference")
        self.assertEqual(result["error"]["at"], "/images/1/bufferView")
        self.assertNotIn("scene", result)

    def test_invalid_lod_never_falls_back_to_mesh_inspection(self):
        src = triangle("lod.glb").write(self.folder)
        for lod in (None, float("nan"), float("inf"), float("-inf"), True):
            with self.subTest(lod=lod), self.assertRaisesRegex(ValueError, "finite LOD"):
                process_textures(src, lod=lod)

    def test_extreme_coordinates_and_lod_are_bounded(self):
        case = triangle("extreme.glb", material=dict(pbrMetallicRoughness=dict(baseColorTexture=dict(index=0))),
                        uv0=[(3e38, -3e38)]*3, colors=None,
                        samplers=[dict(wrapS=33071, wrapT=10497, magFilter=9728, minFilter=9987)])
        path = case.write(self.folder)
        near = process_textures(path, lod=-1e308)["scene"]["probes"][0]
        far = process_textures(path, lod=1e308)["scene"]["probes"][0]
        self.assertAlmostEqual(near["base_color"][0], 0.003346536, delta=1e-6)
        self.assertAlmostEqual(far["base_color"][3], 0.5, delta=1e-6)
