# M1 · Integration tests

Reuse one ordinary Debug and Release project across milestones. The fresh
IDs below keep evidence separate. Run the full build matrix only for a
required compatibility check. It exports source copies and builds several
incompatible configurations for every invocation.

## M1-T01 · CPU contract

Run the CPU checks from the fork root on macOS arm64 with Xcode and Python
3.10 or later. Choose a fresh run ID each time.

```sh
python3 -B tests/pbr/m1/run.py contract-01
```

The runner compiles [contract.cpp](contract.cpp) as C++20 with exceptions
and RTTI disabled. It runs Debug and Release with `BGFX_CONFIG_PBR` set to
0 and 1. In this command the define selects the fixture configuration. The test uses
bgfx types and the [private checks](../../../src/pbr/contract.inl) directly.
It links no rendering library and opens no window.

Look in `.build/m1/<id>/evidence/M1/contract-tests.json` for the per-case
results, input hashes, compiler, commands and relative log paths. Resolve
the log paths from the run directory and run the commands from the fork root. Keep the
report private. A failed build, failed check or invalid report returns a
nonzero exit status. Use a separate clean M0 checkout for baseline replay.
The M0 source gate deliberately rejects additions outside `tests/pbr/m0/`.

## What the fixtures check

The checks take a snapshot of device state, then call the supplied operation
only on success. The caller must supply a null snapshot before initialization
or after shutdown. Calling `getCaps()` is unsafe as an initialization test.
A registered slot identifies the same context being created twice. A failed
attempt must preserve the slot. This does not impose a global context limit.

The frame plan describes a single-sample RGBA16F color target and D24S8
depth target for this fixture. It supplies all active view IDs, including
the ordinary draw, in host execution order. IDs need not increase. The
caller owns the array for the duration of the check. Zero drawable size
suspends the frame.

| First condition encountered | Expected status |
| --- | --- |
| Feature disabled, even before device initialization | `Disabled` |
| No live device snapshot | `DeviceNotInitialized` |
| Noop or unresolved renderer | `UnsupportedRenderer` |
| Create again in an occupied slot | `DuplicateContext` |
| Missing, empty or over-capacity view list | `InvalidViewCount` |
| ID at or beyond the exclusive view limit | `ViewOutOfRange` |
| Repeated ID, including a host collision | `ViewCollision` |
| Zero color width or height | `Suspended` |
| Dimensions differ or exceed the device limit | `IncompatibleTarget` |
| Missing color slot, HDR sampling or HDR framebuffer support | `UnsupportedColor` |
| Depth format lacks framebuffer support | `UnsupportedDepth` |
| Valid request and successful operation | `Ok` |

Every rejected or suspended request must leave the allocation, view-change
and draw counters at zero. The counters measure entry into the supplied
CPU operations. Successful creation records one allocation and publishes
one slot. A successful frame records one of each effect. These controls
catch unconditional rejection. The same tests also fail if an operation
runs before an error is returned. The fixtures use synthetic capabilities
and make no claim about GPU support, native calls or actual memory usage.

## Integration boundary

The proposed `bgfx::pbr::create` and `bgfx::pbr::prepareFrame` operations
correspond to the private creation and frame checks. Keep context and
texture handle names qualified because bgfx already uses both names.
The pinned tree has no conflicting `bgfx::pbr`, `u_pbr*` or `s_pbr*`
definitions. Recheck names when changing the pin.

The disabled CPU fixture requires no exported stub. Later tasks must supply
real initialization and registration state, verify the selected adapter and
validate live targets before allowing work. These tests cover only the
M1-T01 part of FRAME-01.

## M1-T02 · Static integration

Use `--with-pbr` when generating the **static bgfx** project with GENie.
Omit it to keep the default build free of PBR. Use separate build trees for
each option set. Changing the option in place can leave old objects in an
archive. Keep PBR out of the shared `BGFX_CONFIG` environment variable.
For direct amalgamation, compile only `src/amalgamated.cpp` with
`-DBGFX_CONFIG_PBR=1` to opt in. Omit the define or set it to zero to opt out.
Link bx normally in every case.

Include [bgfx/pbr.h](../../../include/bgfx/pbr.h) explicitly to use
`bgfx::pbr::validateFrame`. It returns a `bgfx::pbr::ValidationStatus` and
uses the same frame plan and device snapshot rules as the fixture. It
performs no submission, allocation or initialization. The declaration is
available to consumers without private build defines. Only the enabled
static library supplies the definition. The core header and shared C99
interface remain unchanged.

From the fork root on macOS arm64, use the pinned sibling bx and bimg
checkouts, Xcode, GNU Make and Python 3.10 or later. Choose a fresh ID.

```sh
python3 -B -m unittest discover -s tests/pbr/m1 -v
python3 -B tests/pbr/m1/build_macos.py links-01
python3 -B tests/pbr/m1/check_macos.py links-01
```

The build script checks full history, M1-T01 ancestry and clean dependency
pins. It exports HEAD plus local bgfx changes, including untracked files
visible to Git. It builds Debug and Release in six isolated workspaces
with PBR off and on in each route. On APFS each workspace starts as a
copy-on-write clone of the same snapshot. Allow about 7 GiB of peak
free space if the filesystem requires full copies. The two concurrent builds default to six
make jobs each. Use `--jobs` to adjust that count.

For new runs, `inputs.json` records the generated scratch files. After
T02 or T03 passes, the checker keeps the standalone PBR object for the
duplicate-member control and removes other unchanged matrix objects and
dependency files, plus the disabled example executables and their DWARF
payloads after recording executable hashes. Keep the libraries, sources,
projects and evidence for replay. Failed checks and historical runs
without a scratch inventory retain their files.

The [public consumer](link.cpp) checks that the header coexists with a
host-defined `Status` macro and tests the C99 interface version in every
row. Enabled rows also test missing, valid and out-of-range frame inputs.
The [audit](link_map.py) compares all archive members and definitions with
the live Apple linker map. Since M1-T03, an ordinary enabled build must
supply one `validateFrame` and one `getBuildInfo` in `pbr.o`. Both
amalgamation routes must supply them in their sole member,
`amalgamated.o`. Disabled archives, disabled links and
the generated shared libraries must have no PBR definitions. The two
generated project types also build all 57 existing examples with PBR off.
The direct rows reuse the matching ordinary bx and bimg libraries.

Keep `.build/m1/<id>/evidence/M1/link-maps/` private. It contains the
commands, generated project rules, logs, maps, symbol lists and
`links/results.json` with owners and artifact hashes. These checks do
not launch examples or qualify a renderer. Compare IDL regeneration and
run the shared C99 ABI probe separately when build inputs change.

## M1-T03 · Build identity

Call `bgfx::pbr::getBuildInfo()` before initializing a device. The enabled
static library owns the immutable result. Check `queryVersion == 1` and
`structSize == sizeof(bgfx::pbr::BuildInfo)` before reading the payload.
Keep this query layout frozen. Use a new symbol for an incompatible
query layout. Compare the build ID, fork
commit and compatibility fields with the expected package before use.
The PBR package compatibility revision starts at 1. Bump it for an
incompatible interface change. The bgfx API and shader binary versions
are separate. Zero environment and asset schemas mean no supported
content formats yet.

For a packaged build, supply `BGFX_PBR_BUILD_ID` and `BGFX_PBR_FORK_COMMIT`
as string literals when compiling the library. The consumer needs neither
define. Without the pair, an unpackaged build returns empty strings and
cannot pass the package check. Specifying only one is a compile error.

The macOS runner writes a [development record](package_id.py) per enabled
row before compilation. Its ID is the lowercase SHA-256 of the sorted,
compact JSON `inputs` object. This covers the Git revisions, local library
sources and build scripts, compatibility, target, SDK, compiler digest,
mode, route and generated makefile digest or direct compilation flags.
The fork commit identifies HEAD before local changes. The archive digest
is recorded separately after linking. These local records do not qualify
an installed release.

From the fork root, use a fresh run ID and the verified M0 `mac01`
directory containing its build matrix and ordinary Debug (`dbg`) and
Release (`ref`) stock archives. The [stock check](stock_macos.py) pins
the matrix digest from the accepted M0 archive and verifies the selected
library against it.

```sh
python3 -B tests/pbr/m1/build_macos.py identity-01 --enabled-only
python3 -B tests/pbr/m1/check_macos.py identity-01 --stock .build/m0/mac01
```

The [consumer](build_id.cpp) checks the ordinary C interface and calls
only the build query from PBR. All six rows must match their records
exactly and reject missing or mismatched IDs, a different commit and a
different compatibility revision. The consumer must also reject an unknown
query version and a truncated layout. Each stock link reuses the same object,
bx, bimg and frameworks. Only an unresolved `bgfx::pbr::getBuildInfo()`
qualifies. Keep the resulting `.build/m1/<id>/evidence/M1/build-id.txt`
and adjacent `link-maps/` private. No renderer or shader is started.

## M1-T04 · Apple Silicon renderer selection

Use the accepted ordinary Release package from T03 with its original
build directory, evidence ZIP and independently recorded SHA-256. Run
from the fork root in a native macOS arm64 desktop session on the named
GPU. Choose a fresh run ID and set `T03_ZIP` and `T03_SHA256` first.

```sh
python3 -B -m unittest discover -s tests/pbr/m1 -v
python3 -B tests/pbr/m1/renderer_macos.py selection-01 \
  --t03 "$T03_ZIP" --sha256 "$T03_SHA256" --gpu "Apple M3 Max"
```

The [runner](renderer_macos.py) verifies the package inputs and archive
hashes, then links the [probe](renderer_macos.mm) normally against the
snapshot. It requires one built-in Apple GPU, an online display and a
matching default Metal device. Before the three selection processes
start, it saves the requested policy and registry ID in `request.json`.

- **Strict.** Require Metal in the supported list. Disable bgfx fallback.
  Check both renderer queries and match the device, queue and display
  layer to the requested adapter before and after frame submission.
  On this backend the Apple device ID denotes the Metal GPU family.
- **Unavailable.** Request Direct3D 12, verify its absence and require
  a named diagnostic on stderr and exit 20 before initialization.
  This prevents the pinned selector from ranking other compiled backends
  when the requested renderer is absent.
- **Degraded.** Allow the host to select Metal explicitly after reporting
  the same unavailable preference. Keep automatic bgfx fallback disabled.
  Both Metal processes check a single-sample BGRA8 clear at the center
  of the drawable and shut down once.

Keep `.build/m1/<id>/evidence/M1/renderer.json` and its adjacent logs
private. The supported list describes compiled candidates. Only Metal
is launched. The format flags record capabilities for later work.
This probe creates no HDR targets and loads no PBR shaders.

## M1-T05 · Single-sample HDR targets on Apple Silicon

Use the T03 ordinary Release build directory, the T03 and T04 evidence
ZIPs and the independently verified T04 SHA-256. Run from the fork root
with the same active display and physical Metal adapter as T04. Use a
fresh run ID. The [runner](run_targets_macos.py) reads the T03 digest
from the verified T04 report, checks the package, links bx normally and
reuses the strict native host with the target fixture enabled.

```sh
python3 -B -m unittest discover -s tests/pbr/m1 -v
python3 -B tests/pbr/m1/run_targets_macos.py targets-01 \
  --t03 "$T03_ZIP" --t04 "$T04_ZIP" --sha256 "$T04_SHA256"
```

The [host fixture](targets_macos.inl) checks the package's `validateFrame`
contract, both format masks and separate `isTextureValid` queries for
RGBA16F sampling, RGBA16F rendering and D24S8 rendering. It rejects
unequal dimensions, zero or excessive sizes and anything outside the
single-sample plan before allocation. Three controls remove capabilities
from local snapshots. A separate control shortens the actual depth
texture by one pixel after preflight to test `isFrameBufferValid`.
Both attachments disable automatic mip generation.

The host keeps both texture references. Each successful replacement
creates and validates a complete pair before retiring the old framebuffer
and its two textures. Faults return invalid handles at the color, depth
or framebuffer allocation boundary. With the second allocation blocked,
the temporary color must be released exactly once. The old 2560 × 1440
pair must still work. The next replacement must render at 3440 × 1440.

The [sampling check](target_sample.inl) uses the unmodified Metal arrays
from bgfx's [debug font vertex](../../../src/vs_debugfont.sc) and
[fragment](../../../src/fs_debugfont.sc) programs at the upstream pin.
A floating-point palette clear sets red to 1 on the initial target,
4 on the retained target and 2 on the replacement. In a later view the
program samples red and interpolates from black to gray level 32. The
host expects exact BGRA8 center levels 32, 128 and 64 with alpha 255.
This checks actual sampling and catches a clamped or stale result.
Shader packaging, depth occlusion and quantitative linear readback
remain separate checks.

Keep `.build/m1/<id>/evidence/M1/target-probes.json` and its adjacent
logs private. Each request lists width, height and sample count. Active
handles are color, depth and framebuffer, in that order. A minus sign
marks a release. The [reader](targets_macos.py) verifies each event
sequence, attachment identity, pixels and live texture and framebuffer
counts after draining. The final counts must equal the starting counts.

## M1-T06 · Metal shader packaging on Apple Silicon

Run from the fork root with an active display on the T04 device. Set
`M0_ZIP` to the ordinary compiler run's evidence ZIP, and `T03_ZIP`,
`T04_ZIP` and `T05_ZIP` to the accepted M1 archives. Keep the original
M0 and T03 build directories beside their ZIPs. Supply the independently
recorded M0 and T05 hashes. T05 records the T04 hash and T04 records the
T03 hash. Choose a new run ID for each replay.

```sh
python3 -B -m unittest discover -s tests/pbr/m1 -v
python3 -B tests/pbr/m1/run_shaders_macos.py shaders-01 \
  --m0 "$M0_ZIP" --m0-sha256 "$M0_SHA256" --t03 "$T03_ZIP" \
  --t04 "$T04_ZIP" --t05 "$T05_ZIP" --t05-sha256 "$T05_SHA256"
```

The [packer](shader_pack.py) checks the ordinary arm64 shaderc against
M0 and builds the [original diagnostic sources](shaders/) with
`--platform osx -p metal`. They share one clip-space vertex stage,
one varying definition and the pinned [bgfx macros](../../../src/bgfx_shader.sh).
Each fragment has a distinct slot-zero sampler. The v14 interface hashes
cover names. Check the emitted Metal entry points, UV type, location
and bindings too. The sources live with this host fixture and are
independent of the T03 static library inputs.

The [runner](run_shaders_macos.py) links the T03 ordinary Release
archives normally. Each case runs a fresh copy of the executable with
just the manifest and stage files in a temporary directory outside
the workspace. The [loader](shader_load.inl) validates the bytes it
will pass to bgfx. The host supplies the original manifest SHA-256
separately in `M1_MANIFEST_SHA256`. This catches swapped fragments
even if their payload records were updated. The [controls](shader_cases.py)
require exit 21 and a specific error before initialization. For example,
assigning the textured variant to presentation must produce
`ShaderLoadError: present.variant` on stderr and in the observation.

The [draw](shader_draw.inl) uses the T05 single-sample RGBA16F and D24S8
pair at 2560 × 1440. A point-sampled linear half-float ramp passes through
the textured program. The second program samples that target, applies
unit-exposure luminance compression and encodes once into BGRA8Unorm.
For neutral input x, use x / (1 + x) from [Reinhard et al., equation 3](https://icg.gwu.edu/sites/g/files/zaxdzs6126/files/downloads/Photographic%20Tone%20Reproduction%20for%20Digital%20Images.pdf#page=3)
and the [ICC sRGB transfer function](https://registry.color.org/rgb-registry/srgb).
The first screenshot must show gray levels 0, 6, 33, 69, 124, 156, 188,
231 within one byte. The next must show the reverse sequence.
These are display bytes. Direct HDR readback belongs to T09.

Keep `.build/m1/<id>/evidence/M1/shader-manifest.json`, the staged
`metal/` pack, logs, observations and link map private. Timing fields
separate file loading, command creation, the inline creation frame
and both draw frames including screenshot overhead. Driver caches can
persist across processes. These timings carry no performance claim.

## M1-T07 · Orientation and depth on Apple Silicon

Use the T04 Mac and active display. From the fork root, choose a fresh
run ID and keep the accepted T03 ordinary Release build beside its ZIP.
The [runner](run_orientation_macos.py) defaults to the T03 `mac02` and
T04–T06 `mac01` archives. Use `--t03`, `--t04`, `--t05` and `--t06` for
alternate paths. For a new accepted T06 pack, supply its independently
recorded archive digest with `--t06-sha256`.

```sh
python3 -B -m unittest discover -s tests/pbr/m1 -p test_orientation_macos.py -v
python3 -B tests/pbr/m1/run_orientation_macos.py orientation-01
```

The runner writes [expected coordinates](orientation_cases.py) to
`request.json` before compiling the host. It verifies the T06 archive
and its chain back to T03, links bx normally and stages the executable
and unchanged Metal pack outside the workspace. Each width gets a fresh
process. The Metal drawable and single-sample RGBA16F and D24S8 targets
use the full pixel dimensions independently of the window size in points.

The [fixture](orientation_macos.inl) faces down −Z with a 90° vertical
field of view. Each triangle has constant eye depth, so the CPU can
divide by distance before sending positions to the T06 clip-space shader.
At distance d, a world offset (x, y) moves the image by (720x/d, −720y/d)
pixels from center. The second frame negates x and swaps the culled winding.

| Check | Expected observation in both frames |
| --- | --- |
| Texture and direction | A and B above C and D. Each color patch and all 35 cells per glyph follow the reflection. The arrow points right, then left. |
| Depth | The near rose triangle covers the overlap despite the later amber triangle. Both have an exposed sample. |
| Culling | The forward triangle is visible. Its reverse-wound counterpart leaves the panel visible. |
| Clip planes at 1 and 10 | Markers at 1.1 and 9 appear. Those at 0.9 and 11 disappear. |
| Aspect | The disk spans 360 pixels on both axes within one pixel. Check the interior and exterior along 64 radii. |

Each image has 155 fixed samples with one byte of RGB tolerance and
opaque alpha. The CPU also builds vertices for all four combinations
of `homogeneousDepth` and `originBottomLeft`. The two digits in each
`conventions` key give those flags in order. Each row records three
reference depths, four marker depths and three presentation V coordinates.
Only the device-reported combination runs on the GPU.

Keep `.build/m1/<id>/evidence/M1/` private. Open `orientation.png` for
the 2560 × 1440 normal frame. The other three PNGs include the width and
orientation in their filenames. See `orientation.json` for hashes, pixel
values, circle measurements, draw states and resource counts. These
captures measure the BGRA8 display output. Mixed draws and linear HDR
readback belong to T08 and T09.

## M1-T08 · Mixed draws on Apple Silicon

Use the T07 prerequisites and a fresh run ID. From the fork root run

```sh
python3 -B -m unittest discover -s tests/pbr/m1 -p test_frame_macos.py -v
python3 -B tests/pbr/m1/run_orientation_macos.py mixed-01 --mixed
```

The [runner](run_orientation_macos.py) freezes the [FRAME-02 cases](frame_cases.py)
in `request.json` before compiling. It links the T03 ordinary Release
package normally and stages the unchanged T06 pack outside the workspace.
Each width runs in a separate process on the strict T04 Metal device.
The [application](mixed_macos.inl) validates all five IDs before allocating
the T05 pair. It swaps the two world views within their reserved range
and reverses their CPU submission order together.

| View | Draw and check |
| --- | --- |
| 20 | T07 mesh and atlas, normal orientation. Retain the 155 samples and 64 circle rays. |
| 21 | Ordinary green strip with reversed winding and its own texture. Both world draws test and write shared depth. Only the first clears color and depth. |
| 30 | T06 presentation triangle from RGBA16F to BGRA8Unorm. |
| 40 | Opaque white application cross over the strip and panel, using display endpoints without blending. |
| 50 | Unrelated green corner marker. Configure its 32 × 16 viewport once and submit first. It must execute last and leave all four neighboring edges black. |

At distance 3 the strip passes behind rose at 2 and in front of amber at
4 and the panel at 8. At 9 only the exposed end remains. The first world
draw sets a scissor. If state survives submission, the next draw loses
either the strip end or the labels. Expect 18 additional pixel samples
per frame within one RGB byte, opaque alpha and identical images for
both orders at each distance.

Keep `.build/m1/<id>/evidence/M1/frame-trace.json`, the eight PNGs,
logs and link map private. Each row records twelve consecutive
`bgfx::frame()` returns across four selection frames, creation, four
mixed frames and three retirement frames. Compare the recorded
`commands` with the next swap's profiler entries in execution order.
Each entry holds the view ID, work type (2 for draw) and call count.
Clear mask 3 means color and depth, 0 preserves both. Discard mask
255 releases all draw state. The attachment list holds color, depth
and framebuffer handles. The resource list holds the atlas, green
texture, textured program and presentation program. These captures
check display pixels only. Direct HDR readback belongs to T09.

## M1-T09 · Linear HDR on Apple Silicon

At the T03 library snapshot, use a fresh run ID from the bgfx root.

```sh
python3 -B tests/pbr/m1/run_orientation_macos.py t09-local --hdr
```

The T03 through T06 archived prerequisites are the same as for T08.
The historical reader rechecks the T03 archive, build recipe, six frozen
library inputs, headers and linked binaries against its revision-1 record.
Revision 1 uses the original fork base
`c86043ec8d573a93355e5d087beafe0088db30ee` even on a later checkout.
The reader still checks live ancestry, dependencies, tools and core
headers. It never mixes the old binary with a current PBR header.
New development packages use the current fork commit. For those
packages use the integrated replay below.

The T08 mixed case adds view 23 for three half-float samples above the
panel. The two strip depths reverse the ramp. View 25 copies the resolved
RGBA16F scene to a distinct full-mip staging texture before presentation.
Four outstanding destinations keep separate storage. The host polls
the IDs returned by `bgfx::read` using its own frame calls. It checks the
profiler's blit order, the pixels under the overlay and the original
orientation and occlusion cases. [The reader](hdr_cases.py) checks nine
interior locations per patch. It rejects missing data, clamping, an early
read and mismatched display bytes. Unit exposure and a single sRGB
conversion give 109, 188 and 231 within one byte.

Keep `evidence/M1/hdr-readback.csv`, `frame-trace.json`, the PNGs and
the matching `.rgba16f.z` files. To recover a raw linear capture,
use `zlib.decompress` and read little-endian binary16 RGBA in row order,
top to bottom, with eight bytes per pixel and no row padding.

### M1-T10 · Example 57 and lifetime checks on Apple Silicon

Use a fresh evidence ID. Run from the fork root with matching pinned dependencies,
a working native display, Apple Clang, GENie and the verified M0 Metal
shader compiler. The sample builds from public headers and a normally
linked static package. It stages only the executable, manifest and three
compiled shader entries in a temporary directory outside the workspace.

Use `Release` for the optimized run or `Debug` for iteration. Run the
builder each time. It verifies and reuses the selected package and only
rebuilds on changed inputs. Choose a new evidence ID (`frame-life` below)
for each measurement. Stop if verification fails.

```sh
package=Release
python3 -B tests/pbr/common/dev_macos.py "$package"
python3 -B tests/pbr/m1/run_lifecycle_macos.py frame-life --package "$package"
python3 -B tests/pbr/m1/run_lifecycle_macos.py frame-life --demo
```

Space pauses rotation, D changes the depth of the conventional object,
R resets the angle and Q or Escape exits. Resize or minimize the window
through AppKit. Keep a normal desktop Space open with the Dock available.
An app in full-screen mode can disable AppKit minimization. The automated
run requires a matching completion notification and window state for each
transition, including visibility in the active Space on restoration. It
does 100 cycles. A smaller `--cycles`
value is diagnostic only. Each cycle measures 2560 × 1440 at 2×, 1280 × 720
at 1×, a real minimized window with no drawable, then 3440 × 1440 at 2×.
The test changes the Metal drawable scale on a single Retina screen.
It does not establish a physical change of monitor. Each cycle also
checks incomplete uploads, stale, duplicate and foreign references, bad
programs, replacement failure, restoration, borrowing and release.
Inspect `native.json`, `lifecycle.csv`, `lifecycle.json` and the first
and last PNG files in the run's `evidence/M1` directory.

For a standalone API lifetime test with instrumented calls, use a fresh
temporary output directory. Add `-fsanitize=address,undefined` to test
the same exercise with sanitizers.

```sh
d="$(mktemp -d)"
xcrun clang++ -std=c++20 -Wall -Wextra -Werror -pedantic -fno-rtti -fno-exceptions \
  -DBGFX_CONFIG_PBR=1 -DBGFX_PBR_MOCK_DEVICE=1 -Iinclude -x objective-c++ tests/pbr/m1/context.cpp src/pbr.cpp -o "$d/context"
"$d/context"
```

### M1-T11 · Inactive feature comparison

Use a fresh ID and the verified private M0 Mac baseline. The `mac01`
workspace supplies the original static and shared binaries, shaderc,
consumer, CMake wrapper archive and staged wrapper. The `mac02` capture
folder supplies the reference TGAs, logs and native device probe. Preserve
the input hashes and failed runs. `--inactive` selects just the three M0
applications in both feature states. The ordinary T02 build still checks
all 57 stock applications when disabled.

```sh
python3 -B tests/pbr/m1/build_macos.py frame-inactive --jobs 6 --inactive
python3 -B tests/pbr/m1/check_macos.py frame-inactive --stock .build/m0/mac01
python3 -B tests/pbr/m1/inactive_abi.py frame-inactive
python3 -B tests/pbr/m1/inactive_cmake.py frame-inactive
python3 -B tests/pbr/m1/inactive_consumer_macos.py frame-inactive
python3 -B tests/pbr/m1/inactive_examples_macos.py frame-inactive
python3 -B tests/pbr/m1/inactive_examples_macos.py frame-inactive --stock
python3 -B tests/pbr/m1/compatibility.py frame-inactive
```

In `--inactive` runs the checker keeps objects for LLDB. Only a successful
`compatibility.py` run releases the generated objects and dependency files.
It keeps all sample binaries and sources for offline verification.

The example runner uses Xcode LLDB and system Python to select Metal and
turn off fallback at the public initialization call in each launched app.
The samples keep their original files and on-disk binaries. The debugger
checks the field layout, compiled list, effective request, Metal adapter
and shutdown. The C99 example needs permission to post events to its own
launched process for its stock capture and exit hotkeys. No other app is
targeted. Leave the session on its active Retina display. Inspect
`examples/pairs.json` for changes to the live GPU memory digit. The viewer
and the instrumented consumer retain separate raw logs. Cache lock warnings
under LLDB and Debug Metal reference count diagnostics are recorded.
Check the actual render and every other UI pixel against stock. No timing
or long-run benchmark is included.

### M1-T12 · Replaying the diagnostic

After a successful T10 run, launch the same staged executable from a new
directory. The optional T09 archive adds an exact full-mip and PNG
comparison to the analytical tests on the original host.

```sh
python3 -B tests/pbr/m1/run_replay_macos.py frame-replay --lifecycle frame-life
```

To compare with the accepted T09 archive on this Mac, add
`--t09 .build/m1/t09-mac01/M1-T09-mac01.zip --t09-sha256 159236962e1c74c1251f9e10600df51e333ef851da4b852f2f3084f15f9aa663`.
The input file `request.json` records 14 poses. Use the same right-handed
camera, 90° vertical FoV, near 1, far 10, exposure 1, single sample, no
jitter and no animation during each capture. At each of 2560 × 1440 and
3440 × 1440, run the following sequence.

1. Use the fixed mesh and atlas in `orientation_macos.inl`. Draw the strip
   at distance 3, then at 9. For each distance submit the scene first,
   then repeat with the application strip first. View 20 or 21 clears
   once, the second loads the shared depth and color. Draw patches in 23,
   blit in 25, present in 30, draw the cross in 40 and the corner in 50.
   Check all four display corners, the 360-pixel disk, culling, clip and
   overlap probes. Both orders must agree. The patch order reverses with
   the depth change. Sample all 27 HDR points per frame after completion,
   within max(0.001, 0.002 × reference). Expect 109, 188 and 231 in 8-bit
   display channels within one code value.
2. With the strip behind, reflect X and flip winding. Move the overlay to
   the opposite side so it leaves the complete measurement disk visible.
   Restore X, then display +90° and −90° rotations at the interactive
   0.625 scale. Verify all four rotated labels, disk and arrow independently.
3. In a fresh external directory verify all three staged shader entries
   and repeat the pack rejection controls. Retain the shader inputs and
   tool hashes, adapter, execution order, read completion IDs, full linear
   mips, PNGs, log and the measurement record in `evidence/M1/replay.json`.
   Check every native result separately from the 100-cycle sequence.

On Linux use an actual Vulkan device and `spirv`, on Windows Direct3D 12
and DXIL `s_6_0`, and on Intel Mac the native x86-64 Metal toolchain.
After the host's M0 gates, port the native window and adapter checks,
retain all cases and dimensions in `replay_cases.py`, select the backend
with fallback disabled and apply that device's depth and origin flags.
Use the native resize, display scale, zero-drawable and restore events.
These are instructions for pending native runs. The current driver
executes only on Apple Silicon. M6 and installed M7 remain separate.
