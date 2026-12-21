"""Offline encoder controls. Pass the native executable before unittest options."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


def frames():
    # Distinct quadrants, channels and timestamps expose flips, swaps and repeats.
    for i in range(6):
        for top in (True, False):
            left = bytes((30*i, 22, 206, 255) if top else (198, 33*i, 51, 255))
            right = bytes((42, 200, 28*i, 255) if top else (9, 35*i, 63, 255))
            yield (left * 96 + right * 96) * 64


binary = None
if __name__ == '__main__' and len(sys.argv)>1 and not sys.argv[1].startswith('-'):
    binary = Path(sys.argv.pop(1)).resolve()


@unittest.skipUnless(binary, 'requires the compiled native movie encoder')
class Movie(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raw = Path(tmp.name, 'input.bgra')
        self.movie = Path(tmp.name, 'turn.mp4')
        self.raw.write_bytes(b''.join(frames()))

    def encode(self, *args, success=False):
        result = subprocess.run([binary, self.raw, self.movie, *args],
                                capture_output=True, timeout=45)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        if success:
            return json.loads(result.stdout)
        self.assertEqual(result.stdout, b'')

    def test_round_trip(self):
        stats = self.encode('192', '128', '6', '24', success=True)
        self.assertEqual([stats[k] for k in ('width', 'height', 'frames', 'fps')],
                         [192, 128, 6, 24])
        self.assertAlmostEqual(stats['duration_seconds'], 0.25)
        self.assertEqual(stats['bytes'], self.movie.stat().st_size)
        mp4 = self.movie.read_bytes()
        self.assertEqual(mp4[4:8], b'ftyp')
        self.assertIn(b'avc1', mp4)
        # nclx primaries, transfer, matrix = Rec.709, sRGB, Rec.709.
        self.assertIn(b'colrnclx\x00\x01\x00\x0d\x00\x01', mp4)
        self.assertLess(stats['mean_abs_error'], 3)
        self.assertLess(stats['worst_frame_mae'], 4)
        self.assertLess(stats['rmse'], 8)
        self.assertLessEqual(stats['max_abs_error'], 255)

    def test_preserves_existing_destination(self):
        self.movie.write_bytes(b'existing')
        self.encode('192', '128', '6', '24')
        self.assertEqual(self.movie.read_bytes(), b'existing')

    def test_invalid_inputs(self):
        for args in ('191 128 6 24', '192 128 6 0', '192 128 7 24',
                     '192 128 5 24', '192 128 6 24fps', '192 128'):
            self.encode(*args.split())
            self.assertFalse(self.movie.exists())
        self.raw.write_bytes(self.raw.read_bytes()[:-1] + b'\x00')
        self.encode('192', '128', '6', '24')
        self.assertFalse(self.movie.exists())


if __name__ == '__main__':
    unittest.main()
