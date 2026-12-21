"""ASSET-01 source contract. All expectations are independent of the reader."""

from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from asset_source import LIMITS
from schema_cases import (EXPECTED, binary_document, changed, chunk, container, document, encode, glb,
                          positives, rejections, relative_files, swatch, uri)
from asset_schema import inspect_asset


class Sources(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "asset"
        self.root.mkdir()
        relative_files(self.root)

    def read(self, data, **kwargs):
        name = "triangle.glb" if data.startswith(b"glTF") else "triangle.gltf"
        path = self.root / name
        path.write_bytes(data)
        return inspect_asset(path, **kwargs)

    def check_error(self, data, code, at):
        result = self.read(data)
        self.assertEqual(result.get("error", {}).get("code"), code, result)
        self.assertEqual(result["error"]["at"], at)
        self.assertNotIn("scene", result)

    def test_storage_does_not_change_the_scene(self):
        for case in positives():
            with self.subTest(name=case.name):
                result = inspect_asset(case.write(self.root))
                self.assertEqual(result.get("scene"), EXPECTED)
                self.assertEqual(result["warnings"], [case.warning] if case.warning else [])

    def test_rejects_before_returning_a_scene(self):
        for case in rejections():
            with self.subTest(name=case.name):
                source = case.write(self.root)
                result = inspect_asset(source)
                self.assertEqual(result, inspect_asset(source))
                self.assertNotIn("scene", result)
                self.assertIn("error", result)
                error = result["error"]
                self.assertEqual((error["code"], error["at"]), case.error)
                self.assertEqual(error["source"], case.name)
                self.assertTrue(error["message"])

    def test_changes_are_visible_in_the_right_field(self):
        for case, key in zip(changed(), ("images", "accessors", "materials", "accessors", "materials"),
                             strict=True):
            with self.subTest(name=case.name):
                result = inspect_asset(case.write(self.root))
                self.assertIn("scene", result)
                actual = result["scene"]
                self.assertEqual({k for k in EXPECTED if actual.get(k) != EXPECTED[k]}, {key})
                if case.name == "opaque.gltf":
                    self.assertEqual(actual["materials"][0]["alphaMode"], "OPAQUE")

    def test_core_material_defaults(self):
        doc = document()
        doc["materials"] = [{}]
        result = self.read(encode(doc))
        self.assertIn("scene", result)
        self.assertEqual(result["scene"]["materials"], [
            {"alphaMode": "OPAQUE", "doubleSided": False, "baseColor": [1, 1, 1, 1],
             "metallic": 1, "roughness": 1, "emissive": [0, 0, 0]}])

    def test_omitted_sampler_matches_explicit_repeat_and_auto_filtering(self):
        doc = document()
        doc["samplers"] = [{}]
        expected = self.read(encode(doc))
        self.assertEqual(expected["scene"]["samplers"], [{"wrapS": 10497, "wrapT": 10497}])
        doc["samplers"] = [{"wrapS": 10497, "wrapT": 10497}]
        self.assertEqual(self.read(encode(doc)), expected)
        packed, data = binary_document()
        del packed["samplers"], packed["textures"][0]["sampler"]
        self.assertEqual(self.read(glb(packed, data)), expected)

    def test_omitted_material_matches_explicit_default(self):
        doc = document()
        doc["materials"] = [{}]
        expected = self.read(encode(doc))
        doc["materials"] = [{"alphaMode": "OPAQUE", "alphaCutoff": 0.9}]
        self.assertEqual(self.read(encode(doc)), expected)
        packed, data = binary_document()
        del packed["materials"], packed["meshes"][0]["primitives"][0]["material"]
        self.assertEqual(self.read(glb(packed, data)), expected)

    def test_implicit_defaults_do_not_create_addressable_source_entries(self):
        doc = document()
        del doc["samplers"], doc["textures"][0]["sampler"]
        doc["textures"].append({"source": 0, "sampler": 0})
        self.check_error(encode(doc), "reference", "/textures/1/sampler")
        doc = document()
        primitives = doc["meshes"][0]["primitives"]
        primitives.append(dict(primitives[0]))
        del doc["materials"], primitives[0]["material"]
        self.check_error(encode(doc), "reference", "/meshes/0/primitives/1/material")

    def test_required_errors_identify_what_to_change(self):
        for case, term in (("required.gltf", "VENDOR_coating"), ("blend.glb", "BLEND"),
                           ("missing.gltf", "absent.bin")):
            path = next(c for c in rejections() if c.name == case).write(self.root)
            self.assertIn(term, inspect_asset(path).get("error", {}).get("message", ""))

    def test_glb_padding_is_never_part_of_a_view(self):
        doc, data = binary_document()
        doc["bufferViews"][3]["byteLength"] += 1
        self.check_error(glb(doc, data), "view-range", "/bufferViews/3")
        doc, data = binary_document()
        for padding in (b"\0", b"\t"):
            bad = chunk(b"JSON", encode(doc))[:-1] + padding
            self.check_error(container(bad, chunk(b"BIN\0", data)), "json", "document")

    def test_finite_unique_json_and_asset_version(self):
        for raw in (b'{"asset":{},"asset":{"version":"2.0"}}', b'{"scene":NaN}',
                    b'{"scene":1e900}', b'\xff', b'[]', b'{}{}'):
            with self.subTest(raw=raw):
                self.check_error(raw, "json", "document")
        doc = document()
        doc["asset"]["minVersion"] = "2.1"
        self.check_error(encode(doc), "asset-version", "/asset/minVersion")

    def test_resource_uris_cannot_leave_the_asset_root(self):
        outside = self.root.parent / "outside.png"
        outside.write_bytes(swatch())
        (self.root / "link.png").symlink_to(outside)
        for name in ("link.png", "../outside.png", "..%2foutside.png", "%5c..%5coutside.png",
                     "/outside.png", "file:///outside.png", "//remote/path", "bad%XX", "data/%00"):
            with self.subTest(name=name):
                doc = document()
                doc["images"][0]["uri"] = name
                self.check_error(encode(doc), "resource-path", "/images/0/uri")

    def test_no_coercion_of_invalid_material_values(self):
        for key, value in (("roughnessFactor", -0.01), ("metallicFactor", True),
                           ("baseColorFactor", [0, 0, 0, 1.01]), ("baseColorFactor", [1, 1, 1])):
            with self.subTest(key=key):
                doc = document()
                doc["materials"][0]["pbrMetallicRoughness"][key] = value
                self.check_error(encode(doc), "material-value", "/materials/0/pbrMetallicRoughness/" + key)
        doc = document()
        del doc["materials"][0]["alphaMode"]
        doc["materials"][0]["alphaCutoff"] = 0.5
        self.check_error(encode(doc), "material-value", "/materials/0/alphaCutoff")

    def test_material_roles_keep_their_own_texture_settings(self):
        doc = document()
        material = doc["materials"][0]
        material["pbrMetallicRoughness"]["metallicRoughnessTexture"] = {"index": 0}
        material["normalTexture"] = {"index": 0, "scale": 0.7}
        material["occlusionTexture"] = {"index": 0, "strength": 0.15}
        material["emissiveTexture"] = {"index": 0}
        result = self.read(encode(doc))
        self.assertIn("scene", result)
        m = result["scene"]["materials"][0]
        self.assertEqual(m["metallicRoughnessTexture"], {"index": 0, "texCoord": 0})
        self.assertEqual(m["emissiveTexture"], {"index": 0, "texCoord": 0})
        self.assertEqual(m["occlusionTexture"], {"index": 0, "texCoord": 0, "strength": 0.15})
        self.assertEqual(m["normalTexture"], {"index": 0, "texCoord": 0, "scale": 0.7})

    def test_second_uv_set_must_be_available(self):
        doc = document()
        doc["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["texCoord"] = 1
        self.check_error(encode(doc), "missing-uv", "/meshes/0/primitives/0/attributes")
        doc["meshes"][0]["primitives"][0]["attributes"]["TEXCOORD_1"] = 1
        result = self.read(encode(doc))
        self.assertIn("scene", result)
        self.assertEqual(result["scene"]["materials"][0]["baseColorTexture"]["texCoord"], 1)

    def test_integral_json_numbers_are_indices(self):
        doc = document()
        doc["scene"] = 0.0
        doc["accessors"][0]["count"] = 3.0
        self.assertEqual(self.read(encode(doc)).get("scene"), EXPECTED)

    def test_image_signatures_and_views(self):
        doc = document()
        for content in (b"invalid", swatch()[:9]):
            doc["images"][0]["uri"] = uri("image/png", content)
            self.check_error(encode(doc), "image-format", "/images/0")
        doc["images"][0]["uri"] = uri("image/jpeg", swatch())
        self.check_error(encode(doc), "image-format", "/images/0")
        doc, data = binary_document()
        doc["images"][0]["bufferView"] = -1
        self.check_error(glb(doc, data), "reference", "/images/0/bufferView")

    def test_jpeg_dimensions_in_both_representations(self):
        # Original 2 x 1 grayscale block. One quantization table and
        # single-symbol DC / end-of-block codes produce neutral gray.
        def segment(marker, payload):
            return struct.pack(">BBH", 255, marker, len(payload) + 2) + payload

        codes = b"\x01" + bytes(16)
        jpeg = (b"\xff\xd8" + segment(0xdb, b"\0" + b"\x01" * 64)
                + segment(0xc0, bytes([8, 0, 1, 0, 2, 1, 1, 17, 0]))
                + segment(0xc4, b"\0" + codes + b"\x10" + codes)
                + segment(0xda, bytes([1, 1, 0, 0, 63, 0])) + b"\x3f\xff\xd9")
        doc = document()
        doc["images"][0]["uri"] = uri("image/jpeg", jpeg)
        image = self.read(encode(doc))["scene"]["images"][0]
        self.assertEqual((image["mimeType"], image["width"], image["height"]), ("image/jpeg", 2, 1))
        packed, data = binary_document()
        packed["images"][0]["mimeType"] = "image/jpeg"
        packed["bufferViews"][3]["byteLength"] = len(jpeg)
        packed["buffers"][0]["byteLength"] = 68 + len(jpeg)
        self.assertEqual(self.read(glb(packed, data[:68] + jpeg))["scene"]["images"], [image])
        for content in (jpeg[:73], jpeg[:5] + b"\xff" * 2, b"\xff\xd8\xff\xda\0\2"):
            doc["images"][0]["uri"] = uri("image/jpeg", content)
            self.check_error(encode(doc), "image-format", "/images/0")

    def test_scene_selection(self):
        doc = document()
        doc["scenes"].append({"nodes": [0]})
        del doc["scene"]
        self.check_error(encode(doc), "ambiguous-scene", "/scene")
        result = self.read(encode(doc), scene=1)
        self.assertEqual(result.get("scene", {}).get("scene"), 1)
        for bad in (-1, 2, True, 0.1):
            doc["scene"] = bad
            self.check_error(encode(doc), "reference", "/scene")

    def test_structural_checks_without_mesh_processing(self):
        doc = document()
        doc["accessors"][0]["max"][0] = -3
        self.check_error(encode(doc), "bounds", "/accessors/0")
        doc = document()
        doc["nodes"][0]["translation"] = [0, None, 0]
        self.check_error(encode(doc), "structure", "/nodes/0/translation")
        doc = document()
        doc["scenes"].append({"nodes": [42]})
        self.check_error(encode(doc), "reference", "/scenes/1/nodes/0")

    def test_selection_does_not_mask_invalid_declarations(self):
        doc = document()
        doc["scene"] = 9
        result = self.read(encode(doc), scene=0)
        self.assertEqual(result.get("error", {}).get("at"), "/scene")

    def test_scene_and_child_arrays_have_unique_references(self):
        doc = document()
        doc["scenes"][0]["nodes"] = [0, 0]
        with self.subTest(field="nodes"):
            self.check_error(encode(doc), "structure", "/scenes/0/nodes")
        doc = document()
        doc["nodes"].append({"children": [0, 0]})
        with self.subTest(field="children"):
            self.check_error(encode(doc), "structure", "/nodes/1/children")

    def test_opaque_metadata_is_still_bounded(self):
        doc = document()
        doc["extras"] = {"extensions": {"user": 1}}
        self.assertEqual(self.read(encode(doc)).get("scene"), EXPECTED)
        doc["extras"] = [0] * 65537
        self.check_error(encode(doc), "limit", "/extras")
        doc = document()
        doc["extensionsUsed"] = ["VENDOR_lens"]
        doc["extensions"] = {"VENDOR_lens": {"values": [0] * 65537}}
        self.check_error(encode(doc), "limit", "/extensions/VENDOR_lens/values")

    def test_resource_limits_apply_before_decoding(self):
        doc = document()
        doc["buffers"][0]["byteLength"] = 2**40
        self.check_error(encode(doc), "limit", "/buffers/0/byteLength")
        doc = document()
        doc["images"][0]["uri"] = uri("image/png", swatch()[:16] + struct.pack(">II", 8192, 8192) + swatch()[24:])
        self.check_error(encode(doc), "limit", "/images/0")

    def test_resource_budgets_are_cumulative(self):
        doc = document()
        with patch.dict(LIMITS, resource_bytes=66 + len(swatch()) - 1):
            self.check_error(encode(doc), "limit", "/images/0/uri")
        doc["images"] *= 2
        with patch.dict(LIMITS, pixels=7):
            self.check_error(encode(doc), "limit", "/images/1")
        doc, data = binary_document()
        with patch.dict(LIMITS, resource_bytes=len(data)):
            self.assertEqual(self.read(glb(doc, data)).get("scene"), EXPECTED)


if __name__ == "__main__":
    unittest.main()
