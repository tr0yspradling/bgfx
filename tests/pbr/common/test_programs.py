"""Native compiler + CPU-only preflight. No window or renderer is initialized."""

import copy
import hashlib
import shutil
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile
import unittest

import programs


@unittest.skipUnless(platform.system() == "Darwin" and platform.machine() == "arm64",
                     "requires the Apple Silicon M0 shader compiler")
class Programs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = programs.BGFX / ".build/m2/bindings-work"
        work.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=work)
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        shaders = Path("tests/pbr/m1/shaders")
        cls.report = {}
        specs = {name: (shaders / "vertex.sc", shaders / f"{name}.sc",
                        shaders / "varying.def.sc", ["TEST=1", "CONTROL=0"])
                 for name in ("textured", "present")}
        programs.compile_programs(cls.root, "1"*64, specs, cls.report)
        shaders = programs.BGFX / "shaders/pbr"
        fs = (shaders / "fs_surface.sc").read_text()
        def spec(path):
            return (shaders / "vs_surface.sc", path, shaders / "varying.def.sc", [])
        cls.specs = {"surface": spec(shaders / "fs_surface.sc")}
        for name, changes in {
            "old-abi": [("uniform vec4 u_pbrSky;", "static const vec4 u_pbrSky = vec4(0.0,0.0,0.0,0.0);")],
            "matrix": [("vec4 u_pbrPaint", "mat4 u_pbrPaint")],
            "dimension-control": [("SAMPLER2D(s_pbrBase", "SAMPLERCUBE(s_pbrBase"),
                                  ("texture2D(s_pbrBase, v_uv)", "textureCube(s_pbrBase, vec3(v_uv, 1.0))")],
            "array": [("vec4 u_pbrPaint;", "vec4 u_pbrPaint[2];"),
                      ("u_pbrPaint *", "(u_pbrPaint[0] + u_pbrPaint[1]) *")],
            "extra": [("void main()", "uniform vec4 u_extra;\nvoid main()"),
                      ("u_pbrPaint *", "(u_pbrPaint + u_extra) *")],
            "missing": [("uniform vec4 u_pbrPaint;", ""), ("u_pbrPaint *", "")],
            "slot": [("s_pbrBase, 0", "s_pbrBase, 3")],
        }.items():
            variant = fs
            for before, after in changes:
                assert variant.count(before) == 1
                variant = variant.replace(before, after)
            path = cls.root / f"{name}.sc"
            path.write_text(variant)
            cls.specs[name] = spec(path)
        cls.variants = {}
        programs.compile_programs(cls.root / "variants", "1"*64, cls.specs, cls.variants)
        # Independent minimal fixture keeps every environment argument active.
        fixture = cls.root / "environment.sc"
        fixture.write_text("""
$input v_world, v_normal, v_uv
#include <bgfx_shader.sh>
uniform vec4 u_pbrPaint;
uniform vec4 u_pbrMaterial;
uniform vec4 u_pbrEye;
uniform vec4 u_pbrLight;
uniform vec4 u_pbrLux;
uniform vec4 u_pbrSky;
uniform vec4 u_pbrRotation;
uniform vec4 u_pbrSun;
uniform vec4 u_pbrPeak;
SAMPLER2D(s_pbrBase, 0);
SAMPLER2D(s_pbrData, 1);
SAMPLER2D(s_pbrBasis, 2);
SAMPLERCUBE(s_pbrSource, 3);
SAMPLERCUBE(s_pbrIrradiance, 4);
SAMPLERCUBE(s_pbrSpecular, 5);
SAMPLER2D(s_pbrCompact, 6);
void main()
{
    gl_FragColor = u_pbrPaint + u_pbrMaterial + u_pbrEye + u_pbrLight + u_pbrLux
        + u_pbrSky + u_pbrRotation + u_pbrSun + u_pbrPeak
        + texture2D(s_pbrBase, v_uv) + texture2D(s_pbrData, v_uv)
        + texture2D(s_pbrBasis, v_uv) + texture2D(s_pbrCompact, v_uv)
        + textureCube(s_pbrSource, v_world) + textureCube(s_pbrIrradiance, v_normal)
        + textureCube(s_pbrSpecular, v_normal);
}
""".lstrip())
        # The initial split implementation had no camera matrix. Register
        # that obsolete layout as a generic pair before building revision 2.
        obsolete = cls.root / "fixed-axis.sc"
        obsolete.write_text(fixture.read_text())
        programs.compile_programs(cls.root / "obsolete", "1"*64,
                                  {"fixed-axis": spec(obsolete)}, {})
        fixture.write_text(fixture.read_text().replace(
            "gl_FragColor = u_pbrPaint", "gl_FragColor = mul(u_view,u_pbrPaint)"))
        cls.environment = {}
        programs.compile_programs(cls.root / "sky", "1"*64, {"environment": spec(fixture)}, cls.environment)
        source = cls.root / "probe.mm"
        source.write_text(r'''
#define PBR_EXPECT_BUILD "test"
#define PBR_EXPECT_COMMIT "test"
#define PBR_EXPECT_COMPATIBILITY "test"
#include "metal_host.h"
#include "programs.h"
#include <cassert>

// Exercise the sample's shader reference ownership without a device.
namespace bgfx {
static int failAt, calls, live;
const Memory* copy(const void* bytes, uint32_t size) {
    static Memory m{};
    assert(size > 26 && static_cast<const uint8_t*>(bytes)[0] == (calls ? 'F' : 'V'));
    return &m;
}
ShaderHandle createShader(const Memory*) {
    if (++calls == failAt)
        return BGFX_INVALID_HANDLE;
    live |= 1 << calls;
    return ShaderHandle{uint16_t(calls)};
}
void destroy(ShaderHandle shader) {
    assert(live & (1 << shader.idx));
    live &= ~(1 << shader.idx);
}
ProgramHandle createProgram(ShaderHandle vs, ShaderHandle fs, bool transfer) {
    assert(vs.idx == 1 && fs.idx == 2 && !transfer);
    if (++calls == failAt)
        return BGFX_INVALID_HANDLE;
    return ProgramHandle{7};
}
}
int main(int argc, char** argv) {
    @autoreleasepool {
        MetalPrograms loader;
        Report report = [@{@"build_id": @(argv[1]), @"commit": @(argv[2])} mutableCopy];
        if (argc == 5) {
            bool ok = loader.load(report, @[@(argv[4])]);
            assert(bgfx::calls == 0);
            return ok ? 0 : 1;
        }
        if (!loader.load(report, argc > 3 ? @[@"present"] : @[@"textured", @"present"]))
            return 1;
        assert(!bgfx::isValid(loader.create(@"unknown")));
        for (int i = 1; i <= 4; ++i) {
            bgfx::failAt = i;
            bgfx::calls = 0;
            auto program = loader.create(@"present");
            assert(bgfx::isValid(program) == (i == 4) && bgfx::live == 0);
        }
        NSData* raw = [NSJSONSerialization dataWithJSONObject:report options:0 error:nil];
        fwrite(raw.bytes, 1, raw.length, stdout);
        return 0;
    }
}
''')
        subprocess.run(["xcrun", "clang++", "-std=c++20", "-Wall", "-Wextra", "-Werror",
                        "-fobjc-arc", "-fno-rtti", "-fno-exceptions", "-DBX_CONFIG_DEBUG=0",
                        "-Iinclude", "-Iexamples/pbr-common", source, "-framework", "AppKit",
                        "-o", cls.root / "probe"], cwd=programs.BGFX, check=True)

    def setUp(self):
        self.cwd = self.root / self._testMethodName
        self.cwd.mkdir()
        self.env = programs.stage_programs(self.root, self.cwd, self.report)
        self.path = self.cwd / "metal/manifest.json"

    def probe(self, *extra, expected=1):
        manifest = self.report["programs"]
        result = subprocess.run([self.root / "probe", manifest["build_id"], manifest["commit"], *extra],
                                cwd=self.cwd, env=dict(os.environ, **self.env), capture_output=True)
        self.assertEqual(expected, result.returncode, result.stderr)
        return result.stdout

    def test_pack_contract(self):
        for name, variant in self.specs.items():
            if name == "surface":
                continue
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "binding"):
                programs.compile_programs(self.cwd / name, "1"*64, {"surface": variant}, {})

    def test_rehashed_surface(self):
        # Compile generic diagnostic programs, then relabel both files AND
        # all their measured metadata. A valid digest alone must not pass.
        source = self.root / "variants/metal"
        shutil.rmtree(self.path.parent)
        self.path.parent.mkdir()
        for name in self.specs:
            for target in programs.SURFACE_NAMES:
                with self.subTest(name=name, target=target):
                    pair = {}
                    for stage, entry in self.variants["programs"]["entries"][name].items():
                        file = f"{target}.{stage}.bin"
                        shutil.copyfile(source / entry["file"], self.path.parent / file)
                        pair[stage] = dict(entry, file=file)
                    pack = dict(self.variants["programs"], entries={target: pair})
                    self.path.write_text(json.dumps(pack))
                    digest = programs.sha256(self.path)
                    self.env["PBR_PROGRAMS_SHA256"] = digest
                    compatible = name == "surface" and target in ("surface", "linear", "swapped")
                    self.probe("single", target, expected=0 if compatible else 1)
                    if target == "surface" and name == "surface":
                        pair["fragment"]["bindings"] = {}
                        self.path.write_text(json.dumps(pack))
                        self.env["PBR_PROGRAMS_SHA256"] = programs.sha256(self.path)
                        self.probe("single", target)

    def test_punctual(self):
        vs, fs, varying, _ = self.specs["surface"]
        for name, extra, offset in (("punctual", [], 96), ("punctual-environment", ["PBR_ENVIRONMENT=2"], 208)):
            with self.subTest(name=name):
                folder = self.cwd / name
                report = {}
                spec = vs, fs, varying, ["PBR_GEOMETRY=1", "PBR_PUNCTUAL=1"] + extra
                programs.compile_programs(folder, "1"*64, {name: spec}, report)
                bindings = report["programs"]["entries"][name]["fragment"]["bindings"]
                self.assertEqual(bindings.get("u_pbrLocal"), [2, 24, offset, 24, 0, 0, 0])
                shutil.rmtree(self.path.parent)
                self.env = programs.stage_programs(folder, self.cwd, report)
                self.probe("single", name, expected=0)
                with self.assertRaisesRegex(ValueError, "binding"):
                    programs.compile_programs(folder / "legacy", "1"*64,
                                              {name: (vs, fs, varying, extra)}, {})

    def test_environment_revision(self):
        vs,fs,varying,_ = self.specs["surface"]
        current = vs,fs,varying,["PBR_ENVIRONMENT=2"]
        old = vs,fs,varying,["PBR_ENVIRONMENT=1"]
        programs.compile_programs(self.cwd / "current", "1"*64, {"environment":current}, {})
        with self.assertRaises(RuntimeError):
            programs.compile_programs(self.cwd / "stale", "1"*64, {"environment":old}, {})
        log = (self.cwd / "stale/environment.fragment.bin.log").read_text()
        self.assertIn("Expected environment lighting revision 2", log)

    def test_obsolete_environment(self):
        path = self.root / "obsolete" / "metal"
        record = json.loads((path / "manifest.json").read_text())
        with self.assertRaisesRegex(ValueError, "binding"):
            programs.inspect_stage((path / "fixed-axis.fragment.bin").read_bytes(), "fragment", "environment")
        pair = record["entries"].pop("fixed-axis")
        record["entries"]["environment"] = pair
        shutil.rmtree(self.path.parent)
        self.path.parent.mkdir()
        for stage, entry in pair.items():
            source = path / entry["file"]
            entry["file"] = "environment." + stage + ".bin"
            shutil.copyfile(source, self.path.parent / entry["file"])
        self.path.write_text(json.dumps(record))
        self.env["PBR_PROGRAMS_SHA256"] = programs.sha256(self.path)
        self.probe("single", "environment")

    def test_environment(self):
        shutil.rmtree(self.path.parent)
        self.env = programs.stage_programs(self.root / "sky", self.cwd, self.environment)
        self.probe("single", "environment", expected=0)
        pack = copy.deepcopy(self.environment["programs"])
        pair = pack["entries"]["environment"]
        # Recompute all metadata from the changed bytes using the generic
        # parser so both named validators must enforce the ABI independently.
        for stage in programs.STAGES:
            entry = pair[stage]
            path = self.path.parent / entry["file"]
            original = path.read_bytes()

            def field(key, index):
                # Match length-prefixed names, skipping similarly named End tags.
                record = bytes([len(key)]) + key
                return original.index(record) + len(record) + index

            def slot(argument):
                return original.index(argument) + len(argument) - 1

            cases = {"model-offset": (field(b"u_modelViewProj", 3), 16)} if stage == "vertex" else {
                "view-matrix": (field(b"u_view", 5), 3),
                "source-dim": (field(b"s_pbrSource", 8), 2),
                "compact-dim": (field(b"s_pbrCompact", 8), 4),
                "peak-offset": (field(b"u_pbrPeak", 3), 112),
                "sun-count": (field(b"u_pbrSun", 1), 2),
                "rotation-name": (field(b"u_pbrRotation", -1), ord("X")),
                "cube-msl": (original.index(b"texturecube<float> s_pbrIrradiance") + 7, ord("X")),
                "texture-slot": (slot(b"[[texture(5"), ord("4")),
                "sampler-slot": (slot(b"[[sampler(6"), ord("5")),
                "sampler-name": (original.index(b"s_pbrSourceSampler [[sampler"), ord("X")),
                "global-name": (original.index(b"float4 u_pbrPeak") + 7, ord("X")),
            }
            for label, (offset, value) in cases.items():
                bad = bytearray(original)
                self.assertNotEqual(bad[offset], value)
                bad[offset] = value
                with self.subTest(label=label, validator="pack"), self.assertRaises(ValueError):
                    programs.inspect_stage(bytes(bad), stage, "environment")
                with self.subTest(label=label, validator="loader"):
                    path.write_bytes(bad)
                    entry.update(programs.inspect_stage(bytes(bad), stage))
                    self.path.write_text(json.dumps(pack))
                    self.env["PBR_PROGRAMS_SHA256"] = programs.sha256(self.path)
                    self.probe("single", "environment")
            with self.subTest(stage=stage, mutation="stage-flag"):
                bad = bytearray(original)
                bad[23 + bad[22]] ^= 0x10
                with self.assertRaises(ValueError):
                    programs.inspect_stage(bytes(bad), stage, "environment")
                path.write_bytes(bad)
                entry.update(programs.inspect_stage(original, stage), sha256=programs.sha256(path))
                self.path.write_text(json.dumps(pack))
                self.env["PBR_PROGRAMS_SHA256"] = programs.sha256(self.path)
                self.probe("single", "environment")
            path.write_bytes(original)
            entry.update(programs.inspect_stage(original, stage))

    def test_binding_bytes(self):
        # Relabel a stage flag, enlarge a count past 255, truncate a name or
        # inflate the table length. Keep the original contract metadata and update
        # the outer digest so the runtime has to read the uniform records.
        source = self.root / "variants/metal"
        surface = copy.deepcopy(self.variants["programs"]["entries"]["surface"])
        pack = dict(self.variants["programs"], entries={"surface": surface})
        for stage in programs.STAGES:
            file = f"surface.{stage}.bin"
            shutil.copyfile(source / file, self.path.parent / file)
        path = self.path.parent / "surface.fragment.bin"
        original = path.read_bytes()
        kind = original.index(b"u_pbrPaint") + len(b"u_pbrPaint")
        for offset, mask in ((kind, 0x10), (kind+2, 1), (22, 0xff), (20, 0xff)):
            with self.subTest(offset=offset):
                bad = bytearray(original)
                bad[offset] ^= mask
                with self.assertRaises(ValueError):
                    programs.inspect_stage(bytes(bad), "fragment", "surface")
                path.write_bytes(bad)
                pair = pack["entries"]["surface"]
                pair["fragment"]["sha256"] = programs.sha256(path)
                self.path.write_text(json.dumps(pack))
                self.env["PBR_PROGRAMS_SHA256"] = programs.sha256(self.path)
                self.probe("single", "surface")

    def test_normal(self):
        programs.verify_programs(json.loads(self.probe(expected=0)), self.report)
        with self.assertRaises(ValueError):
            programs.verify_programs({}, self.report)
        for stages in self.report["programs"]["entries"].values():
            for stage in stages.values():
                self.assertIn("src/bgfx_shader.sh", stage["inputs"])
                self.assertEqual(stage["defines"], ["TEST=1", "CONTROL=0"])

    def test_layout(self):
        data = (self.path.parent / "present.vertex.bin").read_bytes()
        for bad in (data[:20], data[:-1], data.replace(b"float2 _entry", b"float3 _entry"),
                    data.replace(b"float2 _entry", b"short2 _entry")):
            with self.assertRaises(ValueError):
                programs.validate_pair(bad, (self.path.parent / "present.fragment.bin").read_bytes())

    def test_manifest(self):
        self.probe("subset")
        self.env["PBR_PROGRAMS_SHA256"] = "0"*64
        self.probe()
        for field in ("pins", "build_id", "commit", "profile", "format", "entries"):
            manifest = dict(self.report["programs"], **{field: "invalid"})
            self.path.write_text(json.dumps(manifest))
            self.env["PBR_PROGRAMS_SHA256"] = programs.sha256(self.path)
            self.probe()

    def test_rehashed_binary(self):
        binary = self.path.parent / "present.fragment.bin"
        data = bytearray(binary.read_bytes())
        for offset in (0, 3, 4):
            data[offset] ^= 1
            binary.write_bytes(data)
            manifest = json.loads(self.path.read_bytes())
            entry = manifest["entries"]["present"]["fragment"]
            entry.update(sha256=programs.sha256(binary), input_hash=int.from_bytes(data[4:8], "little"))
            self.path.write_text(json.dumps(manifest))
            self.env["PBR_PROGRAMS_SHA256"] = programs.sha256(self.path)
            self.probe()
            data[offset] ^= 1

    def test_binary(self):
        binary = self.path.parent / "present.fragment.bin"
        data = bytearray(binary.read_bytes())
        binary.unlink()
        self.probe()
        for offset in (3, 4, -1):
            original = data[offset]
            data[offset] ^= 1
            binary.write_bytes(data)
            self.probe()
            data[offset] = original
        bad = dict(self.report, programs_sha256=hashlib.sha256(data).hexdigest())
        with self.assertRaises(ValueError):
            programs.stage_programs(self.root, self.cwd / "bad", bad)


if __name__ == "__main__":
    unittest.main()
