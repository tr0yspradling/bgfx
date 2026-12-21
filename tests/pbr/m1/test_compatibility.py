"""Check that the join between native observations and built artifacts fails closed."""
from copy import deepcopy
import unittest

from compatibility import rows_by_id, check_consumer, check_examples
from build_macos import MODES, ROUTES, STOCK_EXAMPLES


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(route=route, mode=mode, enabled=enabled,
                     examples={k + mode: k for k in STOCK_EXAMPLES})
                     for route in ROUTES for mode in MODES for enabled in (True, False)]

    def test_no_missing_or_duplicate_configuration(self):
        self.assertEqual(len(rows_by_id(self.rows)), 12)
        for altered in (self.rows[:-1], self.rows[1:] + self.rows[1:2], self.rows + self.rows[:1]):
            with self.assertRaises(ValueError):
                rows_by_id(altered)

    def test_no_substitution_after_build(self):
        mapping = rows_by_id(self.rows)
        table = {f"{key.replace('-Debug', '/Debug').replace('-Release', '/Release')}/{name[8:]}":
                 dict(binary=name, changed_messages=0, fallback=0, renderer=5, requested=5,
                      supported=[5], device=1009, vendor=0x106b, init=1, shutdown=1, exit=0)
                 for key in mapping if not key.startswith("direct") for name in STOCK_EXAMPLES}
        check_examples(mapping, table)
        for field, invalid in (("fallback", 1), ("binary", "other"), ("changed_messages", 2)):
            altered = deepcopy(table)
            altered["ordinary-off/Debug/25-c99"][field] = invalid
            with self.assertRaises(ValueError):
                check_examples(mapping, altered)

    def test_mismatched_statistics(self):
        live = {label: {str(i): 0 for i in range(11)} for label in ("init", "before", "after", "retired")}
        example = dict(events=["Metal"], captures={"before.tga": "a", "after.tga": "b"}, source="ok")
        reference = dict(original=dict(live={}, **example), stats=dict(live=live, **example))
        check_consumer(reference, reference)
        changed = deepcopy(reference)
        changed["stats"]["live"]["before"]["1"] += 1
        with self.assertRaises(ValueError):
            check_consumer(reference, changed)

if __name__ == "__main__":
    unittest.main()
