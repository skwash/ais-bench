"""Command line entry point."""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import zstandard

from ais_bench.dataset_io import read_golden, read_lines, read_records, read_sidecar
from ais_bench.generator.dataset import generate
from ais_bench.generator.profile import load_profile
from ais_bench.score.accuracy import score


def _generate(args: argparse.Namespace) -> None:
    profile_path = Path(args.profile)
    profile = load_profile(profile_path)
    digest = hashlib.sha256(profile_path.read_bytes()).hexdigest()
    sidecar = generate(profile, args.seed, args.messages, Path(args.out), args.id, digest)
    print(f"{sidecar['id']}: {sidecar['lines']} lines, sha256 {sidecar['sha256']}")


def _decode(args: argparse.Namespace) -> None:
    from ais_bench.adapters import load_adapter

    adapter = load_adapter(args.adapter)
    lines = read_lines(Path(args.dataset))
    started = time.perf_counter()
    records = [adapter.record(number, native) for number, native in adapter.parse(lines)]
    elapsed = time.perf_counter() - started
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(json.dumps(record, separators=(",", ":")) + "\n" for record in records)
    out.write_bytes(zstandard.ZstdCompressor(level=9).compress(body.encode("ascii")))
    meta = {
        "adapter": adapter.name,
        "version": adapter.version(),
        "dataset": read_sidecar(Path(args.dataset))["id"],
        "records": len(records),
        "seconds": round(elapsed, 3),
    }
    Path(f"{out}.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"{adapter.name} {meta['version']}: {len(records)} records in {elapsed:.1f}s")


def _score(args: argparse.Namespace) -> None:
    report = score(read_golden(Path(args.dataset)), read_records(Path(args.records)))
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
    dec.add_argument("--out", required=True)
    dec.set_defaults(handler=_decode)
    sco = commands.add_parser("score", help="Score adapter records against the golden file.")
    sco.add_argument("--dataset", required=True)
    sco.add_argument("--records", required=True)
    sco.add_argument("--out")
    sco.set_defaults(handler=_score)
    args = parser.parse_args(argv)
    args.handler(args)


if __name__ == "__main__":
    main()
