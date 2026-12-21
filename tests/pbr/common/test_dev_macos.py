"""Run against a fresh development package, leaving the original untouched."""

import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

import dev_macos as dev


class PackageTests(unittest.TestCase):
    def test_atomic_install_and_interruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "Release"
            stage = Path(tmp) / "stage"
            stage.mkdir()
            (stage / "old").touch()
            dev.publish(stage, folder, None)
            stage.mkdir()
            (stage / "new").touch()
            with self.assertRaises(FileExistsError):
                dev.publish(stage, folder, None)
            with patch.object(dev, "inspect_slot", return_value=True):
                with patch.object(dev.ctypes, "CDLL") as library:
                    library.return_value.renamex_np.side_effect = KeyboardInterrupt
                    with self.assertRaises(KeyboardInterrupt):
                        dev.publish(stage, folder, True)
                self.assertTrue((folder / "old").is_file())
                dev.publish(stage, folder, True)
            self.assertTrue((folder / "new").is_file())
            self.assertTrue((stage / "old").is_file())

    def test_run_labels_cannot_create_new_build_trees(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(dev, "BASE", Path(tmp).resolve()), \
                patch.object(sys, "argv", ["dev_macos.py", "m4-retry"]), \
                patch.object(dev, "inputs", side_effect=AssertionError("attempted a new build")):
            with self.assertRaises(SystemExit) as error:
                dev.main()
            self.assertEqual(error.exception.code, 2)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_unrelated_directory_never_replaced(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(dev, "BASE", Path(tmp).resolve()):
            folder = Path(tmp) / "Debug"
            folder.mkdir()
            note = folder / "notes"
            note.write_text("keep")
            with self.assertRaises(ValueError):
                dev.ensure_package("Debug")
            self.assertEqual(note.read_text(), "keep")

    def test_cache_key(self):
        sources = {"bgfx/src/pbr.cpp": "a", "bgfx/src/pbr/detail.inl": "b",
                   "bgfx/include/bgfx/pbr.h": "c", "bgfx/src/bgfx.cpp": "d"}
        key = dev.core_key(sources)
        for name in sources:
            changed = dev.core_key({**sources, name: "changed"})
            self.assertEqual(key == changed, name != "bgfx/src/bgfx.cpp", name)

    def test_shaderc(self):
        self.assertTrue(dev.shaderc().is_file())
        with patch.object(dev, "MAC01", "0" * 64), self.assertRaises(ValueError):
            dev.shaderc()


class VerificationTests(unittest.TestCase):
    package = None

    def setUp(self):
        if not self.package:
            self.skipTest("pass the package directory to run integration checks")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = shutil.copytree(self.package, Path(tmp.name).resolve() / "package")
        self.manifest = self.root / "package.json"
        self.record = json.loads(self.manifest.read_text())

    def test_valid(self):
        result = dev.verify_package(self.root)
        for name in ("build_id", "commit", "compatibility"):
            self.assertEqual(result[name], self.record[name])

    def test_wrong_identity(self):
        for key in ("build_id", "commit", "compatibility"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.manifest.write_text(json.dumps({**self.record, key: "wrong"}))
                dev.verify_package(self.root)

    def test_stale_source(self):
        with patch.object(dev, "inventory", return_value={"bgfx/src/pbr.cpp": "changed"}):
            with self.assertRaises(ValueError):
                dev.verify_package(self.root)

    def test_missing_and_swapped_libraries(self):
        mode = self.record["inputs"]["mode"]
        bx = self.root / f"lib/libbx{mode}.a"
        bx.unlink()
        with self.assertRaises(ValueError):
            dev.verify_package(self.root)
        shutil.copyfile(self.root / f"lib/libbimg{mode}.a", bx)
        with self.assertRaises(ValueError):
            dev.verify_package(self.root)

    def test_bad_header(self):
        (self.root / "include/bgfx/pbr.h").write_text("")
        with self.assertRaises(ValueError):
            dev.verify_package(self.root)
        self.record["sha256"] = dev.artifacts(self.root)
        self.manifest.write_text(json.dumps(self.record))
        with self.assertRaises(ValueError):
            dev.verify_package(self.root)

    def test_wrong_dependency(self):
        self.record["inputs"]["commits"]["bx"] = "0" * 40
        self.manifest.write_text(json.dumps(self.record))
        with self.assertRaises(ValueError):
            dev.verify_package(self.root)

    def test_missing_recipe(self):
        (self.root / "bgfx.make").unlink()
        with self.assertRaises(ValueError):
            dev.verify_package(self.root)

    def test_incremental_build_and_stale_replacement(self):
        mode = self.record["inputs"]["mode"]
        folder = self.root.with_name(mode)
        self.root.rename(folder)
        with patch.object(dev, "BASE", folder.parent), patch.object(dev, "build") as build:
            self.assertEqual(dev.ensure_package(mode)["build_id"], self.record["build_id"])
            build.assert_not_called()
            old = (folder / "package.json").read_bytes()
            info = dev.inputs()
            info["sdk"] = "changed"
            build.side_effect = RuntimeError("failed compilation")
            with patch.object(dev, "inputs", return_value=info), self.assertRaisesRegex(
                    RuntimeError, "failed compilation"):
                dev.ensure_package(mode)
            self.assertEqual((folder / "package.json").read_bytes(), old)
            self.assertEqual(dev.verify_package(folder)["build_id"], self.record["build_id"])

    def test_pbr_only_change_recompiles_one_object(self):
        # Model an older PBR revision in the disposable package, leaving the
        # checkout and the live package untouched during a real rebuild.
        mode = self.record["inputs"]["mode"]
        prior = dev.inputs()
        prior["local_inputs"]["bgfx/src/pbr.cpp"] = "0" * 64
        self.record.update(dev.identity(prior, self.root, mode))
        self.manifest.write_text(json.dumps(self.record))
        (self.root / ".inventory.json").write_text(json.dumps(dev.managed_files(self.root)))
        folder = self.root.with_name(mode)
        self.root.rename(folder)
        with patch.object(dev, "BASE", folder.parent):
            result = dev.ensure_package(mode)
            self.assertTrue(result["cache"]["reused"])
            self.assertNotEqual(result["build_id"], self.record["build_id"])
            self.assertEqual(dev.verify_package(folder), result)
            lines = (folder / "make.log").read_text().splitlines()
            compiles = [line for line in lines if " -c " in line and "clang" in line]
            self.assertEqual(len(compiles), 1)
            self.assertIn("pbr.cpp", compiles[0])

    def test_changed_files_never_overwritten(self):
        mode = self.record["inputs"]["mode"]
        folder = self.root.with_name(mode)
        self.root.rename(folder)
        note = folder / "notes.txt"
        note.write_text("keep")
        with patch.object(dev, "BASE", folder.parent), self.assertRaises(ValueError):
            dev.ensure_package(mode)
        self.assertEqual(note.read_text(), "keep")


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        VerificationTests.package = Path(sys.argv.pop(1))
    unittest.main()
