"""Controls for the independently compiled light-space sky integral."""
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

BIN = None
WHITE = "1 2 4 " + "0 " * 11
DARK = "0 " * 12


class Incident(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if BIN is None:
            raise unittest.SkipTest("Run test_sky_incident.py with the sky_incident executable")

    def rows(self, sky, case, valid=True):
        with tempfile.TemporaryDirectory() as temp:
            field, cases = Path(temp)/"field", Path(temp)/"cases"
            field.write_text(sky)
            cases.write_text(case)
            result = subprocess.run([BIN, field, cases], capture_output=True, text=True)
        if not valid:
            self.assertNotEqual(result.returncode, 0)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = [list(map(float, s.split())) for s in result.stdout.splitlines()]
        self.assertEqual(len(rows), 3)
        for level, row in enumerate(rows):
            self.assertEqual(len(row), 15)
            self.assertEqual(row[:3], [7, level, 262144 << level])
            self.assertTrue(all(math.isfinite(x) and x >= 0 for x in row[3:]))
        return [row[3:] for row in rows]

    def test_uniform(self):
        for row in self.rows(WHITE, "7 1 0 3 4 0 6 8"):
            for c in range(3):
                self.assertAlmostEqual(row[c]+row[c+3], (1 << c)*(1-math.log(2)), delta=1e-10)
                self.assertAlmostEqual(row[c+6], 1 << c, delta=1e-10)
                self.assertAlmostEqual(row[c+9], 1 << c, delta=1e-10)

    def test_tilted_reflection(self):
        # At r=1, P is cosine-weighted around R. The first moment is 2R/3.
        field = "1 1 1 1 0 0 0 1 0 0 0 1 0 0"
        for row in self.rows(field, "7 1 0 0 1 3 0 4"):
            for c, component in enumerate((-.6, 0, .8)):
                self.assertAlmostEqual(row[c+9], 1+2*component/3, delta=1e-10)

    def test_axial_sun(self):
        # At V=N=axis, u=k(1-cos(theta)) turns radiance into exp(-u).
        # Midpoints out to 40 e-folds, with the azimuth integrated exactly.
        k, a2, step = 11200, .06**4, .0001
        total = filtered = 0.
        for j in range(400000):
            u = (j+.5)*step
            l = 1-u/k
            d = a2+(1-a2)*u/(2*k)
            filtered += math.exp(-u)*l/(d*d)
            total += math.exp(-u)*a2*l/(d*d*(l+math.sqrt(a2+(1-a2)*l*l)))
        expected = total*step/k
        # Integrate l/[a2 + slope*(1-l)]^2 analytically for normalization.
        slope = (1-a2)/2
        mass = 1/(a2*slope) - math.log1p(slope/a2)/slope**2
        expected_filter = filtered*step/(k*mass)
        field = DARK + "1 0 0 0 1 11200 614 491 294"
        for row in self.rows(field, "7 .06 0 0 1 0 0 1"):
            for c, peak in enumerate((614, 491, 294)):
                self.assertAlmostEqual((row[c]+row[c+3])/peak, expected, delta=2e-8)
                self.assertAlmostEqual(row[c+9]/peak, expected_filter, delta=2e-8)
                self.assertAlmostEqual(row[c+6], peak*2*(k-1)/k**2, delta=1e-10)
        for row in self.rows(field, "7 .06 0 0 -1 0 0 -1"):
            self.assertEqual(max(row), 0.)

    def test_grazing(self):
        for row in self.rows(WHITE, "7 .06 0 0 1 1 0 .02"):
            self.assertGreater(row[3], .8)
            self.assertTrue(.97 < row[0]+row[3] < 1.00001)

    def test_invalid(self):
        for case in ("", "7 1 0 0 1 0 0", "7 1 0 0 0 0 0 1", "7 1 0 0 1 0 0 -1",
                     "7 .08 0 0 1 1 0 0", "7 -1 0 0 1 0 0 1", "7 1 0 0 1 0 0 1 extra"):
            self.rows(WHITE, case, valid=False)
        self.rows("broken", "7 1 0 0 1 0 0 1", valid=False)


if __name__ == "__main__":
    BIN = sys.argv.pop(1)
    unittest.main()
