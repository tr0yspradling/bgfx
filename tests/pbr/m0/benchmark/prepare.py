"""Instrument a disposable copy of the pinned 17-drawstress example only."""
import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIN = "480b30456b652d39d5bff0e2cdba07755f3bb910"
FIXTURE = Path("examples/17-drawstress")
# Lock the draw loop, embedded shaders, entry points and Stats implementation
# used to interpret the trace. The build harness also checks the three Git pins.
INPUTS = {
    "examples/17-drawstress/drawstress.cpp": "c6e06b12f17ee4ff388501ba2960fb2b8b7dd6d38b52d8dccaa1823cd882c002",
    "examples/17-drawstress/vs_drawstress.bin.h": "dec72dce9bff40dc15c7e15409ca471307bffa3273703b56474daaa49e85fdbc",
    "examples/17-drawstress/fs_drawstress.bin.h": "ca972047e5353030ce512b161c3307b168e518f9d1be0e00e1f765da0baac7df",
    "examples/17-drawstress/vs_drawstress_tex.bin.h": "2207a627124975a8bec469a166a407c9c34e0aaa84e76d5f741ec8ac7b1f91dc",
    "examples/17-drawstress/fs_drawstress_tex.bin.h": "043eae104f46e79c484e878bdfdf2b009a8454a59994f21be30d5b49b522a61f",
    "examples/common/entry/entry.cpp": "fe404d6089e422ca7c5ccd60f9c36d0c133c6b195554d0832c6db0d1ebf18b75",
    "examples/common/entry/entry_windows.cpp": "c533a9597fc204d3993f9ce6a1be987c221a92e63dcbb9b788939d4db9699cab",
    "examples/common/entry/entry_x11.cpp": "210950c72f1499e2ad1ae19550df3f52ac4680d726963cd9c3c66cc89a481b57",
    "include/bgfx/bgfx.h": "48916869a11d41c9d86650dc627e506782ac10bb2bfa24c3c4c2a6fa1a559f42",
    "src/bgfx.cpp": "372e1134adb4e8a7fe15225d0df5acdfe161979c3dc099fd1d8cdfe6207bff00",
    "src/renderer_d3d12.cpp": "21346fa98dfeb6413fed2f220d1a0fa5cf27c8f179c4e2394de7b3f5f5ca1e2f",
    "src/renderer_vk.cpp": "7cb39ad96732489986916e761990c0d48c8e70b90f121c4c668da1d68365248c",
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def instrument(source):
    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f"expected one occurrence of {old!r}")
        source = source.replace(old, new)

    def section(start, end, new):
        a = source.index(start)
        b = source.index(end, a)
        replace(source[a:b], new)

    replace('#include "imgui/imgui.h"', '#include "m0_timing.h"')
    section('#if BX_PLATFORM_EMSCRIPTEN', 'int32_t threadFunc', '')
    replace('\t\tArgs args(_argc, _argv);', '\t\tm_sample.configure(_argc, _argv);')
    replace('m_width  = _width;', 'BX_UNUSED(_width, _height);\n\t\tm_width  = m_sample.width;')
    replace('m_height = _height;', 'm_height = 1440;')
    replace('m_reset  = BGFX_RESET_NONE;', 'm_reset  = m_sample.reset;')
    section('\t\tm_last = m_timeOffset', '\t\tinit.swapChain.nwh', '''\
		bgfx::Init init;
		init.type     = m_sample.backend;
		init.vendorId = uint16_t(m_sample.vendor);
		init.deviceId = uint16_t(m_sample.device);
		init.fallback = false;
''')
    replace('bgfx::init(init);', 'm_sample.initialize(init);')
    replace('\t\t// Imgui.\n\t\timguiCreate();\n\n', '')
    replace('\t\timguiDestroy();\n', '')
    replace('\t\t// Shutdown bgfx.', '\t\tm_sample.verifyFinal();\n\t\t// Shutdown bgfx.')
    replace('\t\treturn 0;', '\t\treturn m_sample.write();')
    section('\t\t\tconst int64_t now = bx::getHPCounter();', '\t\t\tconst float* mod',
            '\t\t\tconst float time = float(m_sample.step) / 60.0f;\n\n')
    replace('\t\t\tbgfx::end(encoder);',
            '\t\t\tm_sample.workerDone[_tid] = bx::getHPCounter();\n\t\t\tbgfx::end(encoder);')
    replace('\t\tif (!entry::processEvents(',
            '\t\tconst int64_t start = bx::getHPCounter();\n\t\tif (!entry::processEvents(')
    section('\t\t\tconst int64_t now = bx::getHPCounter();', '\t\t\tconst bx::Vec3 at', '''\
			if (!m_sample.ready(m_width, m_height, m_debug, m_reset) )
			{
				return m_sample.waitForWindow();
			}
			const uint32_t numThreads = uint32_t(m_numThreads);
			m_sample.begin(start, numThreads);

''')
    replace('\t\t\tif (1 < numThreads)', '\t\t\tm_sample.dispatch();\n\t\t\tif (1 < numThreads)')
    section('\t\t\t// Advance to next frame.', '\n\t\t}\n\n\t\treturn false;',
            '\t\t\treturn m_sample.advance();')
    section('\tint64_t  m_last;', '\tbx::Thread m_thread', '\tm0::Measurement m_sample;\n\n')
    return source


def prepare(root):
    if root.absolute() != root.resolve(strict=True):
        raise ValueError("refusing a redirected staging root")
    root = root.resolve(strict=True)
    target = root / FIXTURE / "drawstress.cpp"
    if (root.parts[-2:] != ("stress", "bgfx") or root == HERE.parents[3]
            or (root / ".git").exists() or target.resolve(strict=True) != target
            or target.stat().st_nlink != 1):
        raise ValueError("use only an isolated, non-linked <run>/stress/bgfx copy")
    for path, expected in INPUTS.items():
        if digest(root / path) != expected:
            raise ValueError(f"unexpected bytes for {path} at {PIN}")
    header = target.with_name("m0_timing.h")
    temporary = target.with_name("drawstress.cpp.m0-tmp")
    manifest = root.parent / "instrumentation.json"
    if any(p.exists() for p in (header, temporary, manifest)):
        raise FileExistsError("use fresh isolated outputs")
    updated = instrument(target.read_text(encoding="utf-8")).encode("utf-8")
    with header.open("xb") as out:
        out.write((HERE / header.name).read_bytes())
    with temporary.open("xb") as out:
        out.write(updated)
    temporary.replace(target)
    with manifest.open("x", encoding="utf-8") as out:
        json.dump({"bgfx": PIN, "input_sha256": INPUTS, "prepare_sha256": digest(Path(__file__)),
                   "instrumented_sha256": {p.name: digest(p) for p in (header, target)}},
                  out, indent=2)
        out.write("\n")
    print(manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("isolated_bgfx_root", type=Path)
    prepare(parser.parse_args().isolated_bgfx_root)
