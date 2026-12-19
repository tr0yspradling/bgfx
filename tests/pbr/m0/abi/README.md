# Generated interface and shared C99 checks

Run from the verified bgfx root after the M0 source check. Substitute your
build IDs for `linux-replay` and `w01`. Use a fresh `abi-replay` directory for
each run. The scripts require Python 3.10+, Git and the pinned
sibling repositories. They neither edit generated sources nor install tools.

## Regeneration

On Linux run the original GNU Make target in two disposable trees.

```sh
scratch=$(cat .build/m0/linux-replay/scratch.txt)
python3 -B tests/pbr/m0/abi/check_idl.py .build/m0/abi-replay/evidence/M0
```

On a host whose glibc cannot load the pinned GENie, append
`--runtime "$scratch/runtime/usr/lib/x86_64-linux-gnu"` to select the Linux
build's private loader directory. Only GENie runs with this loader. The
Windows cross-check runs the corresponding GENie action directly.

```powershell
py -3 -B tests/pbr/m0/abi/check_idl.py .build/m0/abi-replay/evidence/M0/idl-windows
```

Each platform stages the generator inputs from the reviewed commits and again
from the verified local HEADs. Both trees start without any of the 15 generated
files. The candidate's inputs and checked-in outputs must also match the
working tree. Inspect `interface-diff.txt` for the tool hashes, generation
logs, byte hashes and any differences against the checked-in or pristine files.

## Shared libraries

Pass one or more `label=path` arguments for libraries built by the corresponding
M0 run. Use a VS 2022 x64 developer shell on Windows. MSVC uses C11 mode for
the C99 source. GCC and Clang enforce C99 and reject nonstandard extensions.
The paths below use the build directories from the Windows and Linux scripts.

```powershell
$win = '.build/m0/w01'
$dll = 'bgfx/.build/win64_vs2022/bin/bgfx-shared-lib'
py -3 -B tests/pbr/m0/abi/test_exports.py -v
py -3 -B tests/pbr/m0/abi/check_exports.py .build/m0/abi-replay/evidence/M0/exports/windows `
  "ref=$win/ref/${dll}Release.dll" "ord=$win/ord/${dll}Release.dll" `
  "amg=$win/amg/${dll}Release.dll" "adbg=$win/adbg/${dll}Debug.dll" `
  "dbg=$win/dbg/${dll}Debug.dll" "fulldbg=$win/fulldbg/${dll}Debug.dll" `
  "combined=$win/combined/${dll}Release.dll"
```

Use both C99 callers on the [Linux builds](../linux/README.md). Select the
same private toolchain if it was staged for the library build. Otherwise use
the host compilers. Omit any rows you did not build and record those gaps.

```sh
scratch=$(cat .build/m0/linux-replay/scratch.txt)
if test -d "$scratch/llvm"; then
    export PATH="$scratch/llvm/usr/lib/llvm-20/bin:/usr/local/bin:/usr/bin:/bin"
    export LD_LIBRARY_PATH="$scratch/llvm/usr/lib/x86_64-linux-gnu"
fi
if test -d "$scratch/sdk"; then
    export CPATH="$scratch/sdk/usr/include"
    export LIBRARY_PATH="$scratch/sdk/usr/lib/x86_64-linux-gnu"
fi
python3 -B tests/pbr/m0/abi/test_exports.py -v
rel=bgfx/.build/linux64_gcc/bin/libbgfx-shared-libRelease.so
dbg=bgfx/.build/linux64_clang/bin/libbgfx-shared-libDebug.so
for cc in gcc clang; do
    python3 -B tests/pbr/m0/abi/check_exports.py \
      ".build/m0/abi-replay/evidence/M0/exports/linux-$cc" \
      "ordinary=$scratch/ordinary/$rel" "amalgamated=$scratch/amalgamated/$rel" \
      "gcc=$scratch/gcc/$rel" "clang=$scratch/clang/$dbg" --cc "$cc" || exit 1
done
```

The probe has no bgfx link dependency. It loads the resolved library,
requires version 178, rejects 177 and 179, compares all 230 table slots with
named exports on the two x64 ABIs,
and exercises initialization defaults, renderer enumeration and vertex layout.
Enumeration alone does not verify device initialization or native rendering.

Check `results.json` and the corresponding command logs for every row. The
expected C export list comes from the pinned public header. Windows additionally
exports the two GPU preference variables in `src/bgfx.cpp`. ELF can also expose
C++ implementation and dependency symbols. Inspect the retained full listings
and `*-non-api.txt` separately from the 231 required C exports.

## Windows C99 cross-check

From the VS 2022 x64 developer shell, use the completed Windows run and
the WSL [Linux run](../linux/README.md) with its private Clang 20 still in
place. The three IDs below select fresh output, Windows inputs and Linux
tools respectively. Add `--distro NAME` for a distribution other than Ubuntu.

```powershell
py -3 -B tests/pbr/m0/abi/windows_c99.py cross-replay w01 linux-replay
```

Clang under WSL targets `x86_64-pc-windows-msvc`. It reads the local Windows
SDK and MSVC headers through the mounted Windows filesystem. Native
`link.exe` links the objects against the original Windows artifacts, then
Windows runs the static and DLL callers. Check `exports/windows-c99/results.json`
and `logs/` under the new run's `evidence/M0/`.

The compiler uses `-std=c99 -pedantic-errors` with Microsoft compatibility
mode disabled. The SDK needs Microsoft syntax such as `__int64`. Clang's
`-fms-extensions` applies to the translation unit. Only the platform and
compiler headers are system includes. Warnings about Microsoft extensions
and language extension tokens are errors for the caller and public headers.
Controls check that a C99 designated initializer succeeds and that C11
`_Generic` and an explicit `__int64` in caller code fail. This is a Windows
ABI and C99 language-mode check with SDK extensions enabled.
