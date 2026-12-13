"""Run a native harness over a dataset and write scorer-ready records and a timing report.

Usage: uv run python scripts/run-native.py <libais|marlin> <dataset prefix> <out dir> [--cpu N]
       [--repeats N] [--warmup N] [--assembler harness|crate] [--no-records]
       [--tags as-is|stripped] [--checksum default]
       [--completeness OUT.json --accuracy ACCURACY.json]

`--tags stripped` runs the harness on a copy of the dataset with every tag block removed (`ais_bench.tagblock`), so
the stripping happens before any timer starts. The default tags value is the headline of the library. A run with a
non-headline configuration writes a performance file only (pass `--no-records`). The harness reassembler always checks
the checksum, so `default` is the only checksum mode (see `checksum_options` in libraries/<harness>.toml).

Outputs in <out dir>:
  <harness>.zst         records for `ais-bench score --records` (not with --no-records)
  <harness>.completeness.json   with --completeness: counts for a dataset with no golden file (see
                               docs/design.md). The records file is not kept unless it is also asked for.
  <harness>.perf.<dataset id>[.<tags>-<checksum>].json   timing in the shape of `ais-bench perf`, plus the build
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from ais_bench import runs
from ais_bench.dataset_io import read_timed_lines
from ais_bench.perf import harness_report, pinned_to
from ais_bench.score.completeness import run_report

ROOT = Path(__file__).resolve().parents[1]
BINARIES = {
    "libais": ROOT / "native/libais/build/ais-bench-libais",
    "marlin": ROOT / "native/marlin/target/release/ais-bench-marlin",
}


def write_stripped_dataset(source: Path, target: Path) -> Path:
    """Write a copy of `<source>.nmea.zst` with every tag block removed. Return the dataset prefix of the copy."""
    import zstandard

    from ais_bench.tagblock import strip_tag_block

    target.mkdir(parents=True, exist_ok=True)
    prefix = target / source.name
    rows = b"".join(
        str(time).encode("ascii") + b"\t" + strip_tag_block(raw) + b"\n" for time, raw in read_timed_lines(source)
    )
    Path(f"{prefix}.nmea.zst").write_bytes(zstandard.ZstdCompressor(level=3).compress(rows))
    return prefix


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
    parser.add_argument("--tags", choices=runs.TAGS, help="Default: the headline of the library.")
    parser.add_argument("--checksum", choices=runs.CHECKSUMS, default=runs.DEFAULT)
    parser.add_argument("--libraries", type=Path, default=ROOT / "libraries")
    args = parser.parse_args()
    meta = runs.load_libraries(args.libraries)[args.harness]
    config = runs.canonical(meta, runs.Configuration(args.tags or runs.headline(meta).tags, args.checksum))
    try:
        runs.check_supported(args.harness, meta, config)
    except ValueError as error:
        parser.error(str(error))
    headline = runs.is_headline(meta, config)
    if not headline and (args.completeness or not args.no_records):
        parser.error("an extra configuration writes performance only: pass --no-records and no --completeness")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = out / args.harness
    records, timing = stem.with_suffix(".jsonl"), stem.with_suffix(".timing.json")
    dataset = args.dataset
    if config.tags == runs.STRIPPED:
        dataset = str(write_stripped_dataset(Path(args.dataset), out / "stripped"))
    command = [str(BINARIES[args.harness]), "--dataset", dataset]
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
            args.harness,
            Path(args.accuracy) if args.accuracy else None,
            Path(args.dataset).parent,
        )
        Path(args.completeness).write_text(json.dumps(report, indent=2) + "\n")
    if keep_records:
        subprocess.run(["zstd", "-q", "-f", "-9", str(records), "-o", str(stem.with_suffix(".zst"))], check=True)
    records.unlink(missing_ok=True)
    shutil.rmtree(out / "stripped", ignore_errors=True)

    raw = json.loads(timing.read_text())
    timing.unlink()
    sidecar = json.loads(Path(f"{args.dataset}.json").read_text())
    report = harness_report(
        mode="native",
        adapter=args.harness,
        library_version=raw["library_version"],
        build=raw["build"],
        sidecar=sidecar,
        config={
            "repeats": args.repeats,
            "warmup": args.warmup,
            "pinned_cpu": cpu,
            "timed": "decode only",
            "tags": config.tags,
            "checksum": config.checksum,
            "harness_strips_tags": config.tags == runs.STRIPPED,
            **({"tag_stripping": "before the timed passes"} if config.tags == runs.STRIPPED else {}),
        },
        memory={"peak_rss_after_parse_mb": raw["peak_rss_after_parse_mb"]},
        parse_runs=raw["parse"],
        extract_runs=raw["extract"],
        load_seconds=raw["load_seconds"],
    )
    perf_path = out / runs.perf_name(args.harness, sidecar["id"], None if headline else config)
    perf_path.write_text(json.dumps(report, indent=2) + "\n")
    print(perf_path if args.no_records else f"{stem}.zst, {perf_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
