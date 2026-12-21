"""Host-only KTX1 encoder controls. Compare complete containers with struct.pack."""
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[2]/"tools/pbr-bake"


def reference():
    magic = b"\xabKTX 11\xbb\r\n\x1a\n"
    expected = bytearray()
    for levels in (1, 2, 3):
        expected.extend(struct.pack("<12s13I", magic, 0x04030201, 0x140B, 2, 0x1908,
                                    0x881A, 0x1908, 4, 4, 0, 0, 6, levels, 0))
        for edge in (4, 2, 1)[:levels]:
            expected.extend(struct.pack("<I", edge**2 * 8))
            pixels = [(i, edge, i/32) for i in range(6*edge**2)]
            if edge == 4:
                pixels[0] = (1+2**-11, 1+3*2**-11, 65504)
                pixels[1] = (2**-25+2**-48, 2**-14-2**-25, 4-2**-10)
            for rgb in pixels:
                expected.extend(struct.pack("<4e", *rgb, 1))
    expected.extend(struct.pack("<12s14I", magic, 0x04030201, 0x140B, 2, 0x1908,
                                0x881A, 0x1908, 128, 128, 0, 0, 6, 1, 0, 128**2*8))
    for code in range(6*128**2):
        rgb = [0, 0, 0]
        if 0 < code < 0x7bff:
            pair = struct.unpack("<2e", struct.pack("<2H", code, code+1))
            bits, = struct.unpack("<I", struct.pack("<f", sum(pair)/2))
            rgb = struct.unpack("<3f", struct.pack("<3I", bits-1, bits, bits+1))
        expected.extend(struct.pack("<4e", *rgb, 1))
    for count, fmt, internal in [(1, 0x1903, 0x822E), (4, 0x1908, 0x8814)]:
        expected.extend(struct.pack("<12s14I", magic, 0x04030201, 0x1406, 4, fmt,
                                    internal, fmt, 3, 2, 0, 0, 1, 1, 0, 24*count))
        data = [-0.0, 2**-149, (2-2**-23)*2**127] + [i/8 for i in range(3, 6*count)]
        expected.extend(struct.pack(f"<{len(data)}f", *data))
    return bytes(expected)


class KtxWriterTests(unittest.TestCase):
    def test_containers(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder)/"probe"
            subprocess.run(["xcrun", "clang++", "-std=c++20", "-fno-exceptions", "-fno-rtti",
                            "-ffp-contract=off", "-O3", "-Wall", "-Wextra", "-Werror", "-pedantic",
                            "-I", TOOLS, HERE/"ktx_writer.cpp", TOOLS/"ktx.cpp", "-o", binary], check=True)
            self.assertEqual(reference(), subprocess.check_output([binary]))


if __name__ == "__main__":
    unittest.main()
