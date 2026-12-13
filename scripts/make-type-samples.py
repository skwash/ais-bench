#!/usr/bin/env python3
"""Write type-samples.json for the site: sample messages of each type and what each library returned for them.

Run it after a benchmark run, so the records files in --records-dir are current. It reads only the synthetic dataset
and the records of the libraries. It starts no library.

  PYTHONPATH=src python scripts/make-type-samples.py --out results/<run>/type-samples.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ais_bench.type_samples import build_samples


def records_path(name: str, records_dir: Path, dataset: str) -> Path | None:
    """Find the records file that the benchmark wrote for a library."""
    for candidate in (
        records_dir / f"{name}.zst",
        records_dir / "native" / dataset / f"{name}.zst",
        records_dir / "node" / f"{name}.records.zst",
    ):
        if candidate.exists():
            return candidate
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", default="datasets/synthetic-v1/synthetic-v1", help="Dataset prefix.")
    parser.add_argument("--records-dir", default="data/records")
    parser.add_argument("--libraries", default="libraries")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    dataset = Path(args.dataset).name
    names = [path.stem for path in sorted(Path(args.libraries).glob("*.toml"))]
    found = {name: records_path(name, Path(args.records_dir), dataset) for name in names}
    paths = {name: path for name, path in found.items() if path is not None}
    for name in sorted(set(names) - set(paths)):
        print(f"no records for {name}: the site shows no output for it")
    document = build_samples(Path(args.dataset), paths)
    out = Path(args.out)
    out.write_text(json.dumps(document, separators=(",", ":")) + "\n")
    count = sum(len(samples) for samples in document["types"].values())
    print(f"{out}: {count} samples, {len(paths)} libraries, {out.stat().st_size} bytes")


if __name__ == "__main__":
    main()
