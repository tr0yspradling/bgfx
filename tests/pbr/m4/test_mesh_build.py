"""Exercise incremental publication with simulated compiler outputs only."""

from pathlib import Path
import platform
import tempfile
import unittest
from unittest.mock import patch

if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
    raise unittest.SkipTest("The native mesh builder requires Apple Silicon")

import build_asset_macos as asset


class AssetBuild(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        tool = root / "bin/pbr-assetcRelease"
        self.config = dict(recipe=dict(flags=["compiler"]), dependencies={
            stem: {stem + ".cpp": "original"} for stem in asset.UNITS})
        paths = patch.multiple(asset, TOOL=tool, RECEIPT=tool.with_suffix(".json"),
                               OBJECTS=root / "obj", inputs=lambda: self.config)
        paths.start()
        self.addCleanup(paths.stop)
        compiler = patch.object(asset.subprocess, "run", side_effect=self.simulate)
        self.compiler = compiler.start()
        self.addCleanup(compiler.stop)

    def simulate(self, argv, **kwargs):
        Path(argv[-1]).write_bytes(b"simulated")

    def test_reuse_and_invalidation(self):
        record, changed, linked = asset.build()
        self.assertEqual((changed, linked), (list(asset.UNITS), True))
        self.compiler.reset_mock()
        self.assertEqual(asset.build(), (record, [], False))
        self.compiler.assert_not_called()
        self.config["dependencies"]["mesh"]["mesh.h"] = "added"
        self.assertEqual(asset.build()[1:], (["mesh"], True))
        self.config["recipe"]["sdk"] = "updated"
        self.assertEqual(asset.build()[1:], (list(asset.UNITS), True))
        asset.TOOL.unlink()
        self.assertEqual(asset.build()[1:], ([], True))

    def test_preserve_unrecorded_and_modified_outputs(self):
        asset.TOOL.parent.mkdir()
        asset.TOOL.write_bytes(b"existing")
        with self.assertRaisesRegex(ValueError, "unrecorded"):
            asset.build()
        self.assertEqual(asset.TOOL.read_bytes(), b"existing")
        asset.TOOL.unlink()
        asset.build()
        obj = asset.OBJECTS / "main.o"
        obj.write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "changed"):
            asset.build()
        self.assertEqual(obj.read_bytes(), b"modified")

    def test_redirected_receipt(self):
        asset.RECEIPT.parent.mkdir()
        asset.RECEIPT.symlink_to("missing")
        with self.assertRaisesRegex(ValueError, "redirected"):
            asset.build()

    def test_recheck_before_replacement(self):
        asset.build()
        receipt = asset.RECEIPT.read_bytes()
        self.config["recipe"]["sdk"] = "updated"
        with patch.object(asset, "inputs", side_effect=[self.config, {}]):
            with self.assertRaisesRegex(ValueError, "inputs changed"):
                asset.build()
        self.assertEqual(asset.RECEIPT.read_bytes(), receipt)

    def test_unrecorded_binary_appears_during_build(self):
        def concurrent_write(argv, **kwargs):
            self.simulate(argv)
            if "-c" not in argv:
                asset.TOOL.write_bytes(b"existing")

        self.compiler.side_effect = concurrent_write
        with self.assertRaisesRegex(ValueError, "unrecorded"):
            asset.build()
        self.assertEqual(asset.TOOL.read_bytes(), b"existing")
        self.assertFalse(asset.RECEIPT.exists())
