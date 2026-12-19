# M0 baseline report · 19 December 2026

**The acceptance gate remains open.** Windows x64 Direct3D 12 produced native
frames at both requested sizes. The user skipped the full timing series and
30-minute stability test. Linux x86-64 builds and software Vulkan passed under
WSL2. No native Linux GPU was available. Neither desktop has a qualified
performance baseline. Work stops at M0.

[Reproduction and pins](README.md) · [ABI](abi/README.md) · [Linux](linux/README.md) · [Measurement](benchmark/README.md)

## Source and builds

The three full-history checkouts were clean at setup. The fork branch
`fork/pbr` started at bgfx `480b30456b652d39d5bff0e2cdba07755f3bb910`.
The sibling checkouts were detached at the [reviewed pins](README.md#source-gate).
The history counts at those inputs were 9,700 bgfx, 2,221 bx and 477 bimg
commits. Source identity comes from Git. The older generated version header was
left alone. All three BSD license files and upstream notices were preserved.
Only tests and M0 documentation accompany the fork. The approved planning
documents stay in the parent workspace.

| Platform and configuration | Build seconds | bgfx static bytes | Shared bytes |
| --- | ---: | ---: | ---: |
| Windows ordinary Release, full reference | 410.81 | 14,688,896 | 2,047,488 |
| Windows ordinary Release, full repeat | 534.92 | 14,688,892 | 2,047,488 |
| Windows ordinary Debug, full | 368.19 | 20,173,944 | 10,051,584 |
| Windows generated amalgamated Release | 167.85 | 10,465,278 | 2,061,824 |
| Windows direct amalgamated Release | 14.57 | 8,211,958 | — |
| Linux GCC ordinary Release | 276.89 | 38,943,500 | 26,815,920 |
| Linux GCC generated amalgamated Release | 183.60 | 26,648,952 | 23,450,520 |
| Linux GCC direct amalgamated Release | 63.06 | 26,648,720 | — |
| Linux GCC full combined Release | 847.64 | 38,943,252 | 26,815,912 |
| Linux Clang full combined Debug | 552.04 | 19,279,264 | 13,493,608 |

Times cover different target sets, job limits and host loads. Direct builds reuse
pinned dependencies. Do not compare these as compiler benchmarks.

- **Windows E1.** MSVC 19.44.35228, MSBuild 17.14.40, SDK 10.0.26100.0,
  C++20 and pinned GENie 1203. All 11 rows linked and ran the C probe.
  Two clean ordinary builds reproduced all 77 project files, the same 220
  warning occurrences and the code and relocation payloads of 65 object files.
  The full Debug build emitted 50 warnings. The full and minimal amalgamated
  configurations agreed on all three library projects and the seven archived
  objects' code. Raw files vary with debug data, checksums, paths, timestamps
  and PDB IDs. Of 2,047,488 bytes in the repeated Release DLL, 105 differed.
  The differences were 78 path bytes, eight timestamp bytes, three build-time
  characters and 16 CodeView GUID bytes.
- **Linux E1.** Ubuntu 22.04.5 under WSL2. GCC 11.4 and isolated Clang 20.1.8
  completed the stock full targets. All 65 generated GNU Make files matched.
  The system glibc 2.35 could not start GENie, which needs GLIBC_2.38.
  A verified private Noble loader ran only GENie. Stock Clang 14 rejected
  a warning option. Demoting that diagnostic still left a C++20 compilation
  failure in a bundled tool. The Clang 20 run needed no warning override.
  An unattended Ubuntu update changed host tools during the first run. The
  post-update replay used fresh exports and verified tool hashes. No system
  packages were installed by the harness.
- **Diagnostics.** Inherited compiler warnings include unreachable code,
  conversions and missing return paths in bundled tools. Upstream generated
  amalgamated bx compiles Base64 definitions twice. Normal extraction links
  correctly. Forced extraction gives seven LNK2005 errors and LNK1169 on
  Windows and 13 duplicate strong symbols on Linux. Keep forced whole-archive
  linkage of that bx library blocked. Review the dependency separately before
  changing pins or its source list.

## Compatibility and images

- All 29 matched Windows PDB/image pairs had one bgfx core module and one
  definition per required retained function. All 27 Linux maps passed.
  Seven Windows DLLs and four Linux shared objects passed 15 host caller/library
  combinations. Every one of 231 C names and 230 function-table slots matched.
  API 178 succeeded, 177 and 179 returned null. All 15 IDL outputs regenerated
  byte-for-byte from pristine and candidate inputs on both hosts. ELF C++
  implementation symbols vary. Match compiler, configuration and dependencies.
- MSVC used C11 mode. GCC and Clang ran strict C99 checks on Linux. In an
  additional Windows-target check, Clang 20 under WSL emitted x64 C99 COFF
  objects, MSVC linked them and Windows ran 11 static and seven DLL cases.
  The SDK required Microsoft extensions enabled for the translation unit.
  The caller controls rejected C11 and Microsoft-only constructs. Fully
  extension-free Windows compilation failed in the SDK headers.
- Both offline CMake probes selected the pinned source paths, compiled 25
  ordinary or one amalgamated bgfx unit, and rejected a wrong path.
  Fork-specific identity and installed-package tests belong to later milestones.
- **Windows E3 for the observed frames.** Windows 11 Pro 24H2 build 26100.1542,
  Ryzen 7 7800X3D, RTX 4090, PCI 10de/2684, driver 621.14, feature level 12.2.
  DXGI listed two matching PCI pairs with different LUIDs. The external consumer
  verified the D3D12 device owning its monitor, adapter 0 and output 0.
  Unmodified Debug `01-cubes`, `25-c99` and `18-ibl` confirmed that renderer
  and PCI pair. The C99 sample selected its default backend. Release emitted
  no such trace. Its captures provide visual corroboration only.
- At 1280×720 all three ordinary Release repetitions and the ordinary Debug
  captures matched byte-for-byte. Debug ordinary and amalgamated also matched.
  Manual review of the Release ordinary/amalgamated pair found 95 changed RGB
  pixels only in the live latency digit in `01-cubes`, x=223–234 and y=217–230.
  It read 0 versus 1. The remaining pixels and both other images matched.
- **Linux E2.** Nine unmodified example runs under WSLg passed. Debug reported
  Vulkan on llvmpipe, Mesa 23.2.1. The two GCC modes had identical C99 frames
  and 71 changed pixels in each C++ frame, confined to the memory counter.
  The native timing runner rejected WSL before launch.
- Shaderc 1.19.178 compiled the pinned cube pair in format 14. DXC resolved to
  the staged upstream compiler. DXIL contains `vs_6_0` and `ps_6_0`. Both
  Windows runs and both Linux builds produced identical SPIR-V 1.0
  bytes per stage. The public-only client rejected missing and swapped stages,
  echoed the exact loaded bytes, drew an RGB triangle, checked 640×360 and
  800×480 captures and exited cleanly. The optional C++23 application used
  MSVC's latest mode and Clang's C++2b mode. D3D12 reported zero triangles
  for the non-indexed draw despite correct pixels. The indexed check reported
  one. The diagnostic did not change renderer behavior.

## Short timing observations only

The fixed `17-drawstress` copy submitted 40³ indexed cubes plus a view touch,
768,000 triangles, three worker encoders and no automatic adjustment, overlays,
texture binds or readbacks. Both native runs used the same adapter and flags.
These 60-frame checks followed 32 warmup frames while compilation was active.
Clocks measure intervals between frame returns. They do not measure scanout.

| Native drawable | FPS | Median ms | p95 ms | p99 ms | GPU samples | GPU memory bytes | Peak process RSS bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2560×1440 | 30.54 | 23.63 | 66.37 | 257.76 | 58/60 | 169,574,400 | 608,395,264 |
| 3440×1440 | 30.92 | 24.69 | 66.46 | 220.71 | 59/60 | 185,303,040 | 595,849,216 |

Initialization took 609.5 and 706.5 ms. First workload returns took 3,021.6
and 3,073.3 ms from sample initialization. Filesystem and driver caches were
retained. There were 15 programs, 1,025 textures, 19 shaders and five each of
vertex and index buffers. GPU IDs 52 and 57 at 2560 and 53 at 3440 were
missing after repeats. The D3D12 query loop can drain several results before
the public statistic is sampled. Missing durations remain blank. No complete
GPU score, 60 fps decision or PBR performance claim follows.

The independent Windows consumer returned to three index-buffer handles and
46,731,264 reported GPU bytes after 1,000 resource cycles. Observed GPU peaks
at startup and resize were 44,670,976 and 47,714,304 bytes in the ordinary
repeat. Early process RSS increased by up to 2.90%. After a separate 1,000-frame
warmup, 10,000 draws with fresh index buffers ended 0.86% below starting RSS.
Reusing buffers ended 1.06% below. GPU and buffer bytes stayed flat. These
samples cover a single resource type and cannot rule out all leaks.

## Gate and deferred work

Keep both native timing rows open on each desktop. The requested long runs
were skipped. Native Linux Vulkan still requires a physical adapter and display.
Replay Apple Silicon Metal only on that Mac. Keep Intel Mac verification separate
and unverified. Native Xbox feasibility remains after the first desktop release.
There is no M1 implementation, gameplay, feature change or release claim.
