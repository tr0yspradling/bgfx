import tempfile
import unittest
from pathlib import Path

from input_archive import freeze, verify


class InputTests(unittest.TestCase):
    def test_archive_and_changed_source(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            p = root/"reader.py"
            archive = root/"source.zip"
            p.write_text("fixture")
            record = freeze(root, archive, ["reader.py"])
            verify(root, archive, record)
            p.write_text("changed")
            with self.assertRaises(ValueError):
                verify(root, archive, record)
            p.write_text("fixture")
            archive.write_bytes(archive.read_bytes()+b"x")
            with self.assertRaises(ValueError):
                verify(root, archive, record)

    def test_no_empty_or_external_paths(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            for paths in ([], ["missing"], [".."]):
                with self.assertRaises(ValueError):
                    freeze(root, root/"unused.zip", paths)


if __name__ == "__main__":
    unittest.main()
