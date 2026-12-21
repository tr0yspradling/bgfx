"""Isolate storage error on hypothetical first rows without baking replacement tables."""
import csv
import io
import itertools
import struct

from experiment import PBR, build, finite, require, run_command, sha256

FLOORS = (.04, .06, .08)
VIEWS = (1e-5, .001, .01, 1., -1.)  # -1 denotes the cosine-weighted mean.
STEPS = (128, 256, 512)
FORMATS = {"CPU64": "d", "RGBA32F": "f", "RGBA16F": "e"}
ABS_BUDGET = 1e-6
REL_BUDGET = .02
LOSS_BUDGET = .001


def rounded(code, value):
    return struct.unpack("<"+code, struct.pack("<"+code, value))[0]


def deficit(pair):
    a, b = map(finite, pair)
    require(a >= 0 and b >= 0 and 0 < a+b < 1, "nonphysical floor integral")
    return 1-(a+b)


def compare(fmt, pair):
    exact = deficit(pair)
    a, b = (rounded(FORMATS[fmt], x) for x in pair)
    # Both texture formats feed a float32 sum. Retain its signed loss even
    # for impossible negative values to distinguish collapse from overshoot.
    loss = 1-rounded("d" if fmt == "CPU64" else "f", a+b)
    error = abs(loss-exact)/exact
    return dict(format=fmt, stored_a=a, stored_b=b, storage_loss=1-(a+b),
                evaluated_loss=loss, reference_loss=exact,
                max_channel_error=max(abs(a-pair[0]), abs(b-pair[1])),
                relative_loss_error=error, safe=loss > 0 and error <= REL_BUDGET)


def converged(values):
    require(len(values) == 3, "missing refinement")
    losses = list(map(deficit, values))
    # Last doubling tests both the channels and their small residual. The
    # latter gets 1/20 of the storage error budget to resolve smooth rows.
    change = max(abs(a-b) for a, b in zip(values[-2], values[-1]))
    residual = abs(losses[-1]-losses[-2])/losses[-1]
    require(change <= ABS_BUDGET and residual <= LOSS_BUDGET, "unresolved floor")
    return dict(channel_delta=change, relative_loss_delta=residual)


def summarize(samples):
    require(set(samples) == set(itertools.product(FLOORS, VIEWS, STEPS)), "incomplete floor grid")
    rows = []
    for floor, view in itertools.product(FLOORS, VIEWS):
        values = [samples[floor, view, n] for n in STEPS]
        delta = converged(values)
        for fmt in FORMATS:
            rows.append(dict(floor=floor, view="mean" if view == -1 else view,
                             **delta, **compare(fmt, values[-1])))
    return rows


def check(dest, report):
    binary = build(dest, report, "floor-integrate", [PBR/"reference/floor.cpp"])
    output = run_command(dest, report, "floor-measure", [binary])
    integrals = dest/"floor-integrals.csv"
    with integrals.open("x") as stream:
        stream.write(output)
    samples = {}
    for line in csv.DictReader(io.StringIO(output)):
        key = float(line["floor"]), float(line["view"]), int(line["n"])
        require(key not in samples, "duplicate floor sample")
        samples[key] = float(line["A"]), float(line["B"])
    rows = summarize(samples)
    table = dest/"floor-precision.csv"
    with table.open("x", newline="") as stream:
        writer = csv.DictWriter(stream, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    summary = report["floor_precision"] = dict(
        method="Cartesian GGX slope strips, 16-point Gauss panels on both axes, n/2 views for mean",
        seeds=dict(strips=913, views=327), n=STEPS, mean_view=-1,
        scope="CPU quadrature and ideal channel rounding with FP32 texture sums",
        files={p.name: sha256(p) for p in (integrals, table)},
        final_channel_delta_limit=ABS_BUDGET, final_relative_loss_delta_limit=LOSS_BUDGET,
        relative_loss_error_limit=REL_BUDGET,
        max_channel_delta=max(row["channel_delta"] for row in rows),
        max_relative_loss_delta=max(row["relative_loss_delta"] for row in rows),
        results=[])
    for floor, fmt in itertools.product(FLOORS, FORMATS):
        group = [row for row in rows if row["floor"] == floor and row["format"] == fmt]
        summary["results"].append(dict(
            floor=floor, format=fmt, mean_loss=group[-1]["evaluated_loss"],
            normal_loss=group[-2]["evaluated_loss"],
            worst_relative_loss_error=max(row["relative_loss_error"] for row in group),
            unsafe_views=[row["view"] for row in group if not row["safe"]]))
    for result in summary["results"]:
        if result["format"] == "RGBA16F":
            require("mean" in result["unsafe_views"], "half-float negative control did not fail")
        else:
            require(not result["unsafe_views"], "lost energy precision")
