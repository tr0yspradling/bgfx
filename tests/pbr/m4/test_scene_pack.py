"""ASSET-01 prepared scene values shared by JSON glTF and GLB."""

from pathlib import Path
import platform
import struct
import sys
import tempfile
import unittest

if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
    raise unittest.SkipTest("The offline asset build requires Apple Silicon")

from build_asset_macos import BGFX, build
from texture_cases import COL0, COLORS, NORMALS, UV0, UV1, triangle
from texture_checks import decode, normal

sys.path.insert(0, str(BGFX / "tools/pbr-assetc"))
from asset_pack import prepare


class ScenePack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build()

    def equivalent_sections(self, name, **options):
        with tempfile.TemporaryDirectory() as tmp:
            data, manifest = prepare(triangle(name + ".gltf", **options).write(Path(tmp)))
            binary, other = prepare(triangle(name + ".glb", **options).write(Path(tmp)))
        self.assertEqual(data, binary)
        self.assertEqual(manifest["sections"], other["sections"])
        return {key: data[s["offset"]:s["offset"] + s["length"]]
                for key, s in manifest["sections"].items()}

    def test_painted_equivalence(self):
        parts = self.equivalent_sections("painted")
        positions = ((0, 0, 0), (1, 0, 0), (0, 1, 0))
        basis = (0, 0, 1, 1, 0, 0, 1)
        self.assertEqual(list(struct.iter_unpack("<18f", parts["vertices"])),
                         [p + basis + UV0[i] + UV1[i] + COL0[i] for i, p in enumerate(positions)])
        self.assertEqual(struct.unpack("<3I", parts["indices"]), (0, 1, 2))
        self.assertEqual(struct.unpack("<8I6f", parts["primitives"]),
                         (0, 0, 0, 31, 0, 3, 0, 3, 0, 0, 0, 1, 1, 0))
        self.assertEqual(list(struct.iter_unpack("<4I16f", parts["instances"])),
                         [(node, 0, 0, 1, x, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
                          for node, x in enumerate((1, -1))])

        material = parts["materials"]
        self.assertEqual(struct.unpack_from("<12fI", material),
                         (1, .5, .75, 1, .25, .5, .75, .5, .5, 1, .25, .5, 1))
        bindings = ((0, 0), (1, 0), (1, 0), (2, 1), (0, 1))
        self.assertEqual(list(struct.iter_unpack("<6I", material[52:])),
                         [b + (33071, 33071, 9728, 9728) for b in bindings])
        self.assertEqual(list(struct.iter_unpack("<6I", parts["views"])),
                         [(0, 0, 2, 2, 0, 2), (0, 1, 2, 2, 2, 2), (1, 2, 2, 2, 4, 2)])
        self.assertEqual(list(struct.iter_unpack("<4I", parts["mips"])),
                         [(2, 2, 0, 64), (1, 1, 64, 16), (2, 2, 80, 64),
                          (1, 1, 144, 16), (2, 2, 160, 64), (1, 1, 224, 16)])

        color = [(decode(r), decode(g), decode(b), a/255) for r, g, b, a in COLORS]
        data = [tuple(c/255 for c in pixel) for pixel in COLORS]
        signed = [(2*r/255-1, 2*g/255-1, 2*b/255-1, a/255) for r, g, b, a in NORMALS]
        pixels = struct.unpack("<60f", parts["pixels"])
        for i, base in enumerate((color, data, signed)):
            mip = tuple(sum(channel)/4 for channel in zip(*base))
            if base is signed:
                mip = (*normal(mip[:3]), mip[3])
            with self.subTest(view=i):
                for actual, expected in zip(pixels[i*20:(i+1)*20], sum(base, ()) + mip, strict=True):
                    self.assertAlmostEqual(actual, expected, delta=1e-6)

    def test_plain_equivalence(self):
        parts = self.equivalent_sections("plain", material={}, pictures=(), uv0=None,
                                         uv1=None, tangent=False, colors=None)
        for name in ("views", "mips", "pixels"):
            self.assertEqual(parts[name], b"")
        self.assertEqual(struct.unpack("<12f31I", parts["materials"])[13::6], (0xffffffff,) * 5)
