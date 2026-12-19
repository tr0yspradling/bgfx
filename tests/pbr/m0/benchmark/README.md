# M0 fixed draw stress

This is the pristine workload for M0-T09 and the future PERF-04 comparison.
It cannot qualify the later release scene. Retain the upstream authorship and
license in the disposable source tree. The measurement code is original.

## Reproduce

1. From the verified pin, export clean Git archives into
   `<run>/stress/{bgfx,bx,bimg}`. Use the M0 harness to check the tuple and
   record the compiler, configuration, library hashes and link maps. Its
   Windows `stress` build already performs the next two steps.
2. Run `python prepare.py <run>/stress/bgfx` from this directory **once**.
   The guard rejects live Git checkouts, altered inputs, hard links and
   previously instrumented trees. Keep `<run>/stress/instrumentation.json`.
3. Generate individual examples with the pinned GENie `--with-examples` and
   build `example-17-drawstress` in x64 Release. Only the disposable example
   source changes. Its shaders, geometry, workers, submission loop and bgfx
   implementation stay at the reviewed pin.
4. Close competing workloads. Record thermal, power, display and cache
   conditions with the M0 host evidence. Each run opens the sample window
   at native size. Leave that window visible and undisturbed. The Windows
   test changes only its own window style and dimensions.
5. Run these commands from this directory with fresh output paths. The
   example below uses the Windows reference PCI IDs. For native Linux X11,
   use `python3`, the Linux executable and the actual hardware PCI IDs.
   Software adapters and WSL cannot qualify a native run.

```text
python -B test_benchmark.py
python -B run.py --exe <release-executable> --out <smoke> --vendor 0x10de --device 0x2684 --smoke
python -B run.py --exe <release-executable> --out <baseline> --vendor 0x10de --device 0x2684
python -B run.py --exe <release-executable> --out <stability> --vendor 0x10de --device 0x2684 --soak-minutes 30
```

Outside `stress/`, also pass `--instrumentation <path-to-instrumentation.json>`.
The smoke run has 32 warmup and 60 observed frames per width. The baseline
uses five independent processes at each width, alternating 2560 and 3440,
then one paced process per width. Each process warms 300 frames, measures
3,000 and continues for 32 frames to collect delayed counters. Paced runs
request vsync and use 60 Hz host deadlines. The separate 3440 × 1440 soak
observes counters every frame and retains roughly one row per second.
It tests sustained drawing. Resource churn and leak qualification are separate.

## What to inspect

The original 40³ rotating cubes produce 64,000 indexed submissions and
768,000 triangles per frame, plus the example's view touch. The touch can
appear in the draw count. Three worker encoders use the same fixed 1/60 s
simulation step. The 60° vertical field of view stays fixed. Adjustment, UI,
debug overlays, image readbacks and texture binds are off. The original
1,024 small textures are still created. Before and after each run the test
checks backend, PCI IDs, native client and backbuffer sizes. Driver and
filesystem caches persist across process launches.

- `plan.json` records inputs, host, hashes and expected settings. Keep the
  per-run invocation, exit, log, device and raw CSV. A failure leaves its
  earlier artifacts intact. Give every retry a new output directory.
- `timings.csv` contains measured frames. `frame_ms` is the monotonic
  interval between consecutive returns from `bgfx::frame()`, including
  any deliberate pacing. Physical scanout and compositor drops require
  independent presentation tracing. `missed_60hz_intervals` counts API
  intervals over 1/60 s. It does not count skipped display refreshes.
- `api_work_ms` covers event handling and preparation through the last
  worker's submission, including the dispatch span. `frame_call_ms` overlaps
  worker execution. The render thread and both waits have their own spans.
  Do not sum overlapping times. The CPU budgets are shown separately for
  API work and backend submission.
- The pinned multithreaded frame swap exposes render counters for frame
  F−2 just before submitting F. GPU timestamps join by `Stats::gpuFrameNum`
  with the GPU clock frequency. The public query result can repeat an ID or
  skip one as completed results drain. Duplicate timestamps count once.
  Gaps stay blank and require investigation. A partial GPU distribution
  never passes the GPU limit or enters the cross-run GPU range.
- `summary.json` contains elapsed-time throughput, nearest-rank median,
  p95, p99 and maximum, misses, missing GPU IDs, peak process RSS,
  resource ranges and cross-run spread. Device memory is bgfx's reported
  usage. A negative unavailable sentinel is excluded. Startup spans begin
  in the example's initialization function and end at device init or the
  first workload frame return. They exclude OS launch and window creation.
  A successful process exit establishes capture completion. Evaluate
  provisional thresholds and evidence gaps independently.
