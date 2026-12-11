"""Build the `vernon-2016` dataset from the public Vernon receiver logs.

Run: uv run python datasets/vernon-2016/convert.py --out data [--cache raw]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ais_bench.ingest import write_dataset

RECIPE = json.loads((Path(__file__).parent / "recipe.json").read_text())
PARIS = ZoneInfo("Europe/Paris")


def fetch(name: str, cache: Path) -> bytes:
    path = cache / name
    if not path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(
            RECIPE["base_url"].format(commit=RECIPE["commit"], name=name), timeout=120
        ) as reply:
            path.write_bytes(reply.read())
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != RECIPE["raw_sha256"][name]:
        raise SystemExit(f"{name}: sha256 {actual} differs from the recipe. Delete {path} and try again.")
    return data


def convert(raw: bytes) -> list[tuple[int, bytes]]:
    """Turn `YYYY-MM-DD HH:MM:SS, !AIVDM...` lines into (epoch ms, raw line) pairs."""
    lines = []
    for row in raw.split(b"\n"):
        row = row.rstrip(b"\r")
        if not row:
            continue
        stamp, _, sentence = row.partition(b", ")
        local = datetime.strptime(stamp.decode("ascii"), "%Y-%m-%d %H:%M:%S").replace(tzinfo=PARIS)
        lines.append((int(local.timestamp()) * 1000, sentence))
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--cache", default="raw/vernon-2016")
    args = parser.parse_args()
    timed_lines = []
    for name in RECIPE["files"]:
        timed_lines += convert(fetch(name, Path(args.cache)))
    sidecar = write_dataset(timed_lines, Path(args.out), RECIPE["id"], "public", RECIPE["license"], RECIPE["source"])
    if sidecar["sha256"] != RECIPE["sha256"]:
        raise SystemExit(f"dataset sha256 {sidecar['sha256']} differs from the recipe {RECIPE['sha256']}")
    print(f"{RECIPE['id']}: {sidecar['lines']} lines, sha256 matches the recipe")


if __name__ == "__main__":
    main()
