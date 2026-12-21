"""Negative cases for the M0 public ABI and startup comparisons."""
import unittest
from inactive_abi import verify_exports, check_initializers


class ABITests(unittest.TestCase):
    def test_cpp_and_c_exports(self):
        names = ["bgfx_foo", "bgfx_bar"]
        stock = ["_bgfx_foo", "_bgfx_bar", "__Z3foo"]
        verify_exports(names, stock, list(reversed(stock)))
        for symbols in (stock[:-1], stock[1:], stock + ["_bgfx_foo"], stock + ["_extra"],
                        stock + ["_bgfx_extra"], stock + ["__ZN4bgfx3pbr1E"]):
            with self.assertRaises(ValueError):
                verify_exports(names, stock, symbols)
        with self.assertRaises(ValueError):
            verify_exports(names, stock[1:], stock[1:])

    def test_no_extra_static_initializer(self):
        stock = "0004 s __GLOBAL__sub_I_bgfx.cpp\n0008 T __Z4skipv"
        check_initializers(stock, stock.replace("0004", "0104"))
        for change in ("\n0008 s __GLOBAL__sub_I_pbr.cpp", "\n00a4 s __GLOBAL__sub_I_bgfx.cpp"):
            with self.assertRaises(ValueError):
                check_initializers(stock, stock + change)

if __name__ == "__main__":
    unittest.main()
