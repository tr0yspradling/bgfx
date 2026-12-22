"""LIGHT-01 source conversion and prepared world-space light records."""

import math
from pathlib import Path
import platform
import struct
import sys
import tempfile
import unittest

if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
    raise unittest.SkipTest("The offline asset build requires Apple Silicon")

from build_asset_macos import BGFX, build
from asset_source import Rejection
from schema_cases import binary_document, document, encode, glb

sys.path.insert(0, str(BGFX / "tools/pbr-assetc"))
from asset_pack import prepare

KHR = "KHR_lights_punctual"


def illuminate(doc, lights, refs):
    doc.update(extensionsUsed=[KHR], extensions={KHR: dict(lights=lights)})
    for ref in refs:
        doc["scenes"][0]["nodes"].append(len(doc["nodes"]))
        doc["nodes"].append(dict(extensions={KHR: dict(light=ref)}))
    return doc


class LightPack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build()

    def pack(self, doc, payload=None, scene=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ("lit.glb" if payload else "lit.gltf")
            path.write_bytes(glb(doc, payload) if payload else encode(doc))
            return prepare(path, scene)

    def test_transform_and_defaults(self):
        results = []
        for binary in (False, True):
            with self.subTest(binary=binary):
                doc, payload = binary_document() if binary else (document(), None)
                illuminate(doc, [dict(type="directional", intensity=40), dict(type="point"),
                                 dict(type="spot", spot={}, intensity=100, range=6, color=[1, .25, .5])], [0, 1, 2])
                if binary:
                    doc["extensionsRequired"] = [KHR]
                doc["scenes"][0]["nodes"] = [0, 1]
                doc["nodes"][1].update(children=[3, 2], translation=[1, 2, 3],
                                       scale=[2, 3, 4], rotation=[.5, .5, .5, .5])
                doc["nodes"][3].update(translation=[1, 2, 3])
                data, manifest = self.pack(doc, payload)
                self.assertEqual(manifest["warnings"], [])
                self.assertEqual(struct.unpack_from("<3I", data, 8), (2, len(data), 9))
                self.assertEqual(struct.unpack_from("<8I", data, 576),
                                 (9, 1, 1, len(data)-168, 168, 3, 56, 0))
                sun, spot, point = struct.iter_unpack("<I13f", data[-168:])
                self.assertEqual(sun, (0, 1, 2, 3, -1, 0, 0, 1, 1, 1, 40, 0, 0, 0))
                self.assertEqual(spot[:-1], (2, 13, 4, 9, -1, 0, 0, 1, .25, .5, 100, 6, 0))
                self.assertAlmostEqual(spot[-1], math.pi/4)
                self.assertEqual(point, (1, 1, 2, 3, 0, 0, -1, 1, 1, 1, 1, 0, 0, 0))
                results.append(data)
        self.assertEqual(results[:1], results[1:])

    def test_scene_selection_and_limits(self):
        doc = illuminate(document(), [dict(type="point"), dict(type="directional"),
                                      dict(type="spot", spot=dict(innerConeAngle=.25, outerConeAngle=math.pi/2))],
                         [1] + [0, 2]*4 + [0, 1])
        doc["scenes"].extend([dict(nodes=[0]), dict(nodes=list(range(10))), dict(nodes=[0, 1, 11])])
        with self.assertRaisesRegex(ValueError, r"light-limit at /nodes/10/.*Maximum 8 point and spot"):
            self.pack(doc)
        with self.assertRaisesRegex(ValueError, r"light-limit at /nodes/11/.*Maximum 1 directional"):
            self.pack(doc, scene=3)
        data, manifest = self.pack(doc, scene=2)
        self.assertEqual(manifest["sections"]["lights"]["count"], 9)
        inner, outer = struct.unpack("<2f", data[-8:])
        self.assertEqual(inner, .25)
        self.assertAlmostEqual(outer, math.pi/2)
        unlit, manifest = self.pack(doc, scene=1)
        self.assertEqual(struct.unpack_from("<3I", unlit, 8), (1, len(unlit), 8))
        plain = document()
        plain["scenes"].append(dict(nodes=[0]))
        self.assertEqual(unlit, self.pack(plain, scene=1)[0])

    def test_invalid_records(self):
        for row, field in (
                (dict(type="area"), "type"),
                (dict(type="point", color=[1, 2, 0]), "color/1"),
                (dict(type="point", color=[1, 0]), "color"),
                (dict(type="point", intensity=False), "intensity"),
                (dict(type="point", intensity=-1), "intensity"),
                (dict(type="point", intensity=1e50), "intensity"),
                (dict(type="point", range=0), "range"),
                (dict(type="point", range=1e-50), "range"),
                (dict(type="directional", range=2), "range"),
                (dict(type="point", spot={}), "spot"),
                (dict(type="spot"), "spot"),
                (dict(type="spot", spot=dict(innerConeAngle=.5, outerConeAngle=.5)), "spot"),
                (dict(type="spot", spot=dict(innerConeAngle=-.1)), "spot/innerConeAngle"),
                (dict(type="spot", spot=dict(outerConeAngle=1.6)), "spot/outerConeAngle")):
            with self.subTest(light=row):
                with self.assertRaises(Rejection) as error:
                    self.pack(illuminate(document(), [row], [0]))
                self.assertEqual(error.exception.at, f"/extensions/{KHR}/lights/0/{field}")
        with self.assertRaisesRegex(ValueError, "Cone cosines"):
            self.pack(illuminate(document(), [dict(type="spot", spot=dict(outerConeAngle=.00001))], [0]))

    def test_reference_and_extension_diagnostics(self):
        doc = illuminate(document(), [dict(type="point")], [1])
        with self.assertRaises(Rejection) as error:
            self.pack(doc)
        self.assertEqual(error.exception.at, f"/nodes/1/extensions/{KHR}/light")
        doc["nodes"][1]["extensions"][KHR]["light"] = 0
        doc["extensionsUsed"].append("VENDOR_missing")
        self.assertEqual(self.pack(doc)[1]["warnings"], ["VENDOR_missing"])
        doc["extensionsRequired"] = [KHR, "VENDOR_missing"]
        with self.assertRaises(Rejection) as error:
            self.pack(doc)
        self.assertEqual(error.exception.at, "/extensionsRequired/1")
