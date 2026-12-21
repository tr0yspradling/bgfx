"""M1-T11. Join the M0 comparisons by actual linked binary and archive hashes."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys

from build_macos import BGFX, MODES, ROUTES, STOCK_EXAMPLES, release_scratch, sha256
from inactive_examples_macos import check_session
from renderer_macos import require


def rows_by_id(rows):
    data = {f"{r['route']}-{'on' if r['enabled'] else 'off'}-{r['mode']}": r for r in rows}
    require(len(data) == len(rows) and set(data) == {
        f"{route}-{state}-{mode}" for route in ROUTES for state in ("off", "on") for mode in MODES
    }, "incomplete or duplicate link matrix")
    return data


def check_examples(rows, samples):
    require(len(samples) == 24, "need 24 stock launches")
    for key, build in rows.items():
        if build["route"] == "direct":
            continue
        label, mode = key.rsplit("-", 1)
        for name in STOCK_EXAMPLES:
            sample = samples[f"{label}/{mode}/{name.removeprefix('example-')}"]
            check_session(sample, 1009)
            require(sample["binary"] == build["examples"][name+mode]
                    and sample["changed_messages"] == 0, "different stock binary or log")


def check_consumer(reference, result):
    for flavor in ("stats", "original"):
        for field in ("events", "captures", "source", "live"):
            require(result[flavor][field] == reference[flavor][field], f"{flavor} {field} mismatch")
        require(result[flavor]["events"] and set(result[flavor]["captures"]) == {"before.tga", "after.tga"},
                "missing consumer observations")
    live = result["stats"]["live"]
    require(set(live) == {"init", "before", "after", "retired"}
            and live["init"] == live["retired"] and live["before"] == live["after"]
            and all(len(counters) == 11 for counters in live.values()), "invalid resource comparison")


def verify(run):
    root = BGFX / ".build/m1" / run
    require(re.fullmatch(r"[a-zA-Z0-9_-]{1,24}", run) and root.resolve() == root, "invalid path")
    dest = root / "evidence/M1"
    refs = {}
    def load(name):
        refs[name] = sha256(dest/name)
        return json.loads((dest/name).read_bytes())
    inputs = load("link-maps/inputs.json")
    links = load("link-maps/links/results.json")
    abi = load("abi/report.json")
    require(inputs.get("inactive") and links["inputs"] == abi["sources"] == refs["link-maps/inputs.json"]
            and abi["result"] == "pass" and len(abi["idl"]) == 15, "stale ABI evidence")
    rows = rows_by_id(links["rows"])
    consumer = load("consumer/report.json")
    require(consumer["status"] == "pass" and consumer["rows"].keys() == rows.keys(), "consumer matrix")
    for key, build in rows.items():
        mode = build["mode"]
        lib = f"libbgfx{mode}.a"
        exports = abi["rows"][key]
        expected = build["hashes"]
        require(expected[lib] == sha256(Path(build["archive"])) == exports["archive_sha256"]
                and build["pbr_definitions"] == (2 if build["enabled"] else 0)
                and ("identity" in build) == build["enabled"], f"different archive at {key}")
        if build["route"] != "direct":
            require(exports["sha256"] == expected[f"libbgfx-shared-lib{mode}.dylib"]
                    and exports["slots"] == 230 and exports["public_count"] == 231, f"C99 mismatch at {key}")
        sample = consumer["rows"][key]
        require(sample["baseline"] == exports["baseline"], f"wrong stock row at {key}")
        check_consumer(consumer["pristine"][sample["baseline"]], sample)
        for flavor in ("stats", "original"):
            prefix = f"consumer/{key}/{flavor}/run"
            audit = load(f"{prefix}/audit.json")
            require(refs[f"{prefix}/audit.json"] == sample[flavor]["audit"] and audit["status"] == "pass"
                    and audit["config"] == mode and audit["captures"] == sample[flavor]["captures"],
                    f"stale consumer observation at {prefix}")
            require({Path(p).name: h for p, h in audit["inputs"].items() if p.endswith(".a")}
                    == {p: h for p, h in expected.items() if p.endswith(".a")}, f"wrong link at {prefix}")
            for filename, digest in audit["captures"].items():
                require(sha256(dest/prefix/filename) == digest, f"stale image at {prefix}")
    cmake = load("cmake/report.json")
    require(cmake["result"] == "pass", "CMake resolution or substitution")
    samples = load("examples/report.json")
    check_examples(rows, samples["samples"])
    controls = load("examples/stock.json")
    pairs = load("examples/pairs.json")
    require(len(controls) == 12 and pairs.keys() == samples["samples"].keys(), "missing stock pairs")
    for key, pair in pairs.items():
        require(pair["identical"] is (not pair["changed_pixels"])
                and pair["identical"] is (pair["stock_mib"] == pair["candidate_mib"])
                and all(94 <= x < 102 and 239 <= y < 252 for x,y in pair["changed_pixels"]),
                "unexplained image change " + key)
    subprocess.run([sys.executable, "-B", Path(__file__).with_name("inactive_examples_macos.py"),
                    run, "--stock", "--verify"], check=True)
    report = dict(task="M1-T11", test="FRAME-04", result="pass", run=run, command=sys.orig_argv,
                  utc=datetime.now(timezone.utc).isoformat(), platform="macOS arm64 Metal",
                  device=samples["device"], links=12, build_id_substitutions=6, c99=8,
                  exports=231, idl=15, example_launches=24, consumer_rows=12, live_counters=11,
                  pristine_launches=len(controls), image_matches=sum(v["identical"] for v in pairs.values()),
                  scene_matches=24, telemetry_changes={k: [p["stock_mib"], p["candidate_mib"]]
                      for k,p in pairs.items() if not p["identical"]},
                  baseline=sorted(consumer["pristine"]), fresh_shaders=consumer["shaders"], fallback=False,
                  timing="deferred", release="unqualified", evidence_sha256=refs)
    return dest, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    args = parser.parse_args()
    folder, report = verify(args.run_id)
    with (folder/"compatibility.json").open("x") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    inputs = json.loads((folder / "link-maps/inputs.json").read_bytes())
    release_scratch(folder.parents[1], inputs, compatibility=True)
    print("PASS M1-T11", folder/"compatibility.json")


if __name__ == "__main__":
    main()
