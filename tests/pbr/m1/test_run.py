"""Offline controls for the contract evidence reader."""

import json
from pathlib import Path
import tempfile
import unittest

import run


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.cases = [dict(case=name, expected="Disabled", actual="Disabled", draws=0,
                           allocations=0, view_mutations=0, state_valid=True, **{"pass": True})
                      for name in ("disabled-create", "disabled-before-init", "disabled-frame")]

    def accepted(self, enabled=0):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixture.stdout"
            path.write_text("".join(json.dumps(row) + "\n" for row in self.cases))
            try:
                records = run.read_cases(path, enabled)
            except ValueError:
                return False
            return all(row["result"] == "pass" for row in records)

    def test_complete_disabled_row(self):
        self.assertTrue(self.accepted())

    def test_wrong_configuration(self):
        self.assertFalse(self.accepted(enabled=1))

    def test_missing_case(self):
        self.cases.pop()
        self.assertFalse(self.accepted())

    def test_unexpected_case(self):
        self.cases.append(dict(self.cases[0], case="other"))
        self.assertFalse(self.accepted())

    def test_wrong_status_even_when_reported_as_expected(self):
        self.cases[0].update(expected="DuplicateContext", actual="DuplicateContext")
        self.assertFalse(self.accepted())

    def test_invalid_state_despite_pass(self):
        for value in (False, 1, "true", None):
            with self.subTest(value=value):
                self.cases[0]["state_valid"] = value
                self.assertFalse(self.accepted())
        del self.cases[0]["state_valid"]
        self.assertFalse(self.accepted())

    def test_effect_despite_pass(self):
        self.cases[0]["allocations"] = 1
        self.assertFalse(self.accepted())


if __name__ == "__main__":
    unittest.main()
