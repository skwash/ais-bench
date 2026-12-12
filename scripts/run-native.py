"""Run a native harness over a dataset and write scorer-ready records and a timing report.

Usage: uv run python scripts/run-native.py <libais|marlin> <dataset prefix> <out dir> [--cpu N]
       [--repeats N] [--warmup N] [--assembler harness|crate] [--no-records]
       [--completeness OUT.json --accuracy ACCURACY.json]

Outputs in <out dir>:
  <harness>-native.zst         records for `ais-bench score --records` (not with --no-records)
  <harness>-native.completeness.json   with --completeness: counts for a dataset with no golden file (see
                               docs/design.md). The records file is not kept unless it is also asked for.
  <harness>-native.perf.json   timing in the shape of `ais-bench perf` (parse, extract), plus the build
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from ais_bench.perf import harness_report, pinned_to
from ais_bench.score.completeness import run_report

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
    parser.add_argument("--no-records", action="store_true", help="Time only. Skip the records file.")
    parser.add_argument("--completeness", help="Write the completeness counts of the run to this file.")
    parser.add_argument("--accuracy", help="Accuracy result of the same run. It sets the message types out of scope.")
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = out / f"{args.harness}-native"
    records, timing = stem.with_suffix(".jsonl"), stem.with_suffix(".timing.json")
    command = [str(BINARIES[args.harness]), "--dataset", args.dataset]
    keep_records = not args.no_records
    if keep_records or args.completeness:
        command += ["--records", str(records)]
    command += ["--timing", str(timing), "--repeats", str(args.repeats), "--warmup", str(args.warmup)]
    if args.harness == "marlin":
        command += ["--assembler", args.assembler]
    cpu = args.cpu
    subprocess.run(command, check=True, preexec_fn=pinned_to(cpu))
    if args.completeness:
        report = run_report(
            Path(args.dataset),
            records,
            f"{args.harness}-native",
            Path(args.accuracy) if args.accuracy else None,
            Path(args.dataset).parent,
        )
        Path(args.completeness).write_text(json.dumps(report, indent=2) + "\n")
    if keep_records:
        subprocess.run(["zstd", "-q", "-f", "-9", str(records), "-o", str(stem.with_suffix(".zst"))], check=True)
    records.unlink(missing_ok=True)

    raw = json.loads(timing.read_text())
    timing.unlink()
    sidecar = json.loads(Path(f"{args.dataset}.json").read_text())
    report = harness_report(
        mode="native",
        adapter=f"{args.harness}-native",
        library_version=raw["library_version"],
        build=raw["build"],
        sidecar=sidecar,
        config={"repeats": args.repeats, "warmup": args.warmup, "pinned_cpu": cpu, "timed": "decode only"},
        memory={"peak_rss_after_parse_mb": raw["peak_rss_after_parse_mb"]},
        parse_runs=raw["parse"],
        extract_runs=raw["extract"],
        load_seconds=raw["load_seconds"],
    )
    Path(f"{stem}.perf.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"{stem}.perf.json" if args.no_records else f"{stem}.zst, {stem}.perf.json", file=sys.stderr)


if __name__ == "__main__":
    main()
