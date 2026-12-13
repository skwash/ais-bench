"""Pick sample messages of each type from the synthetic dataset, and add what each library returned for them.

`scripts/make-type-samples.py` calls `build_samples` after a benchmark run and writes the result to
`results/<run>/type-samples.json`. The site reads that file. The samples come only from the committed synthetic
dataset. The library outputs come from the per-run records files, so the site build needs no library.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path

from ais_bench.dataset_io import read_golden, read_lines, read_records, read_sidecar
from ais_bench.score.accuracy import CRASH_MODULE, compare_fields

SCHEMA_VERSION = 1
SAMPLES_PER_TYPE = 3
SAMPLES_DATASET = "synthetic-v1"
SENTENCE = re.compile(rb"![A-Z]{2}(?:VDM|VDO),(\d+),(\d+),([^,]*),([^,]*),")
FRAGMENT_WINDOW = 200  # Fragments of other messages can sit between the fragments of one message.


def _sentence(raw: bytes) -> tuple[int, int, bytes, bytes] | None:
    match = SENTENCE.search(raw)
    return (int(match.group(1)), int(match.group(2)), match.group(3), match.group(4)) if match else None


def fragment_lines(lines: list[bytes], line: int) -> list[int] | None:
    """Return the 1-based numbers of the lines that make the message that ends at `line`.

    A message qualifies when every earlier fragment is the nearest line before it with the same fragment count,
    fragment number, sequence ID, and channel.
    """
    last = _sentence(lines[line - 1])
    if last is None or last[1] != last[0]:
        return None
    count = last[0]
    numbers = [line]
    for position in range(count - 1, 0, -1):
        for number in range(numbers[0] - 1, max(0, line - FRAGMENT_WINDOW), -1):
            sentence = _sentence(lines[number - 1])
            if sentence == (count, position, last[2], last[3]):
                numbers.insert(0, number)
                break
        else:
            return None
    return numbers


def select_samples(
    lines: list[bytes], golden: Iterable[dict], per_type: int = SAMPLES_PER_TYPE
) -> dict[int, list[dict]]:
    """Choose a few golden messages of each type, in a fixed order.

    The choice covers, in this order: the first message, the first multipart message, the first message of another
    layout, and the first message with a tag block. The result has at most `per_type` samples per type, sorted by line.
    """
    first: dict[int, dict] = {}
    multipart: dict[int, tuple[dict, list[int]]] = {}
    other_layout: dict[int, dict] = {}
    tagged: dict[int, dict] = {}
    for expected in golden:
        type_id, line = expected["message_type"], expected["line"]
        first.setdefault(type_id, expected)
        if type_id not in other_layout and expected["layout"] != first[type_id]["layout"]:
            other_layout[type_id] = expected
        if type_id not in multipart:
            numbers = fragment_lines(lines, line)
            if numbers:
                multipart[type_id] = (expected, numbers)
        if type_id not in tagged and lines[line - 1].startswith(b"\\"):
            tagged[type_id] = expected
    chosen: dict[int, list[dict]] = {}
    for type_id, head in first.items():
        picks = [head]
        for candidate in (
            multipart.get(type_id, (None,))[0],
            other_layout.get(type_id),
            tagged.get(type_id),
        ):
            if candidate is not None and candidate["line"] not in {p["line"] for p in picks} and len(picks) < per_type:
                picks.append(candidate)
        chosen[type_id] = sorted(picks, key=lambda golden_record: golden_record["line"])
    return chosen


def library_outcome(expected: dict, record: dict | None) -> dict:
    """Describe what one library returned for one golden message."""
    if record is None:
        return {"outcome": "missing"}
    if record.get("error_module") == CRASH_MODULE:
        return {"outcome": "crash", "error": record["error"]}
    if "error" in record:
        return {"outcome": "error", "error": record["error"]}
    body = {key: value for key, value in record.items() if key != "line"}
    if record.get("message_type") != expected["message_type"]:
        return {"outcome": "wrong_type", "record": body}
    if record.get("unsupported"):
        return {"outcome": "unsupported", "record": body}
    return {"outcome": "decoded", "record": body, "fields": compare_fields(expected, record)}


def _wanted_records(path: Path, wanted: set[int]) -> dict[int, dict]:
    found: dict[int, dict] = {}
    for record in read_records(path):
        if record["line"] in wanted:
            found.setdefault(record["line"], record)
    return found


def build_samples(prefix: Path, library_records: Mapping[str, Path]) -> dict:
    """Return the samples document for the dataset at `prefix` and the records files of the libraries."""
    sidecar = read_sidecar(prefix)
    if sidecar["id"] != SAMPLES_DATASET or sidecar["visibility"] != "synthetic":
        raise SystemExit(f"type samples come only from the synthetic dataset, not {sidecar['id']}")
    lines = read_lines(prefix)
    chosen = select_samples(lines, read_golden(prefix))
    wanted = {expected["line"] for samples in chosen.values() for expected in samples}
    records = {name: _wanted_records(path, wanted) for name, path in sorted(library_records.items())}
    types: dict[str, list[dict]] = defaultdict(list)
    for type_id in sorted(chosen):
        for expected in chosen[type_id]:
            numbers = fragment_lines(lines, expected["line"]) or [expected["line"]]
            types[str(type_id)].append(
                {
                    "line": expected["line"],
                    "raw": [lines[number - 1].decode("ascii") for number in numbers],
                    "layout": expected["layout"],
                    "golden": {k: v for k, v in expected.items() if k not in ("line", "layout")},
                    "libraries": {
                        name: library_outcome(expected, found.get(expected["line"])) for name, found in records.items()
                    },
                }
            )
    return {
        "schema": SCHEMA_VERSION,
        "dataset": SAMPLES_DATASET,
        "dataset_sha256": sidecar["sha256"],
        "types": dict(types),
    }
