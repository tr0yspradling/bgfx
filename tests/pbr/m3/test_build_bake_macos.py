"""One incremental Apple Silicon host tool, with immutable inputs for each bake."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

import build_bake_macos as builder


class HostBuild(unittest.TestCase):
    def test_fixed_paths(self):
        self.assertEqual(builder.TOOL.relative_to(builder.BGFX),Path('.build/osx-arm64/bin/pbr-bakeRelease'))
        self.assertEqual(builder.OBJECTS.relative_to(builder.BGFX),Path('.build/osx-arm64/obj/Release/pbr-bake'))
        self.assertEqual(set(builder.UNITS),set('compact cube diffuse ktx main panorama separate specular'.split()))

    def test_incremental(self):
        before={'recipe':{'flags':['-O3']},'inputs':{'main.cpp':'a','basis.h':'b'}}
        self.assertFalse(builder.dirty(before,before))
        after=json.loads(json.dumps(before))
        after['inputs']['basis.h']='c'
        self.assertTrue(builder.dirty(before,after))
        self.assertTrue(builder.dirty(before,dict(before,recipe={'flags':['-g']})))
        self.assertTrue(builder.dirty(None,before))

    def test_output_ownership(self):
        with tempfile.TemporaryDirectory() as td:
            file=Path(td).resolve()/'test.o'
            builder.guard(file,None)
            file.write_bytes(b'keep')
            with self.assertRaisesRegex(ValueError,'unrecorded'):
                builder.guard(file,None)
            with self.assertRaisesRegex(ValueError,'changed'):
                builder.guard(file,'0'*64)
            builder.guard(file,builder.sha256(file))
            self.assertEqual(file.read_bytes(),b'keep')
            alias=file.with_name('alias')
            alias.symlink_to(file)
            with self.assertRaisesRegex(ValueError,'redirected'):
                builder.guard(alias,builder.sha256(file))
            file.unlink()
            with self.assertRaisesRegex(ValueError,'redirected'):
                builder.guard(alias,None)


if __name__=='__main__':
    unittest.main()
