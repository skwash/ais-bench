"""Run a Node harness over a dataset and write scorer-ready records, a timing report, and robustness results.

Usage: uv run python scripts/run-node.py <run name> <out dir>
       --dataset PREFIX [--adversarial PREFIX] [--cpu N] [--repeats N] [--warmup N] [--no-records]
       [--completeness OUT.json --accuracy ACCURACY.json]

Run it with the Node version that CI uses, for example
`bash -lc 'source ~/.nvm/nvm.sh; nvm use 22 >/dev/null; uv run python scripts/run-node.py ...'`.
The `-notags` runs strip the NMEA tag block from each line in the harness (see docs/design.md).
Set NODE to use another binary. Install the libraries first with `scripts/make-node.sh`.

Outputs in <out dir>:
  <library>.records.zst                 records for `ais-bench score --records` (not with --no-records)
  <library>.perf.<dataset id>.json      timing in the shape of `ais-bench perf`, plus the build block
  <library>.robustness.json             with --adversarial: the outcome of each adversarial case

Each repeat of the timing is a fresh Node process. The process loads the dataset, runs the warm-up passes, then
times one parse pass and one extract pass. The first repeat also measures per-message latency.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from ais_bench.dataset_io import read_cases, read_lines, read_sidecar
from ais_bench.perf import harness_report, pinned_to, summarize
from ais_bench.robustness import DEFAULT_TIMEOUT_SECONDS, score_cases, supervise
from ais_bench.score.completeness import run_report

ROOT = Path(__file__).resolve().parents[1]
HARNESS_DIR = ROOT / "harnesses/node"
LIBRARIES = (
    "ais-nmea-decoder",
    "aisparser",
    "aisparser-checksum",
    "ais-nmea-decoder-notags",
    "aisparser-notags",
    "aisparser-checksum-notags",
)
NODE_FLAGS = ["--expose-gc"]  # The harness collects garbage before each timed pass.


def node_command(library: str, mode: str, *args: str) -> list[str]:
    node = os.environ.get("NODE", "node")
    return [node, *NODE_FLAGS, str(HARNESS_DIR / "harness.mjs"), library, mode, *args]


def run_json(library: str, mode: str, cpu: int | None, *args: str) -> dict:
    result = subprocess.run(
        node_command(library, mode, *args), check=True, capture_output=True, text=True, preexec_fn=pinned_to(cpu)
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


def write_records(library: str, dataset: str, out: Path, cpu: int | None) -> Path:
    raw, target = out / f"{library}.records.jsonl", out / f"{library}.records.zst"
    subprocess.run(
        node_command(library, "records", "--dataset", dataset, "--out", str(raw)),
        check=True,
        preexec_fn=pinned_to(cpu),
    )
    subprocess.run(["zstd", "-q", "-f", "-9", str(raw), "-o", str(target)], check=True)
    raw.unlink()
    return target


def time_dataset(library: str, dataset: str, out: Path, cpu: int | None, repeats: int, warmup: int) -> Path:
    runs = []
    for repeat in range(repeats):
        extra = ["--latency"] if repeat == 0 else []
        runs.append(run_json(library, "bench", cpu, "--dataset", dataset, "--warmup", str(warmup), *extra))
    info = run_json(library, "info", None)
    sidecar = read_sidecar(Path(dataset))
    report = harness_report(
        mode="node",
        adapter=library,
        library_version=info["library_version"],
        build=info["build"],
        sidecar=sidecar,
        config={
            "repeats": repeats,
            "warmup": warmup,
            "pinned_cpu": cpu,
            "timed": "decode only, one fresh process per repeat",
        },
        memory={
            "rss_before_mb": runs[0]["rss_before_mb"],
            "peak_rss_after_parse_mb": max(r["peak_rss_after_parse_mb"] for r in runs),
        },
        parse_runs=[r["parse"] for r in runs],
        extract_runs=[r["extract"] for r in runs],
        load_seconds=summarize([r["load_seconds"] for r in runs])["median"],
        latency=runs[0]["latency"],
        **{"import": {"runs": repeats, "seconds": summarize([r["import_seconds"] for r in runs])}},
    )
    target = out / f"{library}.perf.{sidecar['id']}.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    return target


def robustness(library: str, adversarial: str, out: Path, timeout: float) -> Path:
    prefix = Path(adversarial)
    cases, lines = read_cases(prefix), read_lines(prefix)

    def command_for(start: int) -> list[str]:
        return node_command(library, "cases", "--dataset", adversarial, "--start", str(start))

    report = score_cases(cases, supervise(command_for, len(cases), timeout), lines)
    target = out / f"{library}.robustness.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    return target


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("library", choices=LIBRARIES)
    parser.add_argument("out")
    parser.add_argument("--dataset", required=True, help="Dataset prefix for records and timing.")
    parser.add_argument("--adversarial", help="Adversarial dataset prefix for the robustness run.")
    parser.add_argument("--cpu", type=int, default=None, help="Pin the process to one CPU.")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--warmup", type=int, default=2, help="Warm-up passes before each timed pass.")
    parser.add_argument(
        "--no-records",
        action="store_true",
        help="Do not keep the records file. With --completeness the run still writes the records, then deletes them.",
    )
    parser.add_argument(
        "--completeness",
        help="Write the completeness counts to this file. It needs a records pass, also with --no-records.",
    )
    parser.add_argument("--accuracy", help="Accuracy result of the same run. It sets the message types out of scope.")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    if not args.no_records or args.completeness:
        records = write_records(args.library, args.dataset, out, args.cpu)
        if args.completeness:
            report = run_report(
                Path(args.dataset),
                records,
                args.library,
                Path(args.accuracy) if args.accuracy else None,
                Path(args.dataset).parent,
            )
            Path(args.completeness).write_text(json.dumps(report, indent=2) + "\n")
        if args.no_records:
            records.unlink()
        else:
            written.append(records)
    written.append(time_dataset(args.library, args.dataset, out, args.cpu, args.repeats, args.warmup))
    if args.adversarial:
        written.append(robustness(args.library, args.adversarial, out, args.timeout))
    print(", ".join(str(path) for path in written), file=sys.stderr)


if __name__ == "__main__":
    main()
