"""Require the original example set and missing/fake example failures."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from build_macos import OUTPUT, clone_source, scratch_files, release_scratch
from check_macos import examples


class ExampleTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bin = self.root / OUTPUT
        self.bin.mkdir(parents=True)
        self.names = {1: '01-cubes', 18: '18-ibl', 25: '25-c99'}
        for n in range(59):
            (self.root / 'examples' / self.name(n)).mkdir(parents=True)

    def name(self, n):
        return self.names.get(n, f'{n:02}-test')

    def install(self, n):
        path = self.bin / f'example-{self.name(n)}Debug'
        path.write_bytes(b'fixture')
        path.chmod(0o755)
        return path

    def test_57_stock_examples_exclude_new_demos(self):
        for n in range(57):
            self.install(n)
        self.assertEqual(len(examples(self.root, 'Debug')), 57)
        self.install(25).unlink()
        self.install(57)
        with self.assertRaises(ValueError):
            examples(self.root, 'Debug')

    def test_subset_exact(self):
        for n in (1, 18, 25):
            self.install(n)
        self.assertEqual(len(examples(self.root, 'Debug', inactive=True)), 3)
        self.install(25).unlink()
        self.install(19)
        with self.assertRaises(ValueError):
            examples(self.root, 'Debug', inactive=True)
        with self.assertRaises(ValueError):
            examples(self.root, 'Release', inactive=True)


class MatrixScratchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run = Path(temp.name).resolve()
        self.root = self.run / "ordinary-off/bgfx"
        (self.root / "examples/01-cubes").mkdir(parents=True)
        self.obj = self.root / OUTPUT.parent / "obj/debug/bgfx/a.o"
        self.app = self.root / OUTPUT / "example-01-cubes.app/Contents/MacOS/example-01-cubesDebug"
        self.archive = self.root / OUTPUT / "libbgfxDebug.a"
        self.direct = self.run / "direct-on/bgfx/.build/Release/amalgamated.o"
        for path in (self.obj, self.app, self.archive, self.direct):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"output")

    def test_release_only_unchanged_scratch(self):
        control = self.run / "ordinary-on/bgfx" / OUTPUT.parent / "obj/Release/bgfx/src/pbr.o"
        control.parent.mkdir(parents=True)
        control.write_bytes(b"required for the duplicate member control")
        release_scratch(self.run, {})
        self.assertTrue(self.obj.exists())
        info = {"scratch": dict(scratch_files(self.run, False))}
        self.direct.write_bytes(b"replacement")
        extra = self.obj.with_name("new.o")
        extra.touch()
        release_scratch(self.run, info)
        self.assertFalse(self.obj.exists())
        self.assertFalse(self.app.exists())
        for path in (extra, self.archive, self.direct, control):
            self.assertTrue(path.exists())

    def test_inactive_keeps_apps_and_rejects_redirected_directory(self):
        info = {"inactive": True, "scratch": dict(scratch_files(self.run, True))}
        release_scratch(self.run, info)
        self.assertTrue(self.direct.exists())
        moved = self.run / "moved"
        self.obj.parent.rename(moved)
        self.obj.parent.symlink_to(moved)
        release_scratch(self.run, info, compatibility=True)
        self.assertFalse(self.direct.exists())
        self.assertTrue(self.obj.exists())
        self.assertTrue(self.app.exists())

    def test_clone_is_private(self):
        source = self.run / "source"
        source.mkdir()
        (source / "file").write_bytes(b"original")
        (source / "link").symlink_to("file")
        clone_source(source, self.run / "clone")
        self.assertTrue((self.run / "clone/link").is_symlink())
        (self.run / "clone/file").write_bytes(b"edited")
        self.assertEqual((source / "file").read_bytes(), b"original")


if __name__ == '__main__':
    unittest.main()
