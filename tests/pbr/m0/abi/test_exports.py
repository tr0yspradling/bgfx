"""Negative controls for the API 178 export comparison."""

import unittest

from check_exports import declarations, inspect_symbols


class ExportTests(unittest.TestCase):
    def test_generated_surface(self):
        names, slots = declarations()
        self.assertEqual(231, len(names))
        self.assertEqual(230, len(slots))
        self.assertEqual("bgfx_get_interface", names[-1])

    def test_dumpbin_header_cannot_supply_an_ordinal(self):
        text = """      1 ordinal base
      3 number of functions
      3 number of names

    ordinal hint RVA      name
          1    0 001E1004 AmdPowerXpressRequestHighPerformance
          2    1 001E1000 NvOptimusEnablement
          3    2 00001000 bgfx_init = bgfx_init
"""
        result, other = inspect_symbols(text, ["bgfx_init", "bgfx_frame"], True)
        self.assertEqual(["bgfx_frame"], result["missing"])
        self.assertEqual(2, len(other))
        self.assertFalse(result["platform_delta"])

    def test_elf_duplicate_versions_and_extra_call(self):
        text = """bgfx_frame@@V1 T 100 20
bgfx_frame@V0 T 200 30
bgfx_trial T 300 40
_ZN4bgfx5frameEh W 400 50
"""
        result, other = inspect_symbols(text, ["bgfx_frame"], False)
        self.assertEqual(["bgfx_frame"], result["duplicate"])
        self.assertEqual(["bgfx_trial"], result["extra"])
        self.assertEqual(["_ZN4bgfx5frameEh"], other)


if __name__ == "__main__":
    unittest.main()
