"""Run a Node or Ruby harness over a dataset and write scorer-ready records, a timing report, and robustness results.

Usage: uv run python scripts/run-harness.py <run name> <out dir>
       --dataset PREFIX [--adversarial PREFIX] [--cpu N] [--repeats N] [--warmup N] [--no-records]
       [--tags as-is|stripped] [--checksum default|enforce|ignore]
       [--completeness OUT.json --accuracy ACCURACY.json]

The library names the harness: harnesses/node (run it with the Node version that CI uses, for example
`bash -lc 'source ~/.nvm/nvm.sh; nvm use 22 >/dev/null; uv run python scripts/run-harness.py ...'`) or
harnesses/ruby.
`--tags stripped` removes the NMEA tag block from each line in the harness, before the timer starts. The default
tags value is the headline of the library (`stripped` for a library that does not read tag blocks). A run with a
non-headline configuration writes a performance file only, named `<library>.perf.<dataset>.<tags>-<checksum>.json`
(see docs/design.md, "Run matrix").
Set NODE or RUBY to use another binary. Install the libraries first with `scripts/make-node.sh` or
`scripts/make-ruby.sh`.

Outputs in <out dir>:
  <library>.records.zst                 records for `ais-bench score --records` (not with --no-records)
  <library>.perf.<dataset id>.json      timing in the shape of `ais-bench perf`, plus the build block
  <library>.perf.<dataset id>.<tags>-<checksum>.json   the same for a non-headline configuration
  <library>.robustness.json             with --adversarial: the outcome of each adversarial case

Each repeat of the timing is a fresh process. The process loads the dataset, runs the warm-up passes, then
times one parse pass and one extract pass. The first repeat also measures per-message latency.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from ais_bench import runs
from ais_bench.dataset_io import read_cases, read_lines, read_sidecar
from ais_bench.perf import harness_report, pinned_to, summarize
from ais_bench.robustness import DEFAULT_TIMEOUT_SECONDS, score_cases, supervise
from ais_bench.score.completeness import run_report

ROOT = Path(__file__).resolve().parents[1]
# The runtime of each library that runs through a script harness.
LIBRARIES = {"ais-nmea-decoder": "node", "aisparser": "node", "nmea_plus": "ruby"}
NODE_FLAGS = ["--expose-gc"]  # The harness collects garbage before each timed pass.


def harness_command(library: str, mode: str, config: runs.Configuration, *args: str) -> list[str]:
    if LIBRARIES[library] == "node":
        program = [os.environ.get("NODE", "node"), *NODE_FLAGS, str(ROOT / "harnesses/node/harness.mjs")]
    else:
        program = [os.environ.get("RUBY", "ruby"), str(ROOT / "harnesses/ruby/harness.rb")]
    options = ["--tags", config.tags, "--checksum", config.checksum]
    return [*program, library, mode, *options, *args]


def run_json(library: str, mode: str, config: runs.Configuration, cpu: int | None, *args: str) -> dict:
    result = subprocess.run(
        harness_command(library, mode, config, *args),
        check=True,
        capture_output=True,
        text=True,
        preexec_fn=pinned_to(cpu),
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


def write_records(library: str, dataset: str, out: Path, config: runs.Configuration, cpu: int | None) -> Path:
    raw, target = out / f"{library}.records.jsonl", out / f"{library}.records.zst"
    subprocess.run(
        harness_command(library, "records", config, "--dataset", dataset, "--out", str(raw)),
        check=True,
        preexec_fn=pinned_to(cpu),
    )
    subprocess.run(["zstd", "-q", "-f", "-9", str(raw), "-o", str(target)], check=True)
    raw.unlink()
    return target


def time_dataset(
    library: str,
    dataset: str,
    out: Path,
    cpu: int | None,
    repeats: int,
    warmup: int,
    config: runs.Configuration,
    meta: dict,
) -> Path:
    passes = []
    for repeat in range(repeats):
        extra = ["--latency"] if repeat == 0 else []
        passes.append(run_json(library, "bench", config, cpu, "--dataset", dataset, "--warmup", str(warmup), *extra))
    info = run_json(library, "info", config, None)
    sidecar = read_sidecar(Path(dataset))
    report = harness_report(
        mode=LIBRARIES[library],
        adapter=library,
        library_version=info["library_version"],
        build=info["build"],
        sidecar=sidecar,
        config={
            "repeats": repeats,
            "warmup": warmup,
            "pinned_cpu": cpu,
            "timed": "decode only, one fresh process per repeat",
            "tags": config.tags,
            "checksum": config.checksum,
            "harness_strips_tags": config.tags == runs.STRIPPED,
            **({"tag_stripping": "before the timed passes"} if config.tags == runs.STRIPPED else {}),
        },
        memory={
            "rss_before_mb": passes[0]["rss_before_mb"],
            "peak_rss_after_parse_mb": max(r["peak_rss_after_parse_mb"] for r in passes),
        },
        parse_runs=[r["parse"] for r in passes],
        extract_runs=[r["extract"] for r in passes],
        load_seconds=summarize([r["load_seconds"] for r in passes])["median"],
        latency=passes[0]["latency"],
        **{"import": {"runs": repeats, "seconds": summarize([r["import_seconds"] for r in passes])}},
    )
    name = runs.perf_name(library, sidecar["id"], None if runs.is_headline(meta, config) else config)
    target = out / name
    target.write_text(json.dumps(report, indent=2) + "\n")
    return target


def robustness(library: str, adversarial: str, out: Path, timeout: float, config: runs.Configuration) -> Path:
    prefix = Path(adversarial)
    cases, lines = read_cases(prefix), read_lines(prefix)

    def command_for(start: int) -> list[str]:
        return harness_command(library, "cases", config, "--dataset", adversarial, "--start", str(start))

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
    parser.add_argument("--tags", choices=runs.TAGS, help="Default: the headline of the library.")
    parser.add_argument("--checksum", choices=runs.CHECKSUMS, default=runs.DEFAULT)
    parser.add_argument("--libraries", type=Path, default=ROOT / "libraries")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    args = parser.parse_args()
    meta = runs.load_libraries(args.libraries)[args.library]
    config = runs.canonical(meta, runs.Configuration(args.tags or runs.headline(meta).tags, args.checksum))
    try:
        runs.check_supported(args.library, meta, config)
    except ValueError as error:
        parser.error(str(error))
    if not runs.is_headline(meta, config) and (args.adversarial or args.completeness or not args.no_records):
        parser.error("an extra configuration writes performance only: pass --no-records and no --adversarial")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    if not args.no_records or args.completeness:
        records = write_records(args.library, args.dataset, out, config, args.cpu)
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
    written.append(time_dataset(args.library, args.dataset, out, args.cpu, args.repeats, args.warmup, config, meta))
    if args.adversarial:
        written.append(robustness(args.library, args.adversarial, out, args.timeout, config))
    print(", ".join(str(path) for path in written), file=sys.stderr)


if __name__ == "__main__":
    main()
