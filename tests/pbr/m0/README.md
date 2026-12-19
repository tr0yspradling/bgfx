# M0 · Fork baseline and compatibility

[Recorded results](RESULTS.md) · [Linux](linux/README.md) · [C99 and IDL](abi/README.md) · [Windows CMake](cmake-probe/README.md) · [Linux CMake](cmake-probe/linux/README.md) · [Timing protocol](benchmark/README.md)

These probes leave bgfx's implementation, public interfaces, examples, licenses and
build definitions intact. The independent client uses public headers, three explicit
static archives and locally compiled cube shaders. Its triangle, window handling,
byte checks and lifetime diagnostics are test fixtures. No game or rendering feature
is included.

## Source gate

Run commands from a full-history checkout named `bgfx`, beside full-history
`bx` and `bimg` checkouts. Use Git with LF worktrees, e.g. clone with
`--config core.autocrlf=false`. Keep any existing work intact.

| Repository | Required build input |
| --- | --- |
| [bgfx](https://github.com/bkaradzic/bgfx) | `480b30456b652d39d5bff0e2cdba07755f3bb910` |
| [bx](https://github.com/bkaradzic/bx) | `dd48339d99bc5e5e54e16747779c909c8c95bb61` |
| [bimg](https://github.com/bkaradzic/bimg) | `8ac8ecf85671fb4923bf8e4ca53c1af38563298a` |

The fork may add only `tests/pbr/m0/` above that ancestor. Both dependencies must
match exactly. The gate also checks the two GENie binaries, API 178 and shader
format 14. Builds use isolated exports of the reviewed Git objects. The external
CMake probes separately check their actual compiler inputs against tracked files.
Treat a pin, tool or dependency mismatch as a failed row. Keep its logs and start
a fresh ID for recovery.

Use Python 3.10+ and the standard library. The Windows CMake wrapper probe uses
Python 3.12+. Raw logs contain absolute local paths. Keep them under the ignored
`.build/m0/<id>/evidence/M0/` directory. Never upload that tree wholesale.
Allow tens of GiB of scratch space for a full run.

## Windows x64

Use PowerShell 7, Git, tar, Visual Studio 2022 with x64 C++ tools, Windows SDK,
CMake 3.21+ and Ninja. Use an interactive desktop for the graphics steps only.
The wrapper initializes an x64 developer shell for each invocation. Change the
reference PCI vendor/device pair below to match the physical target.

```powershell
$id = 'win-replay'
$test = 'tests/pbr/m0'
$e = ".build/m0/$id/evidence/M0"
$device = @('10de','2684')
py -3 -B "$test/test_baseline.py"
py -3 -B "$test/benchmark/test_benchmark.py"
py -3 -B "$test/baseline.py"
pwsh -NoProfile -File "$test/win.ps1" $id host adapter-pre --device @device
pwsh -NoProfile -File "$test/win.ps1" $id ref dbg fulldbg ord --jobs 6
pwsh -NoProfile -File "$test/win.ps1" $id amg adbg minimal direct directdbg combined stress --jobs 6
pwsh -NoProfile -File "$test/win.ps1" $id archive-check shaders-ref shaders-ord matrix
```

Check each exit code and all matrix rows before continuing. The direct builds
reuse the ordinary bx and bimg archives for the corresponding configuration.

| Row | What it exercises |
| --- | --- |
| `ref`, `ord`, `fulldbg` | Two clean Release solutions and a full Debug solution with tools, individual examples and a shared library |
| `dbg` | Targeted ordinary Debug library, DLL and three conventional examples |
| `amg`, `adbg` | Generated amalgamation with individual examples and DLL, Release and Debug |
| `minimal` | Plain `--with-amalgamated vs2022` and the bgfx and bimg projects |
| `direct`, `directdbg` | Compile only `src/amalgamated.cpp` for bgfx without generation |
| `combined` | Combined Release examples route |
| `stress` | Isolated fixed-count copy of the upstream draw-stress workload |

Each row also links and runs a C caller. The optional `archive-check` compares
normal linkage with forced extraction of every bx archive member. Inspect
`exports/{ord,amg}/whole.json` for the actual result, including the known failing
control. For a second audit, use local LLVM with `llvm-pdbutil-14` or
`llvm-pdbutil` and run `python3 -B tests/pbr/m0/pdb_check.py win-replay` from
the same checkout under WSL. This compares each PDB identifier and age against
the linked Windows image and checks the retained functions and module.

## Graphics checks

```powershell
pwsh -NoProfile -File "$test/win.ps1" $id examples-dbg examples-adbg examples-ref examples-ord examples-amg --device @device
pwsh -NoProfile -File "$test/win.ps1" $id smoke-ref smoke-dbg smoke-fulldbg smoke-amg smoke-adbg smoke-minimal smoke-direct smoke-directdbg smoke-ref-23 --device @device --cycles
pwsh -NoProfile -File "$test/win.ps1" $id smoke-ord --device @device --cycles --diagnose
py -3 -B "$test/compare.py" $id
pwsh -NoProfile -File "$test/win.ps1" $id adapter-post --device @device
```

The `examples-*` steps capture unmodified programs using their own screenshot
support. The C99 program ignores backend arguments. Its controller sends
a screenshot event and close request only to the window it launched. Require
Debug renderer and PCI traces. A silent Release capture alone cannot certify the
adapter. Review every nonidentical image in `reproduction.json` and document
the differing region before accepting the comparison.

The `smoke-*` steps stage a standalone CMake project in a fresh directory.
Missing and swapped binaries must return 3 before initialization. Check the
include audit, map, input hashes, exact loaded bytes, fallback-disabled renderer,
before/after pixels and shutdown. The Windows consumer also matches the D3D12
device to its output using the public interop call on the render thread. For a
retry use a fresh `--tag`. The `-23` suffix requests C++23 for the application
alone. Record the actual compiler switch.

`--cycles` adds 32 warmup operations and 1,000 index-buffer create, draw and
destroy operations. `--diagnose` adds two fresh processes with 1,000 warmup frames
and 10,000 measured draws, comparing one allocation per draw with one per 1,000.
Eight additional frames settle the public handle counts at each checkpoint.
These observations do not constitute a GPU completion fence or allocator proof.

The [timing procedure](benchmark/README.md) is separate. Use
`py -3 -B "$test/benchmark/audit.py" <timing-output>` once per completed smoke
or baseline series to check the exported rows against raw clocks. A smoke series,
software Vulkan or partial GPU queries cannot qualify a native performance target.
