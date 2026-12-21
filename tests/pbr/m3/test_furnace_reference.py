"""Run against a separately compiled tests/pbr/reference/furnace.cpp."""
import csv
import io
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

BIN = None
WHITE = "1 1 1 1 1 1 0 0 1 0 0 1 0 0 1 1 1 1 1 1 1"


class Furnace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if BIN is None:
            raise unittest.SkipTest("Run test_furnace_reference.py with the furnace executable")

    def run_cases(self, data, valid=True):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "cases"
            path.write_text(data)
            result = subprocess.run([BIN, path], capture_output=True, text=True)
        if not valid:
            self.assertNotEqual(result.returncode, 0)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(csv.DictReader(io.StringIO(result.stdout)))
        values = {(int(row["id"]), int(row["enabled"])): {k: float(v) for k, v in row.items()}
                  for row in rows}
        self.assertEqual(len(values), len(data.splitlines()) * 2)
        for row in values.values():
            for key in ("delta_1", "delta_2", "replicate_delta"):
                self.assertLess(row[key], 0.0005)
        return values

    def test_reflection_and_absorption(self):
        rows = self.run_cases("\n".join([
            WHITE,
            "2 1 1 1 .3 0 0 0 1 0 0 1 0 0 -1 1 1 1 2 2 2",
            "3 1 0 1 1 1 0 0 1 0 0 1 0 0 1 1 1 1 1 1 1",
            "4 1 1 1 1 1 0 0 1 0 0 -1 0 0 1 1 1 1 1 1 1",
        ]))
        for mode in (0, 1):
            white, colored, dielectric, back = [rows[i, mode] for i in range(1, 5)]
            # At alpha=v=1, the integrated unit-Fresnel kernel is int_0^1 l/(1+l) dl.
            self.assertAlmostEqual(white["env_ss_r"], 1 - math.log(2))
            self.assertAlmostEqual(white["direct_ss_r"], 1 / (4 * math.pi))
            self.assertAlmostEqual(white["env_ms_r"], mode * math.log(2))
            self.assertAlmostEqual(colored["env_ms_r"], 2 * white["env_ms_r"])
            self.assertGreater(colored["env_ss_g"], colored["env_ss_b"])
            self.assertLess(colored["env_ss_g"] + colored["env_ms_g"], 1)
            self.assertAlmostEqual(sum(dielectric[f"env_{t}_g"] for t in ("ss", "ms", "diffuse")), 1)
            for key in white:
                if key.startswith("direct_"):
                    self.assertEqual(colored[key], 0)
                if key.startswith(("direct_", "env_")):
                    self.assertEqual(back[key], 0)
                    if not mode and "_ms_" in key:
                        self.assertEqual(dielectric[key], 0)
        self.assertGreater(rows[1, 1]["direct_ms_r"], 0)
        self.assertLess(rows[3, 1]["env_diffuse_g"], rows[3, 0]["env_diffuse_g"])

    def test_reject(self):
        for data in ("", WHITE + " 0", WHITE[:-2], WHITE + "\n" + WHITE, "-"+WHITE,
                     WHITE.replace("0 0 1", "0 0 0"), WHITE[:-1]+"-1", WHITE[:-1]+"nan"):
            with self.subTest(data=data):
                self.run_cases(data, False)


if __name__ == "__main__":
    BIN = Path(sys.argv.pop(1)).resolve()
    unittest.main()
