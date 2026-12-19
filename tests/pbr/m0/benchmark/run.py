"""Launch the isolated Release benchmark and retain raw observations under a fresh run ID."""
import argparse
import csv
import datetime
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import time

from prepare import INPUTS, PIN, digest

DRAWABLES = (2560, 3440)
METRICS = ("frame_ms", "prepare_ms", "submit_ms", "api_work_ms", "frame_call_ms", "render_ms",
           "wait_render_ms", "wait_submit_ms", "gpu_ms")
RESOURCES = ("programs", "textures", "shaders", "vertex_buffers", "index_buffers",
             "uniforms", "framebuffers", "layouts")
BUDGETS = {"frame_ms": (16.0, 16.67), "gpu_ms": (12.0, 15.0), "render_ms": (4.0, 5.5),
           "api_work_ms": (4.0, 5.5)}


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, allow_nan=False)
        stream.write("\n")


def distribution(values):
    ordered = sorted(x for x in values if x is not None)
    if not ordered:
        return None
    return {"n": len(ordered), "max": ordered[-1], **{
        f"p{p}": ordered[(p * len(ordered) + 99) // 100 - 1] for p in (50, 95, 99)
    }}


def read_trace(folder, expected):
    meta = json.loads((folder / "device.json").read_text(encoding="utf-8"))
    for name, value in expected.items():
        check(meta[name] == value, f"{folder.name}: unexpected {name} {meta[name]}")
    check(meta["frequency"] > 0 and 0 < meta["init_ticks"] <= meta["first_frame_ticks"],
          "invalid startup timing")
    with (folder / "observations.csv").open(newline="", encoding="ascii") as stream:
        rows = [{k: int(v) for k, v in row.items()} for row in csv.DictReader(stream)]
    check(rows and rows[-1]["frame"] == meta["last_id"], "missing final frame")
    for row in rows:
        check((row["width"], row["height"]) == (meta["width"], meta["height"]),
              "rendered at the wrong resolution")
        check(row["frame"] == meta["first_id"] + row["step"], "frame ID mismatch")
        check(row["begin"] <= row["dispatch"] <= row["submitted"] <= row["boundary"]
              and row["dispatch"] <= row["before_frame"] <= row["boundary"],
              "timing markers out of order")
        if row["step"] >= meta["warmup"]:
            check(row["triangles"] == 768000 and row["draws"] in (64000, 64001),
                  "missing draw or unexpected extra submissions")
    return meta, rows


def aggregate(meta, rows):
    """Join CPU/render statistics and asynchronous GPU queries to submitted frame IDs."""
    warm, count, hz = meta["warmup"], meta["samples"], meta["frequency"]
    check(len(rows) == warm + count + meta["drain"] and meta["drain"] >= 2,
          "unexpected trace length")
    gpu = {}
    repeated = 0
    for index, row in enumerate(rows):
        check(row["step"] == index, "non-consecutive sample index")
        check(index == 0 or rows[index - 1]["boundary"] < row["boundary"], "invalid interval")
        key = row["gpu_id"]
        if row["gpu_hz"] > 0 and row["gpu_end"] > row["gpu_begin"]:
            result = row["gpu_begin"], row["gpu_end"], row["gpu_hz"]
            if key in gpu:
                check(gpu[key] == result, "conflicting GPU timestamps for one ID")
                repeated += 1
            gpu[key] = result

    timed, missing = [], []
    for i in range(warm, warm + count):
        app = rows[i]
        # In this multithreaded pin getStats() before frame F reports render
        # counters from F-2. GPU queries have their own explicit frame numbers.
        stat = rows[i + 2]
        frame = app["frame"]
        check(stat["frame"] == frame + 2 and stat["cpu_hz"] > 0
              and stat["render_end"] > stat["render_begin"]
              and min(stat["wait_render"], stat["wait_submit"]) >= 0,
              "invalid render counters or frame ID")
        gpu_ms = None
        if frame in gpu:
            begin, end, frequency = gpu[frame]
            gpu_ms = (end - begin) * 1000 / frequency
        else:
            missing.append(frame)
        cpu = 1000 / stat["cpu_hz"]
        timed.append({
            "frame_id": frame, "step": i,
            "frame_ms": (app["boundary"] - rows[i - 1]["boundary"]) * 1000 / hz,
            "prepare_ms": (app["dispatch"] - app["begin"]) * 1000 / hz,
            "submit_ms": (app["submitted"] - app["dispatch"]) * 1000 / hz,
            "api_work_ms": (app["submitted"] - app["begin"]) * 1000 / hz,
            "frame_call_ms": (app["boundary"] - app["before_frame"]) * 1000 / hz,
            "render_ms": (stat["render_end"] - stat["render_begin"]) * cpu,
            "wait_render_ms": stat["wait_render"] * cpu,
            "wait_submit_ms": stat["wait_submit"] * cpu,
            "gpu_ms": gpu_ms,
            "gpu_bytes": stat["gpu_bytes"] if stat["gpu_bytes"] >= 0 else None,
            "draws": stat["draws"], "triangles": stat["triangles"],
            # getStats() refreshes handle counts from the live pools on each call.
            **{k: app[k] for k in RESOURCES},
        })

    elapsed = (rows[warm + count - 1]["boundary"] - rows[warm - 1]["boundary"]) / hz
    metrics = {k: distribution(row[k] for row in timed) for k in (*METRICS, "gpu_bytes")}
    budget = {"fps": count / elapsed >= 60.0}
    for key, (p95, p99) in BUDGETS.items():
        value = metrics[key]
        budget[key] = (value["p95"] <= p95 and value["p99"] <= p99
                       if value and value["n"] == count else None)
    return timed, {
        "seconds": elapsed, "fps": count / elapsed,
        "missed_60hz_intervals": sum(row["frame_ms"] > 1000 / 60 for row in timed),
        "gpu_coverage": (count - len(missing)) / count,
        "gpu_missing_frame_ids": missing, "gpu_repeated_observations_in_trace": repeated,
        "init_ms": meta["init_ticks"] * 1000 / hz,
        "first_frame_ms": meta["first_frame_ticks"] * 1000 / hz,
        "peak_rss_bytes": meta["peak_rss_bytes"], "metrics": metrics,
        "within_provisional_limits": budget,
        "resource_ranges": ranges(timed),
    }


def ranges(rows):
    return {key: [min(r[key] for r in rows), max(r[key] for r in rows)]
            for key in ("draws", "triangles", *RESOURCES)}


def summarize_soak(meta, rows):
    elapsed = meta["soak_ticks"] / meta["frequency"]
    check(elapsed >= meta["soak_seconds"] and rows[0]["step"] == meta["warmup"],
          "soak exited early")
    check(all(a["step"] < b["step"] and a["boundary"] < b["boundary"]
              for a, b in zip(rows, rows[1:])), "non-monotonic soak trace")
    memory = [r["gpu_bytes"] for r in rows if r["gpu_bytes"] >= 0]
    return {"seconds": elapsed, "frames": rows[-1]["step"] - rows[0]["step"] + 1,
            "retained_observations": len(rows), "resource_ranges": ranges(rows),
            "peak_rss_bytes": meta["peak_rss_bytes"],
            "gpu_bytes_first_last_peak": [memory[0], memory[-1], max(memory)] if memory else None}


def host(vendor, device):
    result = {"os": platform.platform(), "cpu": platform.processor(), "python": platform.python_version()}
    if os.name == "nt":
        # Do not persist the machine-specific suffix of the adapter instance ID.
        cmd = ("Get-CimInstance Win32_VideoController | Where-Object { $_.PNPDeviceID -like "
               f"'PCI\\VEN_{vendor:04X}&DEV_{device:04X}*' }} | "
               "Select-Object Name,DriverVersion,CurrentHorizontalResolution,"
               "CurrentVerticalResolution,CurrentRefreshRate | ConvertTo-Json -Compress")
        raw = subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", cmd],
                                      creationflags=subprocess.CREATE_NO_WINDOW)
        check(raw.strip(), "requested PCI adapter not found in Windows inventory")
        result["adapter"] = json.loads(raw)
        load = subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Processor | Select-Object Name,LoadPercentage | ConvertTo-Json -Compress"],
            creationflags=subprocess.CREATE_NO_WINDOW)
        result["processor_snapshot"] = json.loads(load)
        result["power_policy"] = subprocess.check_output(
            ["powercfg.exe", "/getactivescheme"], creationflags=subprocess.CREATE_NO_WINDOW,
            text=True, errors="replace").strip()
    else:
        check(platform.system() == "Linux" and "microsoft" not in platform.release().lower(),
              "native Linux GPU required for this benchmark")
        for card in Path("/sys/class/drm").glob("card[0-9]*/device"):
            if all((card / k).is_file() and int((card / k).read_text(), 0) == value
                   for k, value in (("vendor", vendor), ("device", device))):
                result["adapter"] = {"vendor": vendor, "device": device,
                                     "driver": (card / "driver").resolve().name}
                break
        check("adapter" in result, "requested PCI adapter not found in Linux DRM inventory")
        result["load_average"] = os.getloadavg()
        policy = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
        result["power_policy"] = policy.read_text().strip() if policy.is_file() else None
    if vendor == 0x10DE and shutil.which("nvidia-smi"):
        query = ["nvidia-smi", "--query-gpu=name,pstate,clocks.current.graphics,clocks.current.memory,"
                 "temperature.gpu,power.draw,utilization.gpu", "--format=csv"]
        proc = subprocess.run(query, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        result["telemetry"] = {"exit": proc.returncode, "output": proc.stdout.splitlines()}
    return result


def spread(runs):
    out = {}
    for width in DRAWABLES:
        selected = [r for r in runs if not r["paced"] and r["width"] == width]
        if selected:
            out[width] = {}
            for key in ("fps", *BUDGETS):
                values = [r["fps"] if key == "fps" else r["metrics"][key]["p99"]
                          for r in selected if key != "gpu_ms" or r["gpu_coverage"] == 1]
                out[width][key if key == "fps" else key + "_p99"] = (
                    [min(values), max(values)] if values else None)
    return out


def launch(args):
    exe = args.exe.resolve(strict=True)
    check(exe.is_file(), "expected the Release drawstress executable")
    manifest = args.instrumentation or next(
        (p / "instrumentation.json" for p in exe.parents if p.name == "stress"), None)
    check(manifest is not None, "specify --instrumentation for a staged executable")
    provenance = json.loads(manifest.read_text(encoding="utf-8"))
    check(provenance["bgfx"] == PIN and provenance["input_sha256"] == INPUTS,
          "instrumented source does not match the pin")
    check(provenance["prepare_sha256"] == digest(Path(__file__).with_name("prepare.py")),
          "preparation script changed since build")
    check(provenance["instrumented_sha256"]["m0_timing.h"] ==
          digest(Path(__file__).with_name("m0_timing.h")), "measurement code changed since build")
    args.out.mkdir(parents=True, exist_ok=False)
    warm, count = (32, 60) if args.smoke else (300, 3000)
    seconds = args.soak_minutes * 60
    if seconds:
        plan = [(3440, False)]
    elif args.smoke:
        plan = [(width, False) for width in DRAWABLES]
    else:
        plan = [(width, False) for _ in range(5) for width in DRAWABLES]
        plan += [(width, True) for width in DRAWABLES]
    common = {"vendor": args.vendor, "device": args.device, "warmup": warm, "samples": count,
              "soak_seconds": seconds, "workers": 3, "height": 1440, "drain": 32,
              "renderer": "Direct3D 12" if os.name == "nt" else "Vulkan"}
    record = {"task": "M0-T09", "test": "PERF-04", "workload": "17-drawstress",
              "cubes": 64000, "simulation_hz": 60, "auto_adjust": False,
              "overlays": False, "readbacks": False, "fallback": False,
              "cache": "fresh process, existing driver and filesystem caches retained",
              "boundary": "monotonic bgfx::frame returns, physical scanout unmeasured",
              "limits": BUDGETS,
              "run_id": args.out.name, "mode": "soak" if seconds else "smoke" if args.smoke else "baseline",
              "exe": exe.name, "exe_sha256": digest(exe), "source": provenance,
              "runner_sha256": digest(Path(__file__)), "expected": common,
              "runs": plan, "host_before": host(args.vendor, args.device)}
    save(args.out / "plan.json", record)
    runs = []
    for index, (width, paced) in enumerate(plan, 1):
        name = f"{index:02d}-{width}-" + ("paced" if paced else "uncapped")
        folder = args.out / name
        folder.mkdir()
        argv = [exe.name, "--width", str(width), "--vendor", str(args.vendor),
                "--device", str(args.device), "--warmup", str(warm), "--samples", str(count),
                "--soak-seconds", str(seconds)] + (["--paced"] if paced else [])
        print(f"Starting {name}", flush=True)
        save(folder / "invocation.json", {"argv": argv, "utc": datetime.datetime.now(
            datetime.timezone.utc).isoformat()})
        start = time.monotonic()
        with (folder / "run.log").open("xb") as log:
            proc = subprocess.run([str(exe), *argv[1:]], cwd=folder, stdout=log,
                                  stderr=subprocess.STDOUT, timeout=seconds + 600)
        save(folder / "exit.json", {"exit_code": proc.returncode, "elapsed_s": time.monotonic() - start})
        check(proc.returncode == 0, f"{name} exited {proc.returncode}, see {folder / 'run.log'}")
        meta, rows = read_trace(folder, {**common, "width": width, "reset": 128 if paced else 0})
        if seconds:
            result = summarize_soak(meta, rows)
        else:
            timed, result = aggregate(meta, rows)
            with (args.out / "timings.csv").open("a", newline="", encoding="ascii") as stream:
                writer = csv.DictWriter(stream, fieldnames=["run", "width", "height", "paced", *timed[0]])
                if index == 1:
                    writer.writeheader()
                writer.writerows({"run": name, "width": width, "height": 1440,
                                  "paced": paced, **row} for row in timed)
            print(f"{name} {result['fps']:.2f} fps, {len(result['gpu_missing_frame_ids'])} GPU gaps", flush=True)
        result.update(run=name, width=width, paced=paced, device_sha256=digest(folder / "device.json"),
                      raw_sha256=digest(folder / "observations.csv"))
        save(folder / "summary.json", result)
        runs.append(result)
    after = host(args.vendor, args.device)
    check(all(record["host_before"][key] == after[key] for key in ("adapter", "power_policy"))
          and record["exe_sha256"] == digest(exe),
          "adapter, driver, display, power policy or executable changed during suite")
    save(args.out / "summary.json", {"mode": record["mode"], "host_after": after, "runs": runs,
                                  "uncapped_ranges": {} if seconds else spread(runs)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    parser.add_argument("--instrumentation", type=Path, help="manifest if executable was moved")
    for flag in ("vendor", "device"):
        parser.add_argument("--" + flag, type=lambda s: int(s, 0), required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--soak-minutes", type=int, default=0)
    options = parser.parse_args()
    check(0 <= options.soak_minutes <= 1440, "invalid soak duration")
    launch(options)
