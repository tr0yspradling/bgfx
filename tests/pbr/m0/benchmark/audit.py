"""Cross-check raw sample clocks against the exported M0 per-frame CSV and summaries."""
import csv
import json
import math
from pathlib import Path
import sys

from prepare import digest
from run import RESOURCES, check, save


def bounds(observed, count, percentile):
    """Possible nearest ranks if every gap is below, or above, all observed values."""
    check(0 <= len(observed) <= count and count and 0 < percentile <= 100, "invalid rank inputs")
    values = sorted(observed)
    rank = math.ceil(count * percentile / 100)
    low = rank - (count - len(values))
    return [values[low - 1] if low > 0 else None, values[rank - 1] if rank <= len(values) else None]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def audit_row(root, row, exported, full):
    folder = root / row["run"]
    meta = read(folder / "device.json")
    trace = folder / "observations.csv"
    check(digest(trace) == row["raw_sha256"] and digest(folder / "device.json") == row["device_sha256"],
          "modified evidence")
    check(read(folder / "exit.json")["exit_code"] == 0, "process did not exit successfully")
    check(read(folder / "summary.json") == row, "summary drift")
    check(row["width"] == meta["width"] and meta["height"] == 1440, "wrong resolution")
    warm, count = meta["warmup"], meta["samples"]
    check(not full or (warm >= 300 and count >= 3000), "too few frames")
    with trace.open(newline="") as f:
        raw = [{k: int(v) for k, v in x.items()} for x in csv.DictReader(f)]
    check(len(raw) == warm + count + meta["drain"] and len(exported) == count, "incomplete trace")
    queries = {}
    skips = set()
    previous = None
    for sample in raw:
        if sample["gpu_end"] <= sample["gpu_begin"] or sample["gpu_hz"] <= 0:
            continue
        key = sample["gpu_id"]
        if previous is not None and key > previous + 1:
            skips.update(range(max(previous + 1, raw[warm]["frame"]), min(key, raw[warm + count - 1]["frame"] + 1)))
        previous = key
        queries[key] = (sample["gpu_end"] - sample["gpu_begin"]) / sample["gpu_hz"] * 1000
    intervals, gpu, gaps = [], [], []
    for i, saved in enumerate(exported, warm):
        app, render = raw[i], raw[i + 2]
        fid = app["frame"]
        check(fid == int(saved["frame_id"]) == meta["first_id"] + i and int(saved["step"]) == i,
              "exported frame ID changed")
        check(int(saved["width"]) == meta["width"] and int(saved["height"]) == 1440
              and saved["paced"] == str(row["paced"]), "mismatched CSV labels")
        hz = meta["frequency"]
        if hz == render["cpu_hz"]:
            # F's backend submission follows the last worker and precedes the return of F+1.
            check(app["submitted"] <= render["render_begin"] < render["render_end"] <= raw[i+1]["boundary"],
                  f"unexpected clock ordering for {fid}")
        interval = (app["boundary"] - raw[i-1]["boundary"]) / hz * 1000
        intervals.append(interval)
        check(math.isclose(interval, float(saved["frame_ms"])), "incorrect wall interval")
        check(math.isclose((render["render_end"] - render["render_begin"]) * 1000 / render["cpu_hz"],
                           float(saved["render_ms"])), "incorrect render interval")
        check(all(int(saved[k]) == app[k] for k in RESOURCES), "incorrect live count")
        check(64000 <= int(saved["draws"]) <= 64001 and int(saved["triangles"]) == 768000, "workload drift")
        if fid in queries:
            check(math.isclose(queries[fid], float(saved["gpu_ms"])), "incorrect GPU interval")
            gpu.append(queries[fid])
        else:
            check(saved["gpu_ms"] == "", "timing invented for absent GPU result")
            gaps.append(fid)
    check(gaps == row["gpu_missing_frame_ids"], "wrong GPU gap list")
    if gaps:
        check(row["within_provisional_limits"]["gpu_ms"] is None, "partial GPU series was scored")
    check(math.isclose(row["fps"], 1000 * count / math.fsum(intervals)), "wrong throughput")
    check(sum(x > 1000 / 60 for x in intervals) == row["missed_60hz_intervals"], "wrong interval count")
    for metric, samples in (("frame_ms", intervals), ("gpu_ms", gpu)):
        if samples:
            for p in (50, 95, 99):
                check(math.isclose(row["metrics"][metric][f"p{p}"], bounds(samples, len(samples), p)[0]),
                      "wrong nearest-rank percentile")
    return {"frames": count, "gpu_samples": len(gpu), "missing": len(gaps),
            "missing_inside_id_jumps": len(skips.intersection(gaps)),
            "gpu_ms_rank_bounds": {f"p{p}": bounds(gpu, count, p) for p in (50, 95, 99)},
            "warmup_gpu_bytes_peak": max((r["gpu_bytes"] for r in raw[:warm] if r["gpu_bytes"] >= 0), default=None)}


def audit(root):
    plan, summary = read(root / "plan.json"), read(root / "summary.json")
    check(plan["mode"] == summary["mode"] in ("smoke", "baseline"), "expected smoke or baseline")
    full = plan["mode"] == "baseline"
    expected = [(w, False) for _ in range(5 if full else 1) for w in (2560, 3440)]
    if full:
        expected += [(2560, True), (3440, True)]
    check(expected == [(r["width"], r["paced"]) for r in summary["runs"]], "wrong paired-run order")
    grouped = {}
    with (root / "timings.csv").open(newline="") as f:
        for line in csv.DictReader(f):
            grouped.setdefault(line["run"], []).append(line)
    check(list(grouped) == [r["run"] for r in summary["runs"]], "CSV run mismatch")
    report = {}
    for row in summary["runs"]:
        device = read(root / row["run"] / "device.json")
        check(all(device[k] == value for k, value in plan["expected"].items()), "unexpected device or options")
        report[row["run"]] = audit_row(root, row, grouped[row["run"]], full)
    return {"timings_sha256": digest(root / "timings.csv"), "runs": report}


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    result = audit(directory)
    save(directory / "audit.json", result)
    print("Verified", sum(row["frames"] for row in result["runs"].values()), "frames against raw observations")
