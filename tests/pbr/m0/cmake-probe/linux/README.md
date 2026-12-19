# Offline Linux x86-64 source check

Use the same [reviewed source archive](../README.md) as the Windows check.
The Ubuntu 22.04 run reads the existing private CMake and SDK directories from
the Linux build lane. It uses the pinned Linux Ninja executable in bx and the
host GCC toolchain. No graphics device is opened. The X11 variant links the
ordinary desktop library with Wayland disabled.

Replay from the bgfx checkout in Ubuntu after staging those inputs. Pass the
archive, the Linux run's scratch pointer and an unused run name.

```sh
archive=.build/m0/cmake01/staging/bgfx.cmake-bde764cb5c705241fb9cb1bab22cc9e7327e61cb.tar.gz
python3 -B tests/pbr/m0/cmake-probe/linux.py "$archive" .build/m0/linux02/scratch.txt cmake03
```

Use Python with the `tarfile` data extraction filter, available on the checked
Ubuntu Python 3.10.12. The probe checks the three source pins and archive
digest, rejects the deliberately wrong bgfx path, and builds two Release
configurations with at most two compile jobs. On WSL mounts, Windows Git reads
the Windows checkouts to avoid rewriting or refreshing their indexes. Both
builds and both link checks run in Linux.

Find command logs and input records under
`.build/m0/<run>/evidence/M0/cmake/`. Inspect the compiler inputs, linker
maps, symbol counts and executable logs before claiming build coverage.
The C++ and C API check establishes CPU linkage. Native Linux Vulkan
presentation and performance require separate hardware evidence.
