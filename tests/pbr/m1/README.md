# M1-T01 · Integration contract

Run the CPU checks from the fork root on macOS arm64 with Xcode and Python
3.10 or later. Choose a fresh run ID each time.

```sh
python3 -B tests/pbr/m1/run.py contract-01
```

The runner compiles [contract.cpp](contract.cpp) as C++20 with exceptions
and RTTI disabled. It runs Debug and Release with `BGFX_CONFIG_PBR` set to
0 and 1. This define selects the fixture configuration only. The test uses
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

M1-T02 owns the public header and guarded compilation unit. It must keep
disabled library builds free of PBR definitions. The disabled CPU fixture
requires no exported stub. Later tasks must supply real initialization and
registration state, verify the selected adapter and validate live targets
before allowing work. These tests cover only the M1-T01 part of FRAME-01.
