"""Check that changed inputs and incorrect observations cannot pass ASSET-01."""

from copy import deepcopy
import hashlib
import os
from pathlib import Path
import struct
import tempfile
import unittest

from run_schema import check_lighting, measure, verify_cases, destination


class Evidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()

    def test_identity_and_redirects(self):
        self.assertEqual(destination(self.folder, "native-01"),
                         self.folder / "native-01/evidence/M4")
        (self.folder / "alias").symlink_to(self.folder)
        for name in ("", "..", "../other", "run/1", "alias", "/somewhere"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                destination(self.folder, name)

    def test_unrelated_files_do_not_invalidate_a_source_replay(self):
        from run_schema import sources

        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.folder)
        suite = Path("tests/pbr/m4")
        suite.mkdir(parents=True)
        before = sources()
        (suite / "unrelated.py").touch()
        (suite / "test_unrelated.py").touch()
        self.assertEqual(sources(), before)

    def test_requires_matched_lighting_data(self):
        header = struct.pack("<8s10I", b"PBRENV01", 1, 1, 1, 2, 2, 2, 2, 1, 1, 5)
        expected = hashlib.sha256(b"matched").hexdigest()
        check_lighting(header, b"matched", expected)
        for pos in range(0, len(header), 4):
            changed = bytearray(header)
            changed[pos] ^= 1
            with self.subTest(offset=pos), self.assertRaises(ValueError):
                check_lighting(changed, b"matched", expected)
        for actual, table in ((header[:-1], b"matched"), (header, b""), (header, b"wrong")):
            with self.assertRaises(ValueError):
                check_lighting(actual, table, expected)
        with self.assertRaises(ValueError):
            check_lighting(header, b"matched", expected, compatibility="pbr-6/bgfx-178/shader-14/environment-0/asset-0")

    def test_report_binds_the_request_and_unskipped_unit_results(self):
        from run_schema import CONTRACT, UNIT, check_report

        request = dict(CONTRACT, result="blocked", run="test", study="study01",
                       archive={"sha256": "a" * 64}, git={"bgfx": {"head": "b" * 40}})
        (self.folder / "unit.stdout").write_bytes(b"")
        log = self.folder / "unit.stderr"
        log.write_text("test_example (example.Case.test_example) ... ok\n"
                       "------\nRan 1 test in 0.012s\n\nOK\n")
        unit = dict(argv=["python3", *UNIT], exit=0, expected=0, cwd="/work",
                    stdout=hashlib.sha256(b"").hexdigest(), stderr=hashlib.sha256(log.read_bytes()).hexdigest())
        report = dict(request, result="pass", processes={"unit": unit}, unit_tests=1,
                      measurements={}, lighting={})
        check_report(self.folder, "test", request, report)
        for key, value in (("run", "other"), ("study", "other"), ("result", "fail"),
                           ("unit_tests", True), ("git", {}), ("archive", {})):
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_report(self.folder, "test", request, dict(report, **{key: value}))
        for key, value in (("source_profile", 2), ("evidence_level", "E4"), ("release", "qualified"),
                           ("limits", {}), ("task", "M4-T05")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_report(self.folder, "test", dict(request, **{key: value}), dict(report, **{key: value}))
        for key, value in (("argv", ["other"]), ("exit", 1), ("expected", 1), ("stdout", "missing")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_report(self.folder, "test", request, dict(report, processes={"unit": dict(unit, **{key: value})}))
        for text in ("", "Ran 0 tests in 0.1s\n\nOK\n", "Ran 1 test in 0.1s\n\nOK (skipped=1)\n"):
            log.write_text(text)
            unit["stderr"] = hashlib.sha256(log.read_bytes()).hexdigest()
            with self.subTest(text=text), self.assertRaises(ValueError):
                check_report(self.folder, "test", request, report)

    def test_input_replay(self):
        record = measure(self.folder)
        self.assertIn("cases", record)
        verify_cases(self.folder, record)
        self.assertEqual(set(record["features"]), {"A01", "A02"})
        self.assertEqual(record["counts"], {"equivalent": 7, "rejected": 59, "different": 5})
        for name in ("embedded.gltf", "packed.glb", "missing.gltf", "data/corners.png"):
            path = self.folder / "fixtures" / name
            original = path.read_bytes()
            path.write_bytes(original + b"\n")
            with self.subTest(input=name), self.assertRaises(ValueError):
                verify_cases(self.folder, record)
            path.write_bytes(original)

    def test_cannot_drop_cases_or_claim_a_false_result(self):
        record = measure(self.folder)
        self.assertIn("cases", record)
        for name in ("embedded.gltf", "packed.glb", "blend.gltf", "required.glb", "changed-image.glb"):
            partial = deepcopy(record)
            del partial["cases"][name]
            with self.subTest(missing=name), self.assertRaises(ValueError):
                verify_cases(self.folder, partial)
        record["cases"]["missing.gltf"]["observed"]["error"]["code"] = "json"
        with self.assertRaises(ValueError):
            verify_cases(self.folder, record)

    def test_source_inputs_cannot_be_overwritten(self):
        measure(self.folder)
        with self.assertRaises(FileExistsError):
            measure(self.folder)


if __name__ == "__main__":
    unittest.main()
