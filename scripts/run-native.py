"""Run a native harness over a dataset and write scorer-ready records and a timing report.

Usage: uv run python scripts/run-native.py <libais|marlin> <dataset prefix> <out dir> [--cpu N]
       [--repeats N] [--warmup N] [--assembler harness|crate]

Outputs in <out dir>:
  <harness>-native.zst         records for `ais-bench score --records`
  <harness>-native.perf.json   timing in the shape of `ais-bench perf` (parse, extract), plus the build
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from ais_bench.perf import SCHEMA_VERSION, machine_profile, summarize_runs, tool_info

ROOT = Path(__file__).resolve().parents[1]
BINARIES = {
    "libais": ROOT / "native/libais/build/ais-bench-libais",
    "marlin": ROOT / "native/marlin/target/release/ais-bench-marlin",
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("harness", choices=BINARIES)
    parser.add_argument("dataset")
    parser.add_argument("out")
    parser.add_argument("--cpu", type=int, default=None, help="Pin the process to one CPU.")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--assembler", choices=["harness", "crate"], default="harness")
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = out / f"{args.harness}-native"
    records, timing = stem.with_suffix(".jsonl"), stem.with_suffix(".timing.json")
    command = [str(BINARIES[args.harness]), "--dataset", args.dataset, "--records", str(records)]
    command += ["--timing", str(timing), "--repeats", str(args.repeats), "--warmup", str(args.warmup)]
    if args.harness == "marlin":
        command += ["--assembler", args.assembler]
    cpu = args.cpu
    preexec = (lambda: os.sched_setaffinity(0, {cpu})) if cpu is not None else None
    subprocess.run(command, check=True, preexec_fn=preexec)
    subprocess.run(["zstd", "-q", "-f", "-9", str(records), "-o", str(stem.with_suffix(".zst"))], check=True)
    records.unlink()

    raw = json.loads(timing.read_text())
    timing.unlink()
    sidecar = json.loads(Path(f"{args.dataset}.json").read_text())
    lines = raw["lines"]
    report = {
        "schema": SCHEMA_VERSION,
        "kind": "performance",
        "mode": "native",
        "tool": tool_info(),
        "machine": machine_profile(),
        "adapter": f"{args.harness}-native",
        "library_version": raw["library_version"],
        "build": raw["build"],
        "dataset": {k: sidecar[k] for k in ("id", "visibility", "lines", "bytes", "sha256") if k in sidecar},
        "config": {"repeats": args.repeats, "warmup": args.warmup, "pinned_cpu": cpu, "timed": "decode only"},
        "load_seconds": raw["load_seconds"],
        "memory": {"peak_rss_after_parse_mb": raw["peak_rss_after_parse_mb"]},
        "parse": summarize_runs(raw["parse"], lines),
        "extract": summarize_runs(raw["extract"], lines),
    }
    Path(f"{stem}.perf.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"{stem}.zst, {stem}.perf.json", file=sys.stderr)


if __name__ == "__main__":
    main()
