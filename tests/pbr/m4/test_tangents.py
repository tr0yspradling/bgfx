"""ASSET-02 checks through the source adapter and native offline tool."""

from copy import deepcopy
from pathlib import Path
import platform
import struct
import tempfile
import unittest

if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
    raise unittest.SkipTest("The native asset builder requires Apple Silicon")

from build_asset_macos import build
from tangent_checks import accept, prepare, score
from mesh_cases import source
from tangent_cases import ORDER, POINTS, UV0, UV1, invalid, panel, panels


class Tangents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()

    def load(self, case):
        result = prepare(case.write(self.folder))
        self.assertNotIn("error", result)
        scene = result["scene"]
        mesh, = scene["meshes"]
        primitive, = mesh["primitives"]
        return primitive, scene["instances"]

    def test_corner_streams_and_mirror_splits(self):
        for kind, case in panels():
            with self.subTest(case=case.name):
                p, _ = self.load(case)
                self.assertEqual(p["vertex_count"], 6)
                self.assertEqual(len(set(p["indices"])), 6)
                attrs = p["attributes"]
                self.assertIn("NORMAL", attrs)
                self.assertIn("TANGENT", attrs)
                for corner, vertex in enumerate(p["indices"]):
                    slot = ORDER[corner]
                    self.assertEqual(attrs["POSITION"][vertex], list(POINTS[slot]))
                    self.assertEqual(attrs["COLOR_0"][vertex], [slot / 4, 0.25, 1, 1])
                    self.assertEqual(attrs["TEXCOORD_0"][vertex], list(UV0[slot]))
                    self.assertEqual(attrs["TEXCOORD_1"][vertex], list(UV1[slot]))
                    self.assertEqual(attrs["NORMAL"][vertex], [0, 0, 1])
                    sign = 1 if corner < 3 else -1
                    direction = {"authored": (0.6, 0.8), "generated-u": (sign, 0)}.get(kind, (0, 1))
                    tangent = attrs["TANGENT"][vertex]
                    self.assertEqual(tangent[3], sign)
                    for actual, expected in zip(tangent[:3], (*direction, 0)):
                        self.assertAlmostEqual(actual, expected, delta=1e-6)

    def test_world_winding_and_handedness_follow_composed_transform(self):
        p, instances = self.load(source("panel.glb", *panel()))
        self.assertEqual([item["node"] for item in instances], [0, 2, 4])
        self.assertTrue(p.get("double_sided"))
        for item, parity in zip(instances, (1, -1, 1)):
            self.assertEqual(item.get("front_face"), "cw" if parity < 0 else "ccw")
            self.assertEqual([item["frames"][i]["sign"] for i in p["indices"]], [parity]*3 + [-parity]*3)

    def test_flat_normals_split_a_crease_without_a_normal_map(self):
        p, _ = self.load(source("crease.glb", *panel(normals=False, mapped=False, fault="crease")))
        self.assertEqual(p["vertex_count"], 6)
        self.assertNotIn("TANGENT", p["attributes"])
        self.assertEqual([p["attributes"]["NORMAL"][i] for i in p["indices"]],
                         [[0, 0, 1]]*3 + [[-1, 0, 0]]*3)

    def test_identical_corners_remain_indexed(self):
        p, _ = self.load(source("smooth.glb", *panel(fault="smooth")))
        self.assertIn("TANGENT", p["attributes"])
        self.assertEqual(p["vertex_count"], 4)
        self.assertEqual(p["indices"][1:3], p["indices"][3::2])

    def test_reject_invalid_frames_without_partial_results(self):
        for case in invalid():
            with self.subTest(case=case.name):
                result = prepare(case.write(self.folder))
                self.assertNotIn("scene", result)
                self.assertEqual((result["error"]["code"], result["error"]["at"]), case.error)

    def test_tilted_panel_normals_within_one_degree_on_each_side(self):
        for kind, case in panels():
            with self.subTest(case=case.name):
                scene = prepare(case.write(self.folder))["scene"]
                self.assertTrue(scene["meshes"][0]["primitives"][0].get("double_sided"))
                accept(score(kind, scene))

    def test_inverted_authored_sign_breaks_both_handedness_and_normal_checks(self):
        case = source("inverted.glb", *panel(authored=True, fault="inverted"))
        scene = prepare(case.write(self.folder))["scene"]
        self.assertTrue(scene["meshes"][0]["primitives"][0].get("double_sided"))
        rows = score("authored", scene)
        with self.assertRaisesRegex(ValueError, "handedness"):
            accept(rows)
        for row in rows:
            if row["patch"] == "right":
                self.assertAlmostEqual(row["error_degrees"], 50.753867, delta=1e-4)
            else:
                self.assertLessEqual(row["error_degrees"], 1)
        for row in rows:
            row["world_sign"] = row["expected_sign"]
        with self.assertRaisesRegex(ValueError, "normal error"):
            accept(rows)

    def test_generation_accepts_source_profile_rounding_in_smooth_normals(self):
        doc, data = panel(uv=0)
        normal = doc["meshes"][0]["primitives"][0]["attributes"]["NORMAL"]
        start = doc["bufferViews"][doc["accessors"][normal]["bufferView"]]["byteOffset"]
        for i in range(4):
            # A valid smooth normal within the decoder's 1e-4 squared-length tolerance.
            struct.pack_into("<3f", data, start + 12*i, 0.800032, 0, 0.600024)
        p, _ = self.load(source("smooth-normal.glb", doc, data))
        for i, t in enumerate(p["attributes"]["TANGENT"]):
            n = p["attributes"]["NORMAL"][i]
            self.assertAlmostEqual(sum(a*b for a, b in zip(t[:3], n, strict=True)), 0, delta=1e-6)
            self.assertAlmostEqual(t[0], 0.6 * t[3], delta=1e-6)
            self.assertAlmostEqual(t[2], -0.8 * t[3], delta=1e-6)

    def test_per_primitive_uv_selection_and_sidedness(self):
        doc, data = panel(uv=0)
        doc["materials"][0]["doubleSided"] = False
        doc["materials"].append(dict(doubleSided=True, normalTexture=dict(index=0, texCoord=1)))
        primitives = doc["meshes"][0]["primitives"]
        primitives.append(deepcopy(primitives[0]))
        primitives[1]["material"] = 1
        scene = prepare(source("two.glb", doc, data).write(self.folder))["scene"]
        first, second = scene["meshes"][0]["primitives"]
        self.assertFalse(first["double_sided"])
        self.assertTrue(second["double_sided"])
        self.assertEqual(first["attributes"]["TANGENT"][first["indices"][0]], [1, 0, 0, 1])
        self.assertEqual(second["attributes"]["TANGENT"][second["indices"][0]], [0, 1, 0, 1])
        self.assertNotIn("back", scene["instances"][0]["frames"][0])

    def test_flat_normals_discard_even_an_invalid_authored_sign(self):
        p, _ = self.load(source("ignore.glb", *panel(normals=False, authored=True, fault="sign")))
        self.assertEqual([p["attributes"]["TANGENT"][i] for i in p["indices"]],
                         [[0, 1, 0, 1]]*3 + [[0, 1, 0, -1]]*3)

    def test_unresolvable_world_projection_returns_a_diagnostic(self):
        doc, data = panel(authored=True)
        tangent = doc["meshes"][0]["primitives"][0]["attributes"]["TANGENT"]
        start = doc["bufferViews"][doc["accessors"][tangent]["bufferView"]]["byteOffset"]
        for i in range(6):
            struct.pack_into("<3f", data, start + 16*i, 1, 0, 1e-5)
        # Scaling the small axial component swamps both transverse components
        # after this 45-degree turn. A zero cross product cannot be normalized.
        doc["nodes"] = [dict(mesh=0, matrix=[1e-25, 0, 1e-25, 0, 0, 1, 0, 0,
                                             -1e20, 0, 1e20, 0, 0, 0, 0, 1])]
        doc["scenes"] = [dict(nodes=[0])]
        result = prepare(source("extreme.glb", doc, data).write(self.folder))
        self.assertNotIn("scene", result)
        self.assertEqual(result["error"]["code"], "world-tangent")
        self.assertEqual(result["error"]["at"], "/nodes/0")

    def test_normalize_large_and_subnormal_probe_directions(self):
        from mesh_input import process_tangents
        path = source("unit.glb", *panel(uv=0)).write(self.folder)
        for scale in (5e-324, 1.6e308):
            with self.subTest(scale=scale):
                scene = process_tangents(path, probe=(scale, scale, 0))["scene"]
                slot = scene["meshes"][0]["primitives"][0]["indices"][0]
                normal = scene["instances"][0]["frames"][slot]["front"]
                for actual, expected in zip(normal, [2**-0.5, 2**-0.5, 0], strict=True):
                    self.assertAlmostEqual(actual, expected)
