import unittest

from floor_precision import compare, converged, summarize


class FloorTests(unittest.TestCase):
    def test_lossless_after_rounding(self):
        # A finite average deficit must survive the round trip.
        row = (.95238, .0476)
        self.assertTrue(compare("RGBA32F", row)["safe"])
        self.assertFalse(compare("RGBA16F", row)["safe"])

    def test_negative_missing_energy(self):
        self.assertFalse(compare("RGBA16F", (.99999, .000005))["safe"])
        for bad in [(float("nan"), .1), (.8, -.1), (.5, .5), (.6, .5)]:
            with self.assertRaises(ValueError):
                compare("CPU64", bad)

    def test_reject_drifting_integral(self):
        with self.assertRaises(ValueError):
            converged([(.7, .2), (.71, .19), (.72, .18)])
        with self.assertRaises(ValueError):
            converged([(.7, .2)]*2)

    def test_incomplete(self):
        with self.assertRaises(ValueError):
            summarize({})


if __name__ == "__main__":
    unittest.main()
