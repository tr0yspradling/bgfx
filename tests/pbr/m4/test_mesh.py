"""ASSET-02 checks use real glTF and GLB files and independent hand calculations."""

from copy import deepcopy
from pathlib import Path
import platform
import struct
import tempfile
import unittest

if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
    raise unittest.SkipTest("The native mesh builder requires Apple Silicon")

from build_asset_macos import build
from mesh_cases import (ATTRIBUTES, INSTANCES, LOCAL, ORDER, POSITIONS, SCENE, equivalents, mesh,
                        rejections, source, wide_case, wide_rejections)
from mesh_input import process_mesh
from schema_cases import positives, rejections as schema_rejections, relative_files


class Mesh(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()

    def load(self, case, **kwargs):
        result = process_mesh(case.write(self.folder), **kwargs)
        self.assertNotIn("error", result)
        self.assertEqual(result["warnings"], [case.warning] if case.warning else [])
        self.assertIn("instances", result["scene"], "Expected processed geometry and mesh instances")
        return result["scene"]

    def test_index_widths_and_sequential_triangles(self):
        for case in equivalents():
            with self.subTest(case=case.name):
                scene = self.load(case)
                sequential = case.name.startswith("sequential")
                self.assertEqual(len(scene["meshes"]), 1)
                model, = scene["meshes"]
                self.assertEqual(model["bounds"], LOCAL)
                primitive, = model["primitives"]
                self.assertEqual(primitive["bounds"], LOCAL)
                self.assertEqual(primitive["indices"], list(range(6)) if sequential else ORDER)
                attributes = primitive["attributes"]
                self.assertEqual(set(attributes), set(ATTRIBUTES))
                for name, values in ATTRIBUTES.items():
                    self.assertEqual(len(attributes[name]), 6 if sequential else 4)
                    for i, slot in enumerate(primitive["indices"]):
                        self.assertEqual(len(attributes[name][slot]), len(values[ORDER[i]]))
                        for actual, expected in zip(attributes[name][slot], values[ORDER[i]]):
                            self.assertAlmostEqual(actual, expected, delta=1e-6)

    def test_hierarchy_preserves_local_vertices_and_transforms_the_box(self):
        scene = self.load(source("instances.glb", *mesh()))
        self.assertEqual(scene["bounds"], SCENE)
        self.assertEqual(len(scene["instances"]), 2)
        self.assertEqual(scene["meshes"][0]["primitives"][0]["attributes"]["POSITION"], POSITIONS)
        for actual, expected in zip(scene["instances"], INSTANCES):
            for key in ("node", "mesh", "world", "positions", "bounds"):
                self.assertEqual(actual[key], expected[key])
            # Parent scale makes the oblique child's world transform nonorthogonal.
            self.assertEqual(len(actual["normals"]), 4)
            for normal in actual["normals"]:
                self.assertEqual(len(normal), 3)
                for a, b in zip(normal, expected["normal"]):
                    self.assertAlmostEqual(a, b, delta=1e-6)

    def test_scene_selection_excludes_unreachable_instances(self):
        scene = self.load(source("other.gltf", *mesh()), scene=1)
        self.assertEqual(scene["scene"], 1)
        instance, = scene["instances"]
        self.assertEqual(instance["node"], 4)
        self.assertEqual(scene["bounds"], [[-102, -1, 1], [-98, 2, 3]])

    def test_schema_fixtures_decode_from_their_original_bytes(self):
        relative_files(self.folder)
        for case in positives():
            with self.subTest(case=case.name):
                scene = self.load(case)
                primitive, = scene["meshes"][0]["primitives"]
                self.assertEqual(primitive["attributes"]["POSITION"], POSITIONS[:3])
                self.assertEqual(primitive["attributes"]["TEXCOORD_0"], [[0, 1], [1, 1], [0.25, 0]])
                self.assertEqual(primitive["indices"], [0, 1, 2])
                self.assertEqual(primitive["material"], 0)
                self.assertEqual(scene["bounds"], [[-2, -1, 1], [1, 2, 1]])

    def test_source_rejections_survive_the_native_adapter(self):
        for case in schema_rejections():
            with self.subTest(case=case.name):
                result = process_mesh(case.write(self.folder))
                self.assertEqual(set(result), {"error", "reads"})
                self.assertEqual((result["error"]["code"], result["error"]["at"]), case.error)
                self.assertEqual(result["reads"], {"attributes": 0, "indices": 0})

    def test_layout_rejections_before_element_reads_and_index_rejections_before_attributes(self):
        for case in rejections():
            with self.subTest(case=case.name):
                result = process_mesh(case.write(self.folder))
                self.assertIn("error", result)
                self.assertNotIn("scene", result)
                error = result["error"]
                self.assertEqual((error["code"], error["at"]), case.error)
                self.assertEqual(error["source"], case.name)
                self.assertTrue(error["message"])
                code, _ = case.error
                if code not in ("bounds", "nonfinite", "normal") and case.name != "bound-overflow.glb":
                    self.assertIn("reads", result)
                    self.assertEqual(result["reads"]["attributes"], 0)
                    self.assertEqual(result["reads"]["indices"], 6 if code in ("restart", "index-range") else 0)

    def test_bad_second_primitive_stops_before_any_vertex_decode(self):
        doc, raw = mesh()
        primitives = doc["meshes"][0]["primitives"]
        primitives.append(deepcopy(primitives[0]))
        primitives[1]["indices"] = 6
        doc["accessors"].append(dict(doc["accessors"][5], byteOffset=0, count=3))
        struct.pack_into("<HH", raw, doc["bufferViews"][1]["byteOffset"], 2, 4)
        result = process_mesh(source("late.gltf", doc, raw).write(self.folder))
        self.assertIn("error", result)
        self.assertEqual(result["error"]["code"], "index-range")
        self.assertEqual(result["error"]["at"], "/accessors/6/1")
        self.assertEqual(result["reads"], {"attributes": 0, "indices": 8})

    def test_depth_limit_with_valid_flat_json(self):
        for depth in (64, 65):
            doc, raw = mesh()
            doc["scenes"] = [{"nodes": [0]}]
            doc["nodes"] = [{"children": [i + 1]} for i in range(depth - 1)] + [{"mesh": 0}]
            case = source(f"depth-{depth}.glb", doc, raw)
            if depth == 64:
                self.assertEqual(self.load(case)["bounds"], LOCAL)
            else:
                result = process_mesh(case.write(self.folder))
                self.assertEqual(result.get("error", {}).get("code"), "depth")
                self.assertEqual(result["reads"], {"attributes": 0, "indices": 0})

    def test_full_width_index_and_restart_inside_vertex_range(self):
        scene = self.load(wide_case(5125, 65537, 65536))
        primitive, = scene["meshes"][0]["primitives"]
        self.assertEqual(primitive["indices"], [0, 1, 65536])
        self.assertEqual(primitive["vertex_count"], 65537)
        self.assertEqual(primitive["bounds"], LOCAL)
        for case in wide_rejections():
            with self.subTest(case=case.name):
                result = process_mesh(case.write(self.folder))
                self.assertIn("error", result)
                self.assertEqual((result["error"]["code"], result["error"]["at"]), case.error)
                self.assertEqual(result["reads"], {"attributes": 0, "indices": 3})

    def test_aggregate_budget_counts_each_primitive_but_not_instances(self):
        from asset_source import glb
        doc, binary = glb(wide_case(5125, 65537, 65536).data)
        doc["meshes"][0]["primitives"] *= 16
        result = process_mesh(source("too-many.glb", doc, binary).write(self.folder))
        self.assertEqual(result.get("error", {}).get("code"), "limit")
        self.assertEqual(result["reads"], {"attributes": 0, "indices": 0})
        doc["meshes"][0]["primitives"] = doc["meshes"][0]["primitives"][:1]
        doc["nodes"] *= 16
        doc["scenes"][0]["nodes"] = list(range(16))
        result = process_mesh(source("shared.glb", doc, binary).write(self.folder))
        self.assertEqual(len(result["scene"]["instances"]), 16)
        self.assertEqual(result["reads"], {"attributes": 65537, "indices": 3})

    def test_negative_scale_preserves_local_geometry(self):
        doc, raw = mesh()
        doc["nodes"][0] = dict(mesh=0, scale=[-2, 1, 1])
        scene = self.load(source("reflected.glb", doc, raw))
        instance, = scene["instances"]
        self.assertEqual(instance["positions"][0], [4, 0, 1])
        self.assertEqual(instance["normals"][0], [-1, 0, 0])
        self.assertEqual(instance["bounds"], [[-4, -1, 1], [4, 2, 3]])
        self.assertEqual(scene["meshes"][0]["bounds"], LOCAL)

    def test_position_bounds_are_binary32_and_rgb_defaults_to_opaque(self):
        doc, raw = mesh()
        struct.pack_into("<f", raw, 8, -2.1)
        doc["accessors"][0]["min"][0] = -2.1
        doc["accessors"][4]["type"] = "VEC3"
        scene = self.load(source("rgb.glb", doc, raw))
        primitive, = scene["meshes"][0]["primitives"]
        self.assertAlmostEqual(primitive["bounds"][0][0], -2.1, delta=1e-6)
        self.assertEqual(primitive["attributes"]["COLOR_0"][2], [0, 0, 1, 1])
        doc["accessors"][0]["min"][0] = -2.100001
        result = process_mesh(source("wrong-min.glb", doc, raw).write(self.folder))
        self.assertEqual(result.get("error", {}).get("code"), "bounds")

    def test_two_buffer_offsets_and_primitive_materials(self):
        from schema_cases import Case, encode, uri
        doc, raw = mesh()
        view = doc["bufferViews"][1]
        start = view["byteOffset"]
        doc["buffers"] = [dict(byteLength=len(data), uri=uri("application/octet-stream", data))
                          for data in (raw[:start], raw[start:])]
        view.update(buffer=1, byteOffset=0)
        primitives = doc["meshes"][0]["primitives"]
        doc["materials"] = [dict(doubleSided=True)]
        primitives.insert(0, dict(primitives[0], material=0))
        scene = self.load(Case("split.gltf", encode(doc)))
        self.assertEqual([p["material"] for p in scene["meshes"][0]["primitives"]], [0, 1])
        self.assertEqual(scene["meshes"][0]["primitives"][1]["indices"], ORDER)


if __name__ == "__main__":
    unittest.main()
