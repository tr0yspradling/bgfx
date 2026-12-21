"""Guard ASSET-02 tangent evidence against incomplete or altered captures."""

from pathlib import Path
import platform
import tempfile
import unittest

if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
    raise unittest.SkipTest("The native tangent builder requires Apple Silicon")

from run_mesh import SUITE, UNIT, build, check_report, sha256, sources, unit_count
from run_tangents import TANGENTS


class ReportContract(unittest.TestCase):
    def test_archive_includes_generators_native_dependencies_and_tests(self):
        tool = {"config": {"dependencies": {"main": {"tools/pbr-assetc/main.cpp": "hash"}}}}
        inventory = sources({"tests/pbr/m4/run_schema.py"}, tool, TANGENTS)
        self.assertIn("tools/pbr-assetc/main.cpp", inventory)
        for name in ("tangent_cases.py", "tangent_checks.py", "run_tangents.py", "run_schema.py",
                     "run_mesh.py", "build_asset_macos.py", "mesh_input.py", "test_tangents.py",
                     "test_tangent_report.py"):
            self.assertIn(str(SUITE / name), inventory)

    def test_reject_mesh_command_and_partial_tangent_suite(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            log = folder / "unit.stderr"
            log.write_text("test_one (dummy.One.test_one) ... ok\n\n------\nRan 1 test in 0.01s\n\nOK\n")
            (folder / "unit.stdout").write_bytes(b"")
            for argv in (UNIT, TANGENTS.unit):
                process = dict(argv=["python3", *argv], exit=0, expected=0,
                               stdout=sha256(folder / "unit.stdout"), stderr=sha256(log))
                with self.subTest(argv=argv), self.assertRaises(ValueError):
                    unit_count(folder, {"unit": process}, TANGENTS)

    def test_reject_relaxed_angular_limit_even_if_records_agree(self):
        request = dict(TANGENTS.contract, run="t03", result="blocked", max_normal_error_degrees=2)
        with self.assertRaisesRegex(ValueError, "request"):
            check_report(Path("."), "t03", request, dict(request, result="pass"), TANGENTS)


class TangentEvidence(unittest.TestCase):
    def test_exact_replay(self):
        build()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            record = TANGENTS.measure(folder)
            TANGENTS.verify_cases(folder, record)
            with self.assertRaises(FileExistsError):
                TANGENTS.measure(folder)
            csv = folder / "tangent-errors.csv"
            data = csv.read_bytes()
            self.assertGreater(len(data.splitlines()), 1)
            for changed in (data.splitlines(keepends=True)[0], data + b"\n"):
                csv.write_bytes(changed)
                with self.assertRaises(ValueError):
                    TANGENTS.verify_cases(folder, record)
            csv.write_bytes(data)
            with self.assertRaises(ValueError):
                TANGENTS.verify_cases(folder, {})
            fixture = next(path for path in (folder / "fixtures").rglob("*") if path.is_file())
            fixture.write_bytes(fixture.read_bytes() + b" ")
            with self.assertRaises(ValueError):
                TANGENTS.verify_cases(folder, record)


if __name__ == "__main__":
    unittest.main()
