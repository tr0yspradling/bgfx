"""Numerical runs cannot pass with fabricated measurements or incomplete inputs."""
from pathlib import Path
import tempfile
import unittest

from experiment import finite, location, read_json, run_command


class DataChecks(unittest.TestCase):
    def test_read_strict(self):
        self.assertEqual(read_json('{"x": 0.04, "y":[1,2]}'), {"x": 0.04, "y":[1,2]})
        for sample in ('{"x":1,"x":2}', '{"y":NaN}', '[1e500]', '{"x":[-Infinity]}'):
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                read_json(sample)

    def test_scalar(self):
        self.assertEqual(finite(0.0), 0.0)
        for bad in (None, False, True, '1.0', float('inf'), float('nan')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                finite(bad)

    def test_isolation(self):
        self.assertEqual(location("M2", "example-01").parts[-5:], (".build","m2","example-01","evidence","M2"))
        for level, name in (("../M3", "a"), ("M2","../a"), ("M2",""), ("M3","."), ("M3","temp/1")):
            with self.subTest(level=level,name=name), self.assertRaises(ValueError):
                location(level, name)

    def test_command(self):
        with tempfile.TemporaryDirectory(prefix='pbr test ') as temp:
            folder = Path(temp)
            report = {}
            with self.assertRaises(ValueError):
                run_command(folder, report, "wrong", ["/usr/bin/false"])
            self.assertNotEqual(report["processes"]["wrong"]["exit"], 0)
            self.assertEqual(run_command(folder, report, "ok", ["/bin/echo","sample"]), "sample\n")
            self.assertTrue((folder/"ok.stdout").is_file())
            with self.assertRaises((FileExistsError, ValueError)):
                run_command(folder, report, "ok", ["/usr/bin/false"])
