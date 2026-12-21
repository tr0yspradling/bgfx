import unittest
import numpy as np

from run_ktx_macos import parse, pattern, check_points, linear_probes


class KtxSampling(unittest.TestCase):
    def test_headers_and_finite(self):
        for name in ('compact', 'basis', 'diffuse', 'specular', 'source'):
            raw = pattern(name)
            parse(name, raw)
            for broken in (raw[:-1], raw+b'!', raw[:16]+bytes(4)+raw[20:],
                           raw[:64]+bytes(4)+raw[68:], raw[:-4]+b'\xff'*4):
                with self.assertRaises(ValueError):
                    parse(name, broken)

    def test_point_controls(self):
        levels = parse('specular', pattern('specular'))
        for level, expected in enumerate(levels):
            sample = expected.astype(np.float32)
            check_points(sample, expected)
            flipped = sample.copy()
            flipped[3] = sample[3, ::-1]
            with self.assertRaises(ValueError):
                check_points(flipped, expected)
            if level:
                with self.assertRaises(ValueError):
                    check_points(levels[level-1][:, ::2, ::2], expected)

    def test_edge_and_mip(self):
        levels = parse('specular', pattern('specular'))
        probes = linear_probes(levels, 0)
        self.assertEqual(probes.shape, (6, 5, 4))
        np.testing.assert_array_equal(probes[:,0,1], .75)
        # +X left edge touches +Z, right edge touches -Z.
        np.testing.assert_array_equal(probes[0,:,0], [2,17,33,5,9])

    def test_identity(self):
        from run_ktx_macos import identity
        valid = 'aB'*32
        self.assertEqual(identity(None,None,None),[])
        self.assertEqual(identity('.',valid,valid),[valid.lower()]*2)
        for broken in (None,'','0'*63,'0'*65,'gg'*32, 'ab'*31+'  ', valid+'\n'):
            with self.assertRaises(ValueError):
                identity('.',valid,broken)
            with self.assertRaises(ValueError):
                identity('.',broken,valid)
        with self.assertRaises(ValueError):
            identity(None,valid,valid)

    def test_bounded_files(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from run_ktx_macos import bounded
        with TemporaryDirectory() as d:
            folder = Path(d).resolve()
            src = folder/'environment.bin'
            src.write_bytes(bytes(436))
            self.assertEqual(bounded(src,436),bytes(436))
            for size in (435,437):
                with self.assertRaises(ValueError):
                    bounded(src,size)
            link = folder/'link'
            link.symlink_to(src)
            with self.assertRaises(ValueError):
                bounded(link,436)
            link.unlink()
            link.hardlink_to(src)
            with self.assertRaises(ValueError):
                bounded(link,436)
