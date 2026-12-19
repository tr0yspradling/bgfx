"""Offline negative controls for Linux link-map and stock Debug evidence parsing."""
from pathlib import Path
import tempfile
import unittest

from build import CORE, core_counts
from smoke import inspect_tga, select_device, verify_backend


CPU = """GPU0:
    vendorID = 0x10005
    deviceID = 0x0000
    deviceName = llvmpipe (test)
    deviceType = PHYSICAL_DEVICE_TYPE_CPU
"""
GPU = """GPU1:
    vendorID = 0x1234
    deviceID = 0x5678
    deviceName = Test GPU
    deviceType = PHYSICAL_DEVICE_TYPE_DISCRETE_GPU
"""
TRACE = """Using physical device 1: Test GPU
Capabilities (renderer Vulkan, vendor 0x1234, device 0x5678):
Shutdown complete.
"""


class LinuxTests(unittest.TestCase):
    def test_linker_definitions(self):
        names = (*CORE, "bgfx::init(bgfx::Init const&)", "bgfx::frame(unsigned char)", "bgfx::shutdown()")
        records = [f"  0x0000000000ab1020   {name}\n" for name in names]
        references = "bgfx_init  libbgfx.a(bgfx.o)\nbgfx::shutdown() main.o\n"
        counts = core_counts("".join(records) + references)
        self.assertEqual(list(counts.values()), [1] * 7)
        changed = core_counts("".join(records[1:]) + records[-1])
        self.assertEqual(changed["bgfx_init"], 0)
        self.assertEqual(changed["bgfx::shutdown"], 2)

    def test_adapter_selection(self):
        selected = select_device(CPU + GPU, (0x1234, 0x5678))
        self.assertEqual(verify_backend(TRACE, selected)["physical"], "Test GPU")
        for summary in (CPU, GPU + GPU, GPU.replace("DISCRETE_GPU", "CPU")):
            with self.assertRaises(RuntimeError):
                select_device(summary, (0x1234, 0x5678))

    def test_software_vendor_low_bits(self):
        trace = TRACE.replace("Test GPU", "llvmpipe (test)").replace("1234", "0005").replace("5678", "0000")
        self.assertEqual(verify_backend(trace, select_device(CPU, None))["caps_vendor"], "0005")

    def test_fallback_mismatch_and_incomplete_run(self):
        device = select_device(GPU, (0x1234, 0x5678))
        for trace in (TRACE.replace("Vulkan", "Noop"), TRACE.replace("5678", "5679"),
                      TRACE.replace("Test GPU", "Other GPU"), TRACE + TRACE, TRACE + "BGFX FATAL",
                      TRACE + "VK_ERROR_DEVICE_LOST", TRACE.replace("Shutdown complete.", "")):
            with self.assertRaises(RuntimeError):
                verify_backend(trace, device)

    def test_reject_blank_and_truncated_images(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "sample.tga"
            header = bytes([0, 0, 2] + [0] * 9 + [0, 5, 208, 2, 24, 32])
            for body in (b"", bytes(1280 * 720 * 3)):
                target.write_bytes(header + body)
                with self.assertRaises(RuntimeError):
                    inspect_tga(target)


if __name__ == "__main__":
    unittest.main()
