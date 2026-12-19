"""Unit checks for the M0 source guard, frame matching and evidence gates."""
import csv
import json
from pathlib import Path
import tempfile
import unittest

import prepare
import run
import audit


def trace():
    meta = {"first_id": 100, "last_id": 110, "warmup": 4, "samples": 3, "drain": 4,
            "frequency": 1000, "width": 2560, "height": 1440, "init_ticks": 20,
            "first_frame_ticks": 24, "peak_rss_bytes": 100, "renderer": "Direct3D 12"}
    rows = []
    for i in range(11):
        t = i * 10 + (30 if i >= 6 else 0)
        rows.append({
            "step": i, "frame": 100 + i, "begin": t, "dispatch": t + 1,
            "submitted": t + 3, "before_frame": t + 2, "boundary": t + 5,
            "cpu_hz": 2000, "render_begin": 100, "render_end": 100 + 2 * i,
            "wait_render": 1, "wait_submit": 3, "gpu_hz": 4000,
            "gpu_id": 100 + i - 3, "gpu_begin": 1000, "gpu_end": 1000 + 4 * i,
            "gpu_bytes": -9223372036854775807, "width": 2560, "height": 1440,
            "draws": 64001, "triangles": 768000, **dict.fromkeys(run.RESOURCES, 8),
        })
    return meta, rows


class TimingTests(unittest.TestCase):
    def test_delayed_gpu_and_separate_timer_frequencies(self):
        frames, result = run.aggregate(*trace())
        self.assertEqual([f["frame_id"] for f in frames], [104, 105, 106])
        self.assertEqual([f["gpu_ms"] for f in frames], [7, 8, 9])
        self.assertEqual([f["render_ms"] for f in frames], [6, 7, 8])
        self.assertEqual([f["frame_ms"] for f in frames], [10, 10, 40])
        self.assertEqual(result["fps"], 50)
        self.assertEqual(result["missed_60hz_intervals"], 1)
        self.assertEqual(result["metrics"]["frame_ms"]["p99"], 40)
        self.assertEqual(result["metrics"]["frame_ms"]["p50"], 10)
        self.assertIsNone(result["metrics"]["gpu_bytes"])

    def test_nearest_rank(self):
        self.assertEqual(run.distribution(range(1, 101)),
                         {"n": 100, "max": 100, "p50": 50, "p95": 95, "p99": 99})
        self.assertEqual(run.distribution(range(1, 102))["p95"], 96)

    def test_missing_samples_bound_ranks_but_never_invent_timings(self):
        self.assertEqual(audit.bounds([1, 2, 3, 4], 4, 50), [2, 2])
        self.assertEqual(audit.bounds([1, 2, 3, 4], 5, 50), [2, 3])
        self.assertEqual(audit.bounds([1, 2, 3, 4], 5, 99), [4, None])
        self.assertEqual(audit.bounds([], 5, 95), [None, None])
        with self.assertRaises(ValueError):
            audit.bounds([1, 2, 3], 2, 95)

    def test_live_handles_are_sampled_on_the_api_frame(self):
        meta, rows = trace()
        for row in rows:
            row["programs"] = row["step"]
            row["gpu_bytes"] = row["step"] * 10
        frames, result = run.aggregate(meta, rows)
        self.assertEqual([row["programs"] for row in frames], [4, 5, 6])
        self.assertEqual(result["resource_ranges"]["programs"], [4, 6])
        self.assertEqual([row["gpu_bytes"] for row in frames], [60, 70, 80])

    def test_repeated_observation_is_not_a_new_gpu_sample(self):
        meta, rows = trace()
        for k in ("gpu_id", "gpu_end"):
            rows[8][k] = rows[7][k]
        frames, summary = run.aggregate(meta, rows)
        self.assertEqual(summary["gpu_missing_frame_ids"], [105])
        self.assertEqual(summary["metrics"]["gpu_ms"]["n"], 2)
        self.assertIsNone(frames[1]["gpu_ms"])
        self.assertIsNone(summary["within_provisional_limits"]["gpu_ms"])
        rows[8]["gpu_end"] += 1
        with self.assertRaisesRegex(ValueError, "conflicting GPU"):
            run.aggregate(meta, rows)

    def test_missing_queries_and_short_or_discontinuous_runs(self):
        meta, rows = trace()
        for row in rows:
            row["gpu_hz"] = 0
        _, summary = run.aggregate(meta, rows)
        self.assertIsNone(summary["metrics"]["gpu_ms"])
        with self.assertRaisesRegex(ValueError, "trace length"):
            run.aggregate(meta, rows[:-1])
        rows[4]["step"] += 1
        with self.assertRaisesRegex(ValueError, "non-consecutive"):
            run.aggregate(meta, rows)

    def test_trace_rejects_substituted_backend_size_or_workload(self):
        meta, rows = trace()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "device.json").write_text(json.dumps(meta))
            with self.assertRaisesRegex(ValueError, "renderer"):
                run.read_trace(folder, {"renderer": "Vulkan"})
            for key, value, reason in [("width", 1280, "resolution"), ("frame", 80, "ID"),
                                       ("draws", 63999, "missing draw"), ("triangles", 767988, "missing draw")]:
                with self.subTest(key=key):
                    with (folder / "observations.csv").open("w", newline="") as file:
                        writer = csv.DictWriter(file, fieldnames=rows[0])
                        writer.writeheader()
                        writer.writerows(rows[:4] + [{**rows[4], key: value}] + rows[5:])
                    with self.assertRaisesRegex(ValueError, reason):
                        run.read_trace(folder, {})

    def test_soak_requires_full_duration(self):
        meta, rows = trace()
        meta.update(soak_seconds=1800, soak_ticks=1799999)
        with self.assertRaisesRegex(ValueError, "early"):
            run.summarize_soak(meta, rows[4:])
        meta["soak_ticks"] += 1
        self.assertEqual(run.summarize_soak(meta, rows[4:])["seconds"], 1800)

    def test_preparation_rejects_unrelated_or_modified_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, "isolated"):
                prepare.prepare(root)
            fake = root / "stress/bgfx"
            target = fake / prepare.FIXTURE / "drawstress.cpp"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"changed fixture")
            with self.assertRaisesRegex(ValueError, "unexpected bytes"):
                prepare.prepare(fake)
            self.assertEqual(target.read_bytes(), b"changed fixture")
            self.assertEqual(list(target.parent.iterdir()), [target])


if __name__ == "__main__":
    unittest.main()
