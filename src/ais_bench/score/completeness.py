"""Completeness of a library on a dataset that has no golden file.

The neutral reader in `ais_bench.describe` gives the reference: the messages that a correct reader finds (valid
checksums, all fragments, and a payload that lacks at most trailing spare bits, see `MIN_BITS`), each
identified by the line number of its last fragment. A record counts as decoded when it has no error and is not
marked unsupported. The scorer then reports, for one run:

- completeness: decoded messages at reference lines, divided by all reference messages (see `all_reference`).
- missed: reference messages with no decoded record.
- overdecode: decoded records at lines that are not a reference message. Completeness and overdecode stay separate.

A message of a type that a library does not decode counts as missed, the same as on a dataset with a golden file.

The report also splits the reference by the types that the library decodes. A type is out of scope when the library
decoded none of the golden messages of that type in `synthetic-v1` (see `unsupported_types`). The keys
`reference_count`, `completeness`, and `missed` of the report hold the in-scope figures. They are information only:
no score uses them.
The scorer reads and writes counts only. It never writes a line.
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterable, Iterator
from pathlib import Path

import zstandard

from ais_bench.describe import checksum_fails, read_messages

SCHEMA_VERSION = 1
REFERENCE_VERSION = 2  # Changes when the rule for a reference message changes, so a cache of the old rule is not read.
# Bits that a payload needs to hold every field that is not a spare, by message type (ITU-R M.1371-5). A payload
# may lack the trailing spare bits and nothing else. Types 6, 8, 25, and 26 have a variable data tail, which can be
# empty, so only the fixed part counts. Type 24 needs 162 bits for part B and 160 for part A. A text field at the end
# of a message (types 12 and 14) needs only its first character. Type 5 follows the owner decision of the project:
# at least 418 bits, which lets the destination lose its last characters.
MIN_BITS = {
    1: 168, 2: 168, 3: 168, 4: 168, 5: 418, 6: 88, 7: 70, 8: 56, 9: 168, 10: 70, 11: 168, 12: 78, 13: 70,
    14: 46, 15: 88, 16: 92, 17: 80, 18: 168, 19: 308, 20: 70, 21: 271, 22: 145, 23: 154, 25: 40, 26: 60, 27: 95,
}  # fmt: skip
TYPE_24_PART_B_MIN_BITS, TYPE_24_PART_A_MIN_BITS = 162, 160
NOT_REFERENCE = 255
BAD_CHECKSUM = 254
LINE_KEY = b'{"line":'


def _open(path: Path) -> io.BufferedReader:
    stream = path.open("rb")
    if path.suffix == ".zst":
        return io.BufferedReader(zstandard.ZstdDecompressor().stream_reader(stream), 1 << 20)
    return io.BufferedReader(stream, 1 << 20)


def iter_dataset_lines(prefix: Path) -> Iterator[bytes]:
    """Yield the raw line of each input line of `<prefix>.nmea.zst`, one at a time."""
    with _open(Path(f"{prefix}.nmea.zst")) as stream:
        for entry in stream:
            yield entry.rstrip(b"\n").split(b"\t", 1)[1]


def _armor_value(char: str) -> int:
    value = ord(char) - 48
    return value - 8 if value > 40 else value


def has_all_fields(message) -> bool:
    """Return True when the payload of a message holds every field that is not a spare."""
    bits = 6 * message.payload_chars - message.fill_bits
    if message.type_id == 24:
        part = (_armor_value(message.payload[6]) >> 2) & 3
        return bits >= (TYPE_24_PART_B_MIN_BITS if part == 1 else TYPE_24_PART_A_MIN_BITS)
    return bits >= MIN_BITS.get(message.type_id, 0)


def build_reference(lines: Iterable[bytes], count: int) -> bytearray:
    """Return one byte for each 1-based line number (index 0 is unused).

    The byte is the message type for the last fragment of a reference message, BAD_CHECKSUM for a line that
    fails its checksum, and NOT_REFERENCE for any other line.
    """
    reference = bytearray([NOT_REFERENCE]) * (count + 1)
    current = [b""]

    def tracked() -> Iterator[bytes]:
        for line in lines:
            current[0] = line
            yield line

    for kind, value in read_messages(tracked()):  # type: ignore[arg-type]
        if kind == "message" and has_all_fields(value):
            reference[value.line_indexes[-1] + 1] = value.type_id
        elif kind == "malformed" and checksum_fails(current[0]):
            reference[value + 1] = BAD_CHECKSUM
    return reference


def load_reference(prefix: Path, count: int, cache: Path | None = None) -> bytearray:
    """Build the reference, or read it from `cache` when the cache holds one for this dataset."""
    if cache is not None and cache.exists():
        data = zstandard.ZstdDecompressor().decompress(cache.read_bytes(), max_output_size=count + 1)
        if len(data) == count + 1:
            return bytearray(data)
    reference = build_reference(iter_dataset_lines(prefix), count)
    if cache is not None:
        cache.write_bytes(zstandard.ZstdCompressor(level=3).compress(bytes(reference)))
    return reference


def iter_record_outcomes(path: Path) -> Iterator[tuple[int, str]]:
    """Yield (line, outcome) for each record. The outcome is `decoded`, `error`, or `unsupported`.

    The check reads the key after the line number, so it needs no JSON parser for most records.
    """
    with _open(path) as stream:
        for raw in stream:
            if not raw.startswith(LINE_KEY):
                continue
            end = raw.index(b",", 8) if b"," in raw[8:] else raw.index(b"}", 8)
            line = int(raw[8:end])
            if raw.startswith(b',"error":', end):
                yield line, "error"
            elif b',"unsupported":true' in raw:
                yield line, "unsupported"
            else:
                yield line, "decoded"


def unsupported_types(accuracy: dict) -> list[int]:
    """Return the message types that the library decoded none of in the synthetic accuracy result."""
    return sorted(int(t) for t, stats in accuracy["types"].items() if stats["golden"] and not stats["decoded"])


def all_reference(report: dict) -> dict:
    """Return the figures of a report over every reference message, whatever its type. The scores use these.

    `decoded`, `total`, `missed`, and `share`, plus `unsupported`: the reference messages of the types that the
    library does not decode. A report file holds the two parts of the reference apart, so this needs no new run.
    """
    unsupported = report.get("out_of_scope_count", 0)
    total = report.get("reference_total", report["reference_count"] + unsupported)
    decoded = report["correct_decoded"] + report.get("decoded_out_of_scope", 0)
    return {
        "decoded": decoded,
        "total": total,
        "missed": total - decoded,
        "share": decoded / total if total else 0.0,
        "unsupported": unsupported,
    }


def completeness(reference: bytearray, outcomes: Iterable[tuple[int, str]], out_of_scope: Iterable[int] = ()) -> dict:
    """Return the counts of one run on one dataset."""
    skipped = set(out_of_scope)
    seen = bytearray(len(reference))
    totals = {"records": 0, "decoded": 0, "error": 0, "unsupported": 0}
    correct = out_of_scope_decoded = 0
    overdecode = {"bad_checksum": 0, "other": 0}
    for line, outcome in outcomes:
        totals["records"] += 1
        totals[outcome] += 1
        if outcome != "decoded":
            continue
        kind = reference[line] if 0 < line < len(reference) else NOT_REFERENCE
        if kind >= BAD_CHECKSUM:
            overdecode["bad_checksum" if kind == BAD_CHECKSUM else "other"] += 1
        elif not seen[line]:
            seen[line] = 1
            if kind in skipped:
                out_of_scope_decoded += 1
            else:
                correct += 1
    in_scope = out_of_scope_count = 0
    for kind in reference:
        if kind < BAD_CHECKSUM:
            if kind in skipped:
                out_of_scope_count += 1
            else:
                in_scope += 1
    return {
        "schema": SCHEMA_VERSION,
        "reference_total": in_scope + out_of_scope_count,
        "out_of_scope_types": sorted(skipped),
        "out_of_scope_count": out_of_scope_count,
        "reference_count": in_scope,
        "correct_decoded": correct,
        "completeness": round(correct / in_scope, 6) if in_scope else 0.0,
        "missed": in_scope - correct,
        "overdecode": {"total": sum(overdecode.values()), **overdecode},
        "decoded_out_of_scope": out_of_scope_decoded,
        "records": totals["records"],
        "decoded_records": totals["decoded"],
        "error_records": totals["error"],
        "unsupported_records": totals["unsupported"],
    }


def run_report(
    prefix: Path, records: Path, adapter: str, accuracy: Path | None = None, cache_dir: Path | None = None
) -> dict:
    """Read the dataset and the records file, and return the report of one run.

    `cache_dir` keeps the reference between runs. The cache holds message types by line number, no line content.
    """
    from ais_bench.dataset_io import read_sidecar

    sidecar = read_sidecar(prefix)
    name = f"{sidecar['id']}.{sidecar['sha256'][:12]}.{REFERENCE_VERSION}.reference.zst"
    cache = cache_dir / name if cache_dir else None
    reference = load_reference(prefix, sidecar["lines"], cache)
    skipped = unsupported_types(json.loads(accuracy.read_text())) if accuracy else []
    report = completeness(reference, iter_record_outcomes(records), skipped)
    return {"adapter": adapter, "dataset": sidecar["id"], **report}
