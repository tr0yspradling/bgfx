# Linux baseline replay

Run these commands from the verified bgfx checkout with its pinned bx and
bimg siblings. Use a fresh ID for each run. The build needs an x86-64 Linux
host with Python 3.10+, Git, GNU Make, GNU binutils, GCC, Clang, glibc,
C++20 standard library headers and the X11, XCB, GL and Vulkan development
files. The native consumer additionally needs CMake 3.21+.

## Build and audit

```sh
id=linux-replay
base=tests/pbr/m0
python3 -B "$base/linux/test_linux.py" -v
python3 -B "$base/linux/build.py" "$id" --jobs 4
run="$PWD/.build/m0/$id"
scratch=$(cat "$run/scratch.txt")
e="$run/evidence/M0"
```

On Ubuntu 22.04 x86-64 with the runtime libraries already present, append
`--jammy-sdk --llvm20-sdk` to the build command for the private toolchain
used in the stable WSL2 replay. These optional flags require curl,
dpkg-deb, gpg and gpgv. They download into the run, verify packages before
extracting them and never install packages or change the host loader.

- [jammy.lock](jammy.lock) pins the Ubuntu package URLs relative to
  [the distribution archive](https://archive.ubuntu.com/ubuntu/). Only
  GENie gets the Noble glibc loader and private library path. This pinned
  generator needs `fmod@GLIBC_2.38` on a host with glibc 2.35.
- The LLVM option verifies [LLVM's archive signature](https://apt.llvm.org/)
  and a fixed Jammy package index before extracting Clang 20.1.8, its
  built-in headers, libclang-cpp and libLLVM. The host C++ headers and
  linker remain in use. See `llvm20/`, `licenses/`, `toolchains.json` and
  `logs/clang-selector.log` in the evidence directory.
- The compiler and library hashes are checked again after every row.
  Keep a failed run separate if a host update changes the selected tools.
  The build uses a unique scratch directory in `/var/tmp` and preserves it
  for the remaining checks. It never edits the original examples.

The script builds individual examples with ordinary and GENie amalgamated
GCC Release libraries, compiles the bgfx amalgamation directly and runs
the upstream `make linux-gcc-release64` and `make linux-clang-debug64`
targets including combined examples and tools. Link maps, strict C99 tests,
archive membership and the API 178 success and 177/179 rejection controls
are in `exports/` and `logs/`. See [the shared ABI checks](../abi/README.md)
for all exports and the isolated IDL replay. The [build script](build.py)
generates `shader-smoke/manifest.json` with the GCC-built shaderc. It checks
the vertex and fragment bytes against a second build using Clang's Debug
shaderc and saves both manifests and the comparison.

The raw binaries can include absolute DWARF paths, linker build IDs and
`bx/src/bx.cpp` build times. `release-comparison.json` documents a separate
comparison of diagnostic copies. The raw hashes remain in `build-matrix.json`.
The generated amalgamated bx archive contains 13 duplicate Base64 symbols.
Conventional links select one member. A forced whole-archive link is
expected to fail at this pin and its log remains a compatibility finding.

### Earlier compiler diagnostic

Stock Clang 14 rejects the generated `-Wno-nan-infinity-disabled` option
under `-Werror`. Add `--diagnose-clang14` on a separate host-compiler run
to collect the original failure and retry using a fresh extracted tree and
`CFLAGS=-Wno-error=unknown-warning-option`. The core links there, while
the third-party Tint source still needs C++20 dependent-type support
missing in Clang 14. Preserve the default and diagnostic failures.
The diagnostic always retains a failed stock result. Clang 20 uses the
original flags and sources.

## Stock samples

Use an X11 session. The following commands open and close the three
unmodified example windows in each row using Mesa lavapipe. They require
the CPU Vulkan manifest and `vulkaninfo`. CPU outputs are E2 only.

```sh
python3 -B "$base/linux/smoke.py" "$id" ordinary
python3 -B "$base/linux/smoke.py" "$id" amalgamated
python3 -B "$base/linux/smoke.py" "$id" clang
```

The release rows record the Vulkan loader trace and compare 1280×720 RGB
captures. Debug also checks bgfx's own renderer, PCI identifiers, physical
device name and shutdown log. The combined C++ runner selects `01-cubes`
or `18-ibl` by its final argument. Both capture frame 30 at a fixed 60 Hz
simulation step. Stock `25-c99` ignores arguments and selects automatically.
The helper reads only its randomly titled X11 window and sends that window
WM_DELETE_WINDOW. No global input events are sent. Stock fallback stays on.

## Native Linux Vulkan

Use a fresh build on a native desktop. Record `vulkaninfo --summary`, display
mode, OS, GPU/driver and power state. Set `vendor` and `device` to the
expected PCI IDs in hexadecimal without the `0x` prefix. Run the following
Debug observation in place of the CPU Debug invocation. A different
selected GPU, software device, Noop or missing shutdown trace fails the test.

```sh
python3 -B "$base/linux/smoke.py" "$id" clang --adapter "$vendor" "$device"
```

The separate public consumer disables fallback. If using the private Jammy
SDK, expose its development paths to the consumer build in this shell.

```sh
if test -d "$scratch/sdk"; then
    export CPATH="$scratch/sdk/usr/include"
    export LIBRARY_PATH="$scratch/sdk/usr/lib/x86_64-linux-gnu"
    export PATH="$scratch/cmake/usr/bin:$PATH"
    export LD_LIBRARY_PATH="$scratch/cmake/usr/lib/x86_64-linux-gnu"
fi
for mode in ordinary amalgamated; do
    src="$scratch/$mode/bgfx"
    python3 -B "$base/smoke.py" --run "$run" --name "native-$mode" \
      --source "$src" --libs "$src/.build/linux64_gcc/bin" \
      --shaders "$e/shader-smoke" --device "$vendor" "$device" --cycles
done
```

For an explicit CPU consumer check, replace `--device "$vendor" "$device"`
with `--software` and use a separate name. Missing and wrong-stage binaries
must fail. Both loaded byte streams, resize captures and shutdown must match.

Build the [fixed workload](../benchmark/README.md) in its own tree.
Stop other workloads before timing. Keep the application visible at native
size for both 2560×1440 and 3440×1440. Save raw frames and all partial
GPU intervals. Do not infer Linux performance from WSL or a CPU adapter.

```sh
python3 -B "$base/benchmark/build_linux.py" "$id" --jobs 4
exe="$scratch/stress/bgfx/.build/linux64_gcc/bin/example-17-drawstressRelease"
run_linux_m0_measurement() {
    python3 -B "$base/benchmark/run.py" --exe "$exe" \
      --vendor "0x$vendor" --device "0x$device" "$@"
}
run_linux_m0_measurement --out "$e/native-smoke" --smoke
run_linux_m0_measurement --out "$e/native-baseline"
run_linux_m0_measurement --out "$e/native-soak" --soak-minutes 30
```
