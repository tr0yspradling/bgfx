"""Guard the ASSET-02 evidence against missing inputs, skipped checks and false passes."""

from copy import deepcopy
from pathlib import Path
import platform
import tempfile
import unittest

if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
    raise unittest.SkipTest("The native mesh builder requires Apple Silicon")

from build_asset_macos import build
from mesh_checks import measure, verify_cases


class MeshEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name).resolve()
        cls.record = measure(cls.folder)

    def test_coverage_and_repeat(self):
        self.assertEqual(self.record["features"], ["A06"])
        self.assertEqual(self.record["counts"], dict(indexed=7, sequential=2, schema=7, wide=1, rejected=60))
        self.assertLessEqual(self.record["max_abs_error"], 1e-6)
        verify_cases(self.folder, self.record)
        with self.assertRaises(FileExistsError):
            measure(self.folder)

    def test_replay_rejects_changed_inputs(self):
        for name in ("u8.gltf", "sequential.glb", "truncated-last.glb", "data/mesh bytes.bin"):
            with self.subTest(path=name):
                path = self.folder / "fixtures" / name
                self.assertTrue(path.is_file())
                original = path.read_bytes()
                try:
                    path.write_bytes(original + b" ")
                    with self.assertRaises(ValueError):
                        verify_cases(self.folder, self.record)
                finally:
                    path.write_bytes(original)

    def test_replay_rejects_lost_cases_or_changed_measurements(self):
        for name, keys, value in (
                ("u16.glb", ["scene", "instances", 1, "bounds", 0, 1], -20),
                ("sequential.gltf", ["scene", "meshes", 0, "primitives", 0, "indices", 1], 0),
                ("truncated-position.glb", ["reads", "attributes"], 1),
                ("past-end-I.gltf", ["error", "code"], "nonfinite")):
            with self.subTest(name=name):
                record = deepcopy(self.record)
                self.assertIn(name, record["cases"])
                dst = record["cases"][name]["observed"]
                for key in keys[:-1]:
                    dst = dst[key]
                dst[keys[-1]] = value
                with self.assertRaises(ValueError):
                    verify_cases(self.folder, record)
        record = deepcopy(self.record)
        record["cases"].pop("packed.glb")
        with self.assertRaises(ValueError):
            verify_cases(self.folder, record)


class ReportContract(unittest.TestCase):
    def test_unit_log_must_cover_the_discovered_mesh_suite(self):
        from run_mesh import unit_count, UNIT
        from experiment import sha256

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            log = folder / "unit.stderr"
            log.write_text("test_one (fallback.One.test_one) ... ok\n\n"
                           "------\nRan 1 test in 0.01s\n\nOK\n")
            (folder / "unit.stdout").write_bytes(b"")
            process = dict(argv=["python3", *UNIT], exit=0, expected=0,
                           stdout=sha256(folder / "unit.stdout"), stderr=sha256(log))
            with self.assertRaises(ValueError):
                unit_count(folder, {"unit": process})

    def test_near_zero_errors_are_only_allowed_for_rounded_components(self):
        from mesh_checks import difference
        for wrong in (False, -1, 0.00000001, None, "0", []):
            with self.subTest(value=wrong), self.assertRaises(ValueError):
                difference([wrong], [0])
        self.assertLess(difference([0.33333334], [1/3]), 1e-6)
        self.assertGreater(difference([0.5], [1/3]), 1e-6)


if __name__ == "__main__":
    unittest.main()
