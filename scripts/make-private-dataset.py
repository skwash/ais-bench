"""Build a private dataset from JSON-lines objects that hold raw AIS messages.

Each source line is a JSON object with `metadata.received_at` and a `data` string.
The `data` string is the raw line: an optional NMEA tag block and then the sentence.
The script keeps every line whose receive time falls in a window. A window is
half-open: [start, end). The source is an object-store URI (read with the gcloud CLI)
or a local directory. Pass the source only on the command line. Do not write it
in a tracked file.

Run: uv run python scripts/make-private-dataset.py --source URI --id private-a \
        --window 2026-01-01T04:00:00Z 2026-01-01T05:00:00Z --out data

The script writes `<id>.nmea.zst` and `<id>.json` (aggregates only), and
`<id>.recipe.json` (source, object hashes, windows). Keep the recipe private.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from ais_bench import ingest
from ais_bench.describe import SENTENCE, _checksum_ok, describe, read_messages, split_tag_block
from ais_bench.ingest import write_dataset

REMOTE_SCHEME = "g" + "s"
EDGE_SECONDS = 60
SLACK_SECONDS = 300
RECEIVED_KEY = b'"received_at":"'
WORKERS = 4


@dataclass(frozen=True)
class SourceObject:
    name: str
    updated: float
    info: dict


class Source:
    """Objects under an object-store URI prefix or in a local directory."""

    def __init__(self, uri: str):
        self.uri = uri.rstrip("/")
        self.remote = uri.startswith(REMOTE_SCHEME + "://")

    def objects(self) -> list[SourceObject]:
        if not self.remote:
            files = sorted(Path(self.uri).glob("*.json"), key=_offset)
            return [SourceObject(f.name, f.stat().st_mtime, {"size": f.stat().st_size}) for f in files]
        out = subprocess.run(["gcloud", "storage", "ls", "--json", f"{self.uri}/*"], capture_output=True, check=True)
        found = []
        for entry in json.loads(out.stdout):
            meta = entry["metadata"]
            name = meta["name"].rsplit("/", 1)[-1]
            if name.endswith(".json"):
                updated = datetime.fromisoformat(meta["updated"]).timestamp()
                info = {key: meta.get(key) for key in ("size", "generation", "md5Hash", "crc32c")}
                found.append(SourceObject(name, updated, info))
        return sorted(found, key=lambda o: _offset(Path(o.name)))

    def stream(self, name: str):
        """Yield the lines of one object. Fall back to a scratch copy when streaming fails."""
        if not self.remote:
            with (Path(self.uri) / name).open("rb") as handle:
                yield from handle
            return
        lines = []
        proc = subprocess.Popen(["gcloud", "storage", "cat", f"{self.uri}/{name}"], stdout=subprocess.PIPE)
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                lines.append(line)
        finally:
            proc.stdout.close()
        if proc.wait() == 0:
            yield from lines
            return
        lines.clear()
        scratch = Path(tempfile.mkdtemp(prefix="private-dataset-", dir="/tmp"))
        try:
            subprocess.run(["gcloud", "storage", "cp", f"{self.uri}/{name}", str(scratch / "object")], check=True)
            with (scratch / "object").open("rb") as handle:
                yield from handle
        finally:
            shutil.rmtree(scratch, ignore_errors=True)


def _offset(path: Path) -> int:
    """First Kafka offset in a name like `prefix+0+<offset>.json`."""
    return int(path.stem.rsplit("+", 1)[-1])


def parse_instant(text: str) -> int:
    return int(datetime.fromisoformat(text).astimezone(UTC).timestamp() * 1000)


def received_ms(line: bytes, cache: dict[bytes, int]) -> int | None:
    """Return the receive time of a source line in epoch milliseconds, or None when it has none."""
    start = line.find(RECEIVED_KEY)
    if start < 0:
        try:
            stamp = json.loads(line)["metadata"]["received_at"].encode("ascii")
        except (ValueError, KeyError, TypeError):
            return None
    else:
        start += len(RECEIVED_KEY)
        stamp = line[start : line.find(b'"', start)]
    whole = cache.get(stamp[:19])
    if whole is None:
        try:
            whole = int(datetime.fromisoformat(stamp[:19].decode("ascii")).replace(tzinfo=UTC).timestamp())
        except ValueError:
            return None
        cache[stamp[:19]] = whole
    fraction = stamp[19:].rstrip(b"Z")
    millis = int((fraction[1:4] + b"000")[:3]) if fraction.startswith(b".") else 0
    return whole * 1000 + millis


def select_objects(objects: list[SourceObject], windows: list[tuple[int, int]]) -> list[SourceObject]:
    """Pick the objects that can hold lines of a window.

    An object closes at its update time and holds the lines written before it. A
    slack keeps lines that arrive a little out of order.
    """
    chosen = []
    for i, obj in enumerate(objects):
        previous = objects[i - 1].updated if i else float("-inf")
        for start, end in windows:
            if obj.updated >= start / 1000 - SLACK_SECONDS and previous < end / 1000 + SLACK_SECONDS:
                chosen.append(obj)
                break
    return chosen


def scan_object(source: Source, name: str, windows: list[tuple[int, int]]) -> dict:
    """Return per-window lines, and counts, for one object. Order within the object is kept."""
    cache: dict[bytes, int] = {}
    kept: list[list[tuple[int, bytes]]] = [[] for _ in windows]
    stats = Counter()
    for line in source.stream(name):
        stats["source_lines"] += 1
        millis = received_ms(line, cache)
        if millis is None:
            stats["unreadable"] += 1
            continue
        for index, (start, end) in enumerate(windows):
            if start <= millis < end:
                try:
                    data = json.loads(line)["data"]
                except (ValueError, KeyError, TypeError):
                    stats["unreadable"] += 1
                    break
                raw = data.encode("utf-8") if isinstance(data, str) else b""
                if not raw or b"\n" in raw:
                    stats["unusable_data"] += 1
                    break
                kept[index].append((millis, raw))
                break
    return {"name": name, "kept": kept, "stats": dict(stats)}


def edge_orphans(lines: list[tuple[int, bytes]], start: int, end: int) -> dict:
    """Count multipart fragments that have no partner inside the window."""
    raws = [raw for _, raw in lines]
    covered: set[int] = set()
    orphans: list[int] = []
    for kind, value in read_messages(raws):
        if kind == "message":
            covered.update(value.line_indexes)
        elif kind == "orphan":
            orphans.append(value)
    unfinished = []
    for index, raw in enumerate(raws):
        match = SENTENCE.match(split_tag_block(raw)[1])
        if match and int(match.group(1)) > 1 and match.group(2) == b"1" and index not in covered:
            if _checksum_ok(split_tag_block(raw)[1]):
                unfinished.append(index)
    edge = EDGE_SECONDS * 1000
    return {
        "orphan_later_fragments": len(orphans),
        "orphan_later_fragments_first_seconds": sum(lines[i][0] < start + edge for i in orphans),
        "unfinished_first_fragments": len(unfinished),
        "unfinished_first_fragments_last_seconds": sum(lines[i][0] >= end - edge for i in unfinished),
        "edge_seconds": EDGE_SECONDS,
    }


def tag_block_sources(lines: list[tuple[int, bytes]]) -> dict:
    """Count lines by tag-block source. Source names stay out of the result, so it holds ranked counts only."""
    counts: Counter = Counter()
    untagged = unnamed = 0
    for _, raw in lines:
        tag, _ = split_tag_block(raw)
        if tag is None:
            untagged += 1
            continue
        found = [f[2:] for f in tag.split(b"*")[0].split(b",") if f.startswith(b"s:")]
        if found:
            counts[found[0]] += 1
        else:
            unnamed += 1
    return {
        "no_tag_block_lines": untagged,
        "tag_block_without_source_lines": unnamed,
        "distinct_sources": len(counts),
        "ranked_line_counts": sorted(counts.values(), reverse=True),
    }


def build(source: Source, windows: list[tuple[int, int]], dataset_id: str, out: Path, description: str) -> dict:
    objects = select_objects(source.objects(), windows)
    per_window: list[list[tuple[int, bytes]]] = [[] for _ in windows]
    recipe_objects = []
    with ThreadPoolExecutor(WORKERS) as pool:
        for result in pool.map(lambda o: scan_object(source, o.name, windows), objects):
            obj = next(o for o in objects if o.name == result["name"])
            for index, kept in enumerate(result["kept"]):
                per_window[index].extend(kept)
            recipe_objects.append(
                {"name": obj.name, **obj.info, "lines_per_window": [len(k) for k in result["kept"]], **result["stats"]}
            )
    timed_lines = [pair for lines in per_window for pair in lines]
    sidecar = write_dataset(timed_lines, out, dataset_id, "private", "restricted", description)
    window_stats = []
    for (start, end), lines in zip(windows, per_window, strict=True):
        times = [t for t, _ in lines]
        window_stats.append(
            {
                "lines": len(lines),
                "out_of_order_lines": sum(b < a for a, b in zip(times, times[1:], strict=False)),
                **edge_orphans(lines, start, end),
            }
        )
    stats = describe(timed_lines, public=False)
    sidecar.update(
        {
            "windows": window_stats,
            "multipart_message_share": stats["multipart_message_share"],
            "tag_block_line_share": stats["tag_block_line_share"],
            "tag_block_sources": tag_block_sources(timed_lines),
        }
    )
    (out / f"{dataset_id}.json").write_text(json.dumps(sidecar, indent=2) + "\n")
    recipe = {
        "source": source.uri,
        "windows": [
            [datetime.fromtimestamp(s / 1000, UTC).isoformat(), datetime.fromtimestamp(e / 1000, UTC).isoformat()]
            for s, e in windows
        ],
        "objects": recipe_objects,
        "tool": f"ais-bench {version('ais-bench')}",
        "sha256": sidecar["sha256"],
        "lines": sidecar["lines"],
    }
    (out / f"{dataset_id}.recipe.json").write_text(json.dumps(recipe, indent=2) + "\n")
    return sidecar


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", required=True, help="object-store URI or local directory of JSON-lines objects")
    parser.add_argument("--window", nargs=2, metavar=("START", "END"), action="append", required=True)
    parser.add_argument("--id", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument(
        "--zstd-level", type=int, default=10, help="Compression level. The data hash does not depend on it."
    )
    parser.add_argument("--description", default="Commercial global AIS, {n} time windows")
    args = parser.parse_args()
    ingest.ZSTD_LEVEL = args.zstd_level
    windows = [(parse_instant(s), parse_instant(e)) for s, e in args.window]
    sidecar = build(Source(args.source), windows, args.id, Path(args.out), args.description.format(n=len(windows)))
    print(f"{args.id}: {sidecar['lines']} lines, sha256 {sidecar['sha256']}", file=sys.stderr)


if __name__ == "__main__":
    main()
