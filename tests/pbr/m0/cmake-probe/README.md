# M0-T10 · CMake source resolution on Windows x64

This development check builds the [reviewed CMake integration](https://github.com/bkaradzic/bgfx.cmake/tree/bde764cb5c705241fb9cb1bab22cc9e7327e61cb)
with the three local M0 source roots. Its default bgfx and bx revisions differ
from the M0 pins. Both builds use explicit absolute source directories and a
fresh Ninja cache. The external project and its CC0 license stay in the run
directory. No installation or system changes are needed.

Run from the bgfx checkout in an x64 Visual Studio 2022 developer PowerShell
with CMake 3.21+, Ninja and Python 3.12+. Choose a new run ID for each replay.
The only online step is staging the source archive. To replay offline, point
`$archive` at an existing verified file and skip the download.

```powershell
$id = 'cmake02'
$rev = 'bde764cb5c705241fb9cb1bab22cc9e7327e61cb'
$stage = New-Item -ItemType Directory -Path ".build/m0/$id/staging" -ErrorAction Stop
$archive = Join-Path $stage.FullName "bgfx.cmake-$rev.tar.gz"
curl.exe -fLsS --output $archive "https://codeload.github.com/bkaradzic/bgfx.cmake/tar.gz/$rev"
if ($LASTEXITCODE) { throw 'Archive download failed' }
py -3 -B tests/pbr/m0/cmake-probe/probe.py $archive $id
if ($LASTEXITCODE) { throw 'Inspect the command logs before retrying' }
```

The script checks the archived commit and SHA-256 digest before extraction.
If GitHub changes its compression, use the retained archive or review the new
bytes before changing the digest. It checks each full-history Git pin and
rejects unexpected source changes. The local M0 tests are outside the library
source globs.

The control must reject a substituted bgfx path before adding the external
project. The two positive rows check the actual compiler and header inputs,
C++20 conformance switches, no RTTI or exceptions, and exactly one C++ and one
C entry point from the expected library member. A CPU-only executable checks
renderer enumeration and API 178. These are build and linkage results. The
M1 fork-specific binary identity check and M7 installation test remain separate.

Look under `.build/m0/<run-id>/evidence/M0/cmake/` for `resolution.json`,
command records, caches, compiler inputs, dependencies and link maps.
Raw logs contain local paths and should stay in the ignored run directory.
