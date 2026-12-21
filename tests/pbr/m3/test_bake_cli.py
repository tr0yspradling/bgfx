"""Exercise the native payload writer with pinned inputs supplied by the caller."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest


inputs = None
if __name__ == '__main__' and len(sys.argv) >= 5:
    inputs = tuple(map(Path, sys.argv[1:5]))
    del sys.argv[1:5]


@unittest.skipUnless(inputs, 'requires pbr-bake, sun.exr, table.bin and compact reference')
class BakeCLI(unittest.TestCase):
    def setUp(self):
        self.exe, self.sun, self.table, self.compact = inputs
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.sky = self.root / 'sky'
        self.sky.mkdir()
        self.basis = self.root / 'basis.ktx'
        self.args = ['--sky', self.sun, self.sky, 'linear-srgb', '2', '8']
        self.light = ['0', '0', '-7', '24000', '250', '130', '52']

    def invoke(self, *args, success=False):
        result = subprocess.run([self.exe.resolve(), *args], capture_output=True, timeout=240)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            if args[0] == '--sky':
                self.assertEqual(result.stdout, b'2048 1024\n')
        else:
            self.assertGreater(result.returncode, 0, args)
            self.assertTrue(result.stderr, args)

    def test_arguments(self):
        for args in [[], ['--wrong', self.basis, '8'], ['--basis', self.basis],
                     ['--basis', self.basis, '8', 'extra'], self.args[:-1],
                     self.args + self.light[:-1], self.args + self.light + ['0']]:
            self.invoke(*args)
        for value in ['', '0', '-1', ' 1', '1.0', '1x', '257', '4294967297']:
            self.invoke('--basis', self.basis, value)
        self.invoke(*self.args[:-1], '65')
        self.invoke(*self.args[:3], 'srgb', '1', '8')
        for value in ['0', '-1', '1 ', 'nan', 'inf', '1e999', '1e-500', '1e-8', '0x1p0', '１']:
            self.invoke(*self.args[:4], value, '8')
        self.assertFalse(self.basis.exists())
        self.assertEqual(list(self.sky.iterdir()), [])

    def test_input(self):
        bad = self.root / 'bad.exr'
        self.invoke('--sky', bad, *self.args[2:])
        bad.write_bytes(b'not an EXR')
        self.invoke('--sky', bad, *self.args[2:])
        self.invoke('--sky', self.sun, self.root / 'missing', *self.args[3:])
        self.assertEqual(list(self.sky.iterdir()), [])

    def test_lamp(self):
        for index, value in [(0, 'nan'), (2, '0'), (2, '7'), (3, '24000x'), (3, '4095'),
                             (3, '65537'), (4, '40000'), (5, '-1'), (6, 'inf')]:
            light = self.light.copy()
            light[index] = value
            self.invoke(*self.args, *light)
            self.assertEqual(list(self.sky.iterdir()), [])

    def test_collision(self):
        for path in [self.basis, self.sky / 'existing']:
            path.write_bytes(b'keep')
        self.invoke('--basis', self.basis, '8')
        self.invoke(*self.args)
        self.assertEqual(self.basis.read_bytes(), b'keep')
        self.assertEqual([p.read_bytes() for p in self.sky.iterdir()], [b'keep'])

    def payload(self, path, width, height, faces, levels, fmt, stride):
        data = path.read_bytes()
        self.assertEqual(data[:12], b'\xabKTX 11\xbb\r\n\x1a\n')
        self.assertEqual(struct.unpack_from('<I', data, 28)[0], fmt)
        self.assertEqual(struct.unpack_from('<7I', data, 36), (width, height, 0, 0, faces, levels, 0))
        pos = 64
        for level in range(levels):
            size = (width >> level) * (height >> level) * stride
            self.assertEqual(struct.unpack_from('<I', data, pos)[0], size)
            pos += 4 + size * faces
        self.assertEqual(pos, len(data))
        return data[68:]

    def test_basis(self):
        self.invoke('--basis', self.basis, '8', success=True)
        self.assertEqual(self.payload(self.basis, 256, 256, 1, 1, 0x8814, 16), self.table.read_bytes())

    def test_without_lamp(self):
        self.invoke(*self.args, success=True)
        self.assertEqual(self.payload(self.sky / 'compact.ktx', 512, 128, 1, 1, 0x822e, 4),
                         bytes(512 * 128 * 4))
        # Without a separate term the source cube must still contain the peak.
        data = self.payload(self.sky / 'source.ktx', 512, 512, 6, 10, 0x881a, 8)
        self.assertGreater(struct.unpack_from('<e', data, (5 * 512**2 + 256 * 513) * 8)[0], 100)

    def test_seam_sun(self):
        self.invoke(*self.args, *self.light, success=True)
        self.assertEqual({p.name for p in self.sky.iterdir()},
                         {'source.ktx', 'diffuse.ktx', 'specular.ktx', 'compact.ktx'})
        self.assertEqual(self.payload(self.sky / 'compact.ktx', 512, 128, 1, 1, 0x822e, 4),
                         self.compact.read_bytes())
        # The doubled sky has a flat residual. Only diffuse retains the sun.
        for name, edge, levels in [('source', 512, 10), ('specular', 256, 7), ('diffuse', 32, 1)]:
            data = self.payload(self.sky / (name + '.ktx'), edge, edge, 6, levels, 0x881a, 8)
            offset = (5 * edge**2 + (edge // 2) * (edge + 1)) * 8
            red, green, blue, alpha = struct.unpack_from('<4e', data, offset)
            self.assertEqual(alpha, 1.)
            if name == 'diffuse':
                self.assertGreater(red, .08)
            else:
                for actual, expected in zip((red, green, blue), (.05, .062, .098)):
                    self.assertAlmostEqual(actual, expected, delta=.0001)


if __name__ == '__main__':
    unittest.main()
