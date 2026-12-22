"""Additional ASSET-03 pixel format and decoder limits."""

from pathlib import Path
import platform
import struct
import tempfile
import unittest
import zlib

if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
    raise unittest.SkipTest("Native texture inspection requires Apple Silicon")

from build_asset_macos import build
from mesh_input import process_textures
from texture_cases import gray_jpeg, png, rgb_jpeg, triangle


def indexed(width=1, height=1, scanline=b"\x00\x80"):
    # A one-bit index into a two-entry palette. Ignore embedded color hints.
    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))

    header = struct.pack(">2I5B", width, height, 1, 3, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"gAMA", struct.pack(">I", 100000))
            + chunk(b"PLTE", bytes([0, 0, 0, 255, 128, 0])) + chunk(b"tRNS", bytes([255, 64]))
            + chunk(b"IDAT", zlib.compress(scanline)) + chunk(b"IEND", b""))


class TextureCodecs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build()

    def inspect(self, image):
        material = dict(alphaMode="MASK", pbrMetallicRoughness=dict(baseColorTexture=dict(index=0)))
        case = triangle("codec.glb", pictures=[image], material=material, colors=None)
        with tempfile.TemporaryDirectory() as folder:
            return process_textures(case.write(Path(folder).resolve()))

    def test_palette_transparency_preserves_unassociated_color(self):
        row = self.inspect(indexed())["scene"]["probes"][0]
        for actual, expected in zip(row["base_color"], [1, 0.21586050, 0, 64/255], strict=True):
            self.assertAlmostEqual(actual, expected, delta=1e-6)
        self.assertFalse(row["front"]["color"])

    def test_sixteen_bit_alpha_on_either_side_of_cutoff(self):
        image = png([(1, 0, 0, 32767), (2, 0, 0, 32768)], bits=16)
        rows = self.inspect(image)["scene"]["probes"]
        for row, value in zip(rows[:2], [32767, 32768], strict=True):
            self.assertAlmostEqual(row["base_color"][3], value/65535, delta=1e-7)
            self.assertEqual(row["front"]["color"], value == 32768)

    def test_invalid_scanline_and_large_dimensions(self):
        jpeg = gray_jpeg().replace(b"\x08\x00\x01\x00\x02", b"\x08\x00\x01\x20\x01")
        for name, image, code in (("oversized inflate", indexed(scanline=bytes(4096)), "image-decode"),
                                  ("PNG total", indexed(4097, 4096), "limit"),
                                  ("JPEG width", jpeg, "limit")):
            with self.subTest(name=name):
                result = self.inspect(image)
                self.assertNotIn("scene", result)
                self.assertEqual(result["error"]["code"], code)
                self.assertEqual(result["error"]["at"], "/images/0")

    def test_incomplete_or_unbounded_datastream(self):
        data = gray_jpeg()
        no_scan = data[:data.index(b"\xff\xda")] + data[-2:]
        # A start marker in the body of a comment cannot stand in for a scan.
        fake = no_scan[:-2] + b"\xff\xfe\x00\x05\xff\xda\x31" + data[-2:]
        for name, raw in (("no scan", no_scan), ("empty scan", data[:-3] + data[-2:]),
                          ("false marker", fake), ("PNG trailing bytes", indexed() + b"extra"),
                          ("two PNG trailers", indexed() + indexed()[-12:])):
            with self.subTest(name=name):
                result = self.inspect(raw)
                self.assertNotIn("scene", result)
                self.assertEqual(result["error"]["code"], "image-decode")
                self.assertEqual(result["error"]["at"], "/images/0")

    def test_sequential_and_progressive_rgb_scans(self):
        for progressive in (False, True):
            with self.subTest(progressive=progressive):
                probe = self.inspect(rgb_jpeg(progressive))["scene"]["probes"][0]
                for value, ref in zip(probe["base_color"], (0.35153260, 0.11697067, 0.43415364, 1), strict=True):
                    self.assertAlmostEqual(value, ref, delta=1e-6)
