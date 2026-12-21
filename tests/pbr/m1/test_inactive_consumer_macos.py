"""Negative controls for the M1-T11 external consumer replay."""

import unittest

from inactive_consumer_macos import COUNTERS, observe, compare


class InactiveConsumer(unittest.TestCase):
    def setUp(self):
        self.log = "supported=Metal\narm64 api=178 renderer=Metal fallback=0\nverified_captures=2 shutdown=clean\n"
        for phase, programs in (("init", 0), ("before", 1), ("after", 1), ("retired", 0)):
            counts = [programs if name in ("Programs", "VertexBuffers") else 0 for name in COUNTERS]
            self.log += "live " + phase + " " + " ".join(map(str, counts)) + "\n"
        self.good = observe(self.log, True)

    def test_missing_or_duplicate(self):
        for lines in (self.log.splitlines()[:-1], self.log.splitlines() * 2):
            with self.assertRaises(ValueError):
                observe("\n".join(lines), True)

    def test_retained_resource(self):
        with self.assertRaises(ValueError):
            observe(self.log.replace("live retired 0", "live retired 1"), True)

    def test_hidden_resource_and_log_drift(self):
        extra = self.log
        for name in ("init", "before", "after", "retired"):
            extra = extra.replace(f"live {name} 0", f"live {name} 1")
        for changed in (extra, self.log.replace("fallback=0", "fallback=1"),
                        self.log + "lib (1): BGFX unexpected init\n"):
            with self.assertRaises(ValueError):
                compare(self.good, observe(changed, True))

    def test_timing_is_not_compared(self):
        compare(self.good, observe("init_ms=10.2\n" + self.log, True))


if __name__ == "__main__":
    unittest.main()
