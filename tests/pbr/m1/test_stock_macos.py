"""Offline controls for the M1-T03 stock substitution."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from build_macos import DEPENDENCIES, OUTPUT, sha256
from stock_macos import UPSTREAM, check_stock_failure, stock_archive


FAILURE = """Undefined symbols for architecture arm64:
  "bgfx::pbr::getBuildInfo()", referenced from:
      _main in build_id.o
ld: symbol(s) not found for architecture arm64
clang++: error: linker command failed with exit code 1 (use -v to see invocation)
"""


class StockTests(unittest.TestCase):
    def test_only_missing_query_from_consumer_qualifies(self):
        check_stock_failure(1, FAILURE)
        for code, diagnostic in (
            (0, FAILURE),
            (1, ""),
            (1, FAILURE.replace("arm64", "x86_64")),
            (1, FAILURE.replace("build_id.o", "other.o")),
            (1, FAILURE.replace("getBuildInfo", "validateFrame")),
            (1, FAILURE.replace("ld:", '  "_other", referenced from:\n      _main in build_id.o\nld:')),
            (1, "ld: library not found\n" + FAILURE),
        ):
            with self.subTest(code=code, diagnostic=diagnostic), self.assertRaises(ValueError):
                check_stock_failure(code, diagnostic)

    def test_only_matching_verified_archive_qualifies(self):
        with TemporaryDirectory() as tmp:
            baseline = Path(tmp)
            matrix = baseline / "evidence/M0/build-matrix.json"
            matrix.parent.mkdir(parents=True)
            for mode, label in (("Debug", "dbg"), ("Release", "ref")):
                archive = baseline / label / "bgfx" / OUTPUT / f"libbgfx{mode}.a"
                archive.parent.mkdir(parents=True)
                archive.write_bytes(label.encode())
                artifact = dict(arch="arm64", sha256=sha256(archive))
                row = dict(status="pass", mode=mode, artifacts={archive.name: artifact})
                pins = dict(bgfx=UPSTREAM, **DEPENDENCIES)
                record = json.dumps(dict(run="mac01", pins=pins, rows={label: row}))
                matrix.write_text(record)
                with patch("stock_macos.MATRIX_SHA256", sha256(matrix)):
                    self.assertEqual(stock_archive(baseline, mode), archive)
                    matrix.write_text(record + "\n")
                    with self.assertRaisesRegex(ValueError, "matrix digest"):
                        stock_archive(baseline, mode)
                for value in (UPSTREAM, pins["bx"], label, "arm64", "pass", mode, sha256(archive)):
                    matrix.write_text(record.replace(value, "incorrect"))
                    with self.subTest(value=value), patch("stock_macos.MATRIX_SHA256", sha256(matrix)), \
                            self.assertRaises(ValueError):
                        stock_archive(baseline, mode)
                matrix.write_text(record)
                archive.write_bytes(b"changed")
                with patch("stock_macos.MATRIX_SHA256", sha256(matrix)), self.assertRaises(ValueError):
                    stock_archive(baseline, mode)
