"""Command line entry point."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import zstandard

from ais_bench import runs
from ais_bench.dataset_io import read_cases, read_golden, read_lines, read_records, read_sidecar, read_timed_lines
from ais_bench.decode import decode_child, decode_supervised
from ais_bench.describe import describe
from ais_bench.generator.adversarial import make_cases, write_dataset
from ais_bench.generator.dataset import generate
from ais_bench.generator.profile import load_profile
from ais_bench.ingest import verify
from ais_bench.maintenance import collect
from ais_bench.robustness import DEFAULT_TIMEOUT_SECONDS, OUTCOMES, run_cases, run_robustness, score_cases
from ais_bench.score.accuracy import score
from ais_bench.score.completeness import all_reference, run_report
from ais_bench.site import build_site, validate_results


def _generate(args: argparse.Namespace) -> None:
    profile_path = Path(args.profile)
    profile = load_profile(profile_path)
    digest = hashlib.sha256(profile_path.read_bytes()).hexdigest()
    sidecar = generate(profile, args.seed, args.messages, Path(args.out), args.id, digest)
    print(f"{sidecar['id']}: {sidecar['lines']} lines, sha256 {sidecar['sha256']}")


def _decode(args: argparse.Namespace) -> None:
    from ais_bench.adapters import load_adapter

    adapter = load_adapter(args.adapter)
    if not args.out and not args.completeness:
        raise SystemExit("decode needs --out or --completeness")
    work = Path(args.out or args.completeness)
    work.parent.mkdir(parents=True, exist_ok=True)
    raw_path = work.with_suffix(".jsonl")
    stats = decode_supervised(args.adapter, Path(args.dataset), raw_path)
    records = sum(1 for _ in raw_path.open("rb"))
    if args.completeness:
        accuracy = Path(args.accuracy) if args.accuracy else None
        report = run_report(Path(args.dataset), raw_path, adapter.name, accuracy, Path(args.dataset).parent)
        Path(args.completeness).write_text(json.dumps(report, indent=2) + "\n")
    if args.out:
        out = Path(args.out)
        out.write_bytes(zstandard.ZstdCompressor(level=9).compress(raw_path.read_bytes()))
        meta = {
            "adapter": adapter.name,
            "version": adapter.version(),
            "dataset": read_sidecar(Path(args.dataset))["id"],
            "records": records,
            **stats,
        }
        Path(f"{out}.json").write_text(json.dumps(meta, indent=2) + "\n")
    crashes = len(stats["crashes"])
    print(f"{adapter.name} {adapter.version()}: {records} records in {stats['seconds']:.1f}s, {crashes} crashes")
    raw_path.unlink()


def _completeness(args: argparse.Namespace) -> None:
    report = run_report(
        Path(args.dataset),
        Path(args.records),
        args.adapter,
        Path(args.accuracy) if args.accuracy else None,
        Path(args.cache) if args.cache else None,
    )
    Path(args.out).write_text(json.dumps(report, indent=2) + "\n")
    counts = all_reference(report)
    print(
        f"{args.adapter} on {report['dataset']}: {counts['decoded']} of {counts['total']} "
        f"({counts['share']:.2%}), missed {counts['missed']} ({counts['unsupported']} of types it does not decode), "
        f"overdecode {report['overdecode']['total']}, records {report['records']}"
    )


def _consensus(args: argparse.Namespace) -> None:
    from ais_bench.score import consensus

    paths = dict(_pair(text) for text in args.records)
    overrides = dict(_pair(text) for text in args.family or [])
    rules = consensus.Rules(args.min_families, args.max_dissent)
    golden_out = Path(f"{args.out}.consensus.jsonl.zst") if args.out else None
    result, run_results = consensus.build_reports(
        Path(args.dataset),
        {run: Path(path) for run, path in paths.items()},
        overrides,
        golden_out,
        Path(args.cache) if args.cache else None,
        Path(args.truth) if args.truth else None,
        rules,
    )
    if args.results:
        if args.truth:
            consensus.attach_true_accuracy(run_results, Path(args.results))
        for path in consensus.write_reports(result, run_results, Path(args.results)):
            print(path)
    messages, values = result["messages"], result["field_values"]
    print(f"{result['dataset']}: {messages['in_consensus']} of {messages['reference']} reference messages, {values}")


def _pair(text: str) -> tuple[str, str]:
    name, separator, value = text.partition("=")
    if not separator or not name or not value:
        raise SystemExit(f"{text}: expected NAME=VALUE")
    return name, value


def _decode_child(args: argparse.Namespace) -> None:
    decode_child(args.adapter, Path(args.dataset), args.skip, Path(args.records), Path(args.progress))


def _iter_golden(path: Path):
    from ais_bench.score.consensus import iter_golden

    return iter_golden(path)


def _score(args: argparse.Namespace) -> None:
    if bool(args.dataset) == bool(args.golden):
        raise SystemExit("score needs exactly one of --dataset and --golden")
    golden = _iter_golden(Path(args.golden)) if args.golden else read_golden(Path(args.dataset))
    report = score(golden, read_records(Path(args.records)))
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2) + "\n")
    _print_summary(report)


def _print_summary(report: dict) -> None:
    header = ("type", "golden", "decoded", "unsup", "error", "miss", "badtype")
    print(" ".join(f"{name:>7}" for name in header), " fields with wrong values")
    for type_id, stats in report["types"].items():
        wrong = {n: c["wrong"] for n, c in stats["fields"].items() if c.get("wrong")}
        wrong_text = ", ".join(f"{n}={c}" for n, c in sorted(wrong.items()))
        print(
            f"{type_id:>4} {stats['golden']:>7} {stats['decoded']:>8} {stats['unsupported']:>6} {stats['errors']:>6} "
            f"{stats['missing']:>6} {stats['wrong_type']:>7}  {wrong_text}"
        )
    print(f"extra records: {report['extra_records']}")


def _generate_adversarial(args: argparse.Namespace) -> None:
    profile_path = Path(args.profile)
    profile = load_profile(profile_path)
    digest = hashlib.sha256(profile_path.read_bytes()).hexdigest()
    cases = make_cases(profile, args.seed, args.per_mutation)
    sidecar = write_dataset(cases, Path(args.out), args.id, args.seed, profile, digest)
    print(f"{sidecar['id']}: {sidecar['cases']} cases, {sidecar['lines']} lines, sha256 {sidecar['sha256']}")


def _run_cases(args: argparse.Namespace) -> None:
    from ais_bench.adapters import load_adapter

    prefix = Path(args.dataset)
    run_cases(load_adapter(args.adapter), read_lines(prefix), read_cases(prefix), args.start)


def _robustness(args: argparse.Namespace) -> None:
    prefix = Path(args.dataset)
    cases, lines = read_cases(prefix), read_lines(prefix)
    results = run_robustness(args.adapter, args.python, prefix, cases, args.timeout)
    report = score_cases(cases, results, lines)
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2) + "\n")
    outcomes = OUTCOMES
    print(f"{'mutation':<28} {'expect':<8} {'cases':>5} " + " ".join(f"{o[:9]:>9}" for o in outcomes))
    for name, entry in report["mutations"].items():
        counts = " ".join(f"{entry['outcomes'].get(o, 0):>9}" for o in outcomes)
        print(f"{name:<28} {entry['expect']:<8} {entry['cases']:>5} {counts}")
    print("totals:", report["totals"])


def _describe(args: argparse.Namespace) -> None:
    report = describe(read_timed_lines(Path(args.dataset)), public=not args.local)
    text = json.dumps(report, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(text)
    print(text, end="")


def _site(args: argparse.Namespace) -> None:
    for path in build_site(Path(args.results), Path(args.libraries), Path(args.out)):
        print(path)


def _maintenance(args: argparse.Namespace) -> None:
    out = Path(args.out)
    results = Path(args.results) if args.results else out.parent
    report = collect(Path(args.libraries), results)
    out.write_text(json.dumps(report, indent=2) + "\n")
    failed = 0
    for name, entry in report["libraries"].items():
        if "error" in entry:
            failed += 1
            print(f"{name}: {entry['error']}")
        else:
            print(
                f"{name}: {entry['benchmarked_version']} -> latest {entry['latest_version']} "
                f"({entry['latest_release_date']}, {entry['days_since_latest_release']} days ago)"
            )
    if failed:
        raise SystemExit(1)


def _validate_results(args: argparse.Namespace) -> None:
    problems = validate_results(Path(args.results))
    if args.libraries:
        results = Path(args.results)
        libraries = runs.load_libraries(Path(args.libraries))
        present = runs.resolve(results)
        datasets = sorted({d for by_dataset in present.values() for d in by_dataset})
        scoped = {name: meta for name, meta in libraries.items() if name in present}
        problems += [
            f"missing {name}: the run matrix expects it" for name in runs.missing_extras(results, scoped, datasets)
        ]
    for problem in problems:
        print(problem)
    if problems:
        raise SystemExit(1)
    print("ok")


def _run_matrix(args: argparse.Namespace) -> None:
    meta = runs.load_libraries(Path(args.libraries))[args.library]
    configurations = runs.all_configurations(meta) if args.all else runs.extra_configurations(meta)
    for configuration in configurations:
        print(configuration.tags, configuration.checksum)


def _verify(args: argparse.Namespace) -> None:
    problems = verify(Path(args.dataset), args.expected_sha256)
    for problem in problems:
        print(problem)
    if problems:
        raise SystemExit(1)
    print("ok")


def _print_perf(report: dict) -> None:
    parse, extract, latency = report["parse"], report["extract"], report["latency"]
    rate = parse["messages_per_second"]["median"]
    cpu = parse["cpu_us_per_message"]["median"]
    print(f"{report['adapter']} {report['library_version']} on {report['dataset']['id']}")
    print(f"  parse    {rate:>12,.0f} messages/s   {cpu:.2f} cpu us/message")
    print(f"  extract  {extract['messages_per_second']['median']:>12,.0f} messages/s")
    print(f"  latency  p50 {latency.get('p50_us')} us   p99 {latency.get('p99_us')} us")
    import_ms = report["import"]["seconds"]["median"] * 1000
    print(f"  import   {import_ms:.0f} ms   peak rss {report['memory']['peak_rss_after_parse_mb']} MB")
    for entry in report.get("scaling", []):
        rate = entry["messages_per_second"]
        print(f"  scaling  {entry['processes']} processes: {rate:,.0f} messages/s ({entry['efficiency']:.0%})")


def _perf(args: argparse.Namespace) -> None:
    import os

    from ais_bench.perf import run_perf

    allowed = sorted(os.sched_getaffinity(0))
    cores = [int(c) for c in args.cores.split(",")] if args.cores else allowed[1:] or allowed
    types = [int(t) for t in args.types.split(",")] if args.types else []
    meta = runs.load_libraries(Path(args.libraries)).get(args.adapter, {})
    config = runs.canonical(meta, runs.Configuration(args.tags or runs.headline(meta).tags, args.checksum))
    try:
        runs.check_supported(args.adapter, meta, config)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    report = run_perf(
        args.adapter,
        args.python,
        Path(args.dataset),
        args.repeats,
        args.warmup,
        types,
        cores,
        args.scaling,
        config.tags,
        config.checksum,
    )
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2) + "\n")
    _print_perf(report)


def _perf_child(args: argparse.Namespace) -> None:
    from ais_bench import perf

    perf.pin(args.pin)
    if args.import_only:
        print(json.dumps(perf.child_import_only(args.adapter)))
    elif args.worker:
        perf.child_scaling_worker(args.adapter, Path(args.dataset))
    else:
        types = [int(t) for t in args.types.split(",")] if args.types else []
        measured = perf.child_measure(
            args.adapter, Path(args.dataset), args.repeats, args.warmup, types, args.tags, args.checksum
        )
        print(json.dumps(measured))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="ais-bench")
    commands = parser.add_subparsers(dest="command", required=True)
    gen = commands.add_parser("generate", help="Generate a synthetic dataset.")
    gen.add_argument("--profile", required=True, help="Path to a traffic profile TOML file.")
    gen.add_argument("--seed", type=int, required=True)
    gen.add_argument("--messages", type=int, required=True, help="Number of messages, not lines.")
    gen.add_argument("--id", required=True, help="Dataset ID, for example synthetic-v1.")
    gen.add_argument("--out", default="data", help="Output directory.")
    gen.set_defaults(handler=_generate)
    dec = commands.add_parser("decode", help="Run one adapter over a dataset and write its records.")
    dec.add_argument("--adapter", required=True)
    dec.add_argument("--dataset", required=True, help="Dataset path without the extension.")
    dec.add_argument("--out", help="Compressed records file. Needed unless --completeness is set.")
    dec.add_argument("--completeness", help="Also write the completeness counts, for a dataset with no golden file.")
    dec.add_argument("--accuracy", help="Accuracy result of the same run, for --completeness.")
    dec.set_defaults(handler=_decode)
    com = commands.add_parser(
        "completeness", help="Count the reference messages that a library decoded, for a dataset with no golden file."
    )
    com.add_argument("--dataset", required=True, help="Dataset path without the extension.")
    com.add_argument("--records", required=True, help="Records file, plain JSONL or zstd.")
    com.add_argument("--adapter", required=True, help="Run name, for example libais-py or marlin.")
    com.add_argument("--accuracy", help="The accuracy result of the run. It sets the message types out of scope.")
    com.add_argument("--cache", help="Directory that keeps the reference between runs. It holds no line content.")
    com.add_argument("--out", required=True)
    com.set_defaults(handler=_completeness)
    con = commands.add_parser(
        "consensus", help="Build a consensus golden file from the records of several runs, and score each run."
    )
    con.add_argument("--dataset", required=True, help="Dataset path without the extension.")
    con.add_argument("--records", action="append", required=True, metavar="RUN=FILE", help="Records of one run.")
    con.add_argument("--family", action="append", metavar="RUN=FAMILY", help="Set the decoder family of a run.")
    con.add_argument(
        "--out", help="Path prefix of the consensus golden file: <out>.consensus.jsonl.zst. Keep it local."
    )
    con.add_argument("--results", help="Directory for the aggregate result files (counts only).")
    con.add_argument("--truth", help="True golden file of a synthetic dataset. Adds a validation section.")
    con.add_argument("--cache", help="Directory that keeps the reference between runs.")
    con.add_argument("--min-families", type=int, default=3)
    con.add_argument("--max-dissent", type=int, default=1)
    con.set_defaults(handler=_consensus)
    sco = commands.add_parser("score", help="Score adapter records against the golden file.")
    sco.add_argument(
        "--dataset", help="Dataset path without the extension. The golden file is <dataset>.golden.jsonl.zst."
    )
    sco.add_argument("--golden", help="Another golden file, such as a consensus golden file, instead of --dataset.")
    sco.add_argument("--records", required=True)
    sco.add_argument("--out")
    sco.set_defaults(handler=_score)
    adv = commands.add_parser(
        "generate-adversarial", help="Generate a dataset of broken inputs with expected outcomes."
    )
    adv.add_argument("--profile", required=True)
    adv.add_argument("--seed", type=int, required=True)
    adv.add_argument("--per-mutation", type=int, required=True, help="Cases for each mutation.")
    adv.add_argument("--id", required=True)
    adv.add_argument("--out", default="data")
    adv.set_defaults(handler=_generate_adversarial)
    rcs = commands.add_parser("run-cases", help="Internal: decode cases and print one JSON line each.")
    rcs.add_argument("--adapter", required=True)
    rcs.add_argument("--dataset", required=True)
    rcs.add_argument("--start", type=int, default=0)
    rcs.set_defaults(handler=_run_cases)
    rob = commands.add_parser("robustness", help="Run adversarial cases against one adapter and score the outcomes.")
    rob.add_argument("--adapter", required=True)
    rob.add_argument(
        "--python", required=True, help="Python of the library environment, such as envs/pyais/bin/python."
    )
    rob.add_argument("--dataset", required=True)
    rob.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    rob.add_argument("--out")
    rob.set_defaults(handler=_robustness)
    des = commands.add_parser("describe", help="Print aggregate statistics of a dataset.")
    des.add_argument("--dataset", required=True)
    des.add_argument("--local", action="store_true", help="Do not hide small counts. For local use only.")
    des.add_argument("--out")
    des.set_defaults(handler=_describe)
    sit = commands.add_parser("site", help="Build the static results site.")
    sit.add_argument("--results", required=True)
    sit.add_argument("--libraries", default="libraries")
    sit.add_argument("--out", default="site")
    sit.set_defaults(handler=_site)
    mnt = commands.add_parser("maintenance", help="Fetch release dates from the package registries.")
    mnt.add_argument("--libraries", default="libraries")
    mnt.add_argument("--out", required=True, help="Path of maintenance.json, in the run directory.")
    mnt.add_argument("--results", help="Run directory with the perf reports (default: the directory of --out).")
    mnt.set_defaults(handler=_maintenance)
    vre = commands.add_parser("validate-results", help="Check the result files of one run.")
    vre.add_argument("--results", required=True)
    vre.add_argument(
        "--libraries", help="Library folder. Also report extra performance files that the run matrix expects."
    )
    vre.set_defaults(handler=_validate_results)
    mtx = commands.add_parser(
        "run-matrix",
        help="Print the configurations of a library as `<tags> <checksum>` lines (extras only by default).",
    )
    mtx.add_argument("--library", required=True)
    mtx.add_argument("--libraries", default="libraries")
    mtx.add_argument("--all", action="store_true", help="Include the headline configuration, first.")
    mtx.set_defaults(handler=_run_matrix)
    ver = commands.add_parser("verify", help="Check a dataset against its sidecar and an expected checksum.")
    ver.add_argument("--dataset", required=True)
    ver.add_argument("--expected-sha256")
    ver.set_defaults(handler=_verify)
    prf = commands.add_parser("perf", help="Measure the performance of one adapter.")
    prf.add_argument("--adapter", required=True)
    prf.add_argument("--python", required=True, help="Python of the library environment.")
    prf.add_argument("--dataset", required=True)
    prf.add_argument("--repeats", type=int, default=5)
    prf.add_argument("--warmup", type=int, default=1)
    prf.add_argument("--types", help="Comma-separated message types to measure on their own.")
    prf.add_argument("--cores", help="Comma-separated CPUs to use. The first one runs the single-process test.")
    prf.add_argument("--scaling", action="store_true", help="Also measure throughput with several processes.")
    prf.add_argument("--tags", choices=runs.TAGS, help="Default: the headline of the library.")
    prf.add_argument("--checksum", choices=runs.CHECKSUMS, default=runs.DEFAULT)
    prf.add_argument("--libraries", default="libraries", help="Folder with the library files (the run matrix).")
    prf.add_argument("--out")
    prf.set_defaults(handler=_perf)
    dch = commands.add_parser("decode-child", help="Internal: decode lines and write records.")
    dch.add_argument("--adapter", required=True)
    dch.add_argument("--dataset", required=True)
    dch.add_argument("--skip", type=int, default=0)
    dch.add_argument("--records", required=True)
    dch.add_argument("--progress", required=True)
    dch.set_defaults(handler=_decode_child)
    chd = commands.add_parser("perf-child", help="Internal: one measurement process.")
    chd.add_argument("--adapter", required=True)
    chd.add_argument("--dataset")
    chd.add_argument("--repeats", type=int, default=5)
    chd.add_argument("--warmup", type=int, default=1)
    chd.add_argument("--types")
    chd.add_argument("--tags", choices=runs.TAGS, default=runs.AS_IS)
    chd.add_argument("--checksum", choices=runs.CHECKSUMS, default=runs.DEFAULT)
    chd.add_argument("--pin", type=int)
    chd.add_argument("--import-only", action="store_true")
    chd.add_argument("--worker", action="store_true")
    chd.set_defaults(handler=_perf_child)
    args = parser.parse_args(argv)
    args.handler(args)


if __name__ == "__main__":
    main()
