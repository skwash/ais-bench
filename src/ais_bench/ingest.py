"""Write and verify datasets that come from outside the generator."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

import zstandard

from ais_bench.dataset_io import read_sidecar, read_timed_lines
from ais_bench.describe import describe

ZSTD_LEVEL = 19


def encode_timed_lines(timed_lines: Sequence[tuple[int, bytes]]) -> bytes:
    return b"".join(b"%d\t%s\n" % (time, raw) for time, raw in timed_lines)


def write_dataset(
    timed_lines: Sequence[tuple[int, bytes]], out_dir: Path, dataset_id: str, visibility: str, license: str, source: str
) -> dict:
    """Write `<id>.nmea.zst` and `<id>.json` to `out_dir`. Return the sidecar."""
    data = encode_timed_lines(timed_lines)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{dataset_id}.nmea.zst").write_bytes(zstandard.ZstdCompressor(level=ZSTD_LEVEL).compress(data))
    counts = describe(timed_lines, public=False)["message_counts"]
    sidecar = {
        "id": dataset_id,
        "visibility": visibility,
        "license": license,
        "source": source,
        "lines": len(timed_lines),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "message_counts": counts,
    }
    (out_dir / f"{dataset_id}.json").write_text(json.dumps(sidecar, indent=2) + "\n")
    return sidecar


def _read_all(path: Path) -> bytes:
    with path.open("rb") as stream:
        return zstandard.ZstdDecompressor().stream_reader(stream).read()


def verify(prefix: Path, expected_sha256: str | None = None) -> list[str]:
    """Return the problems found. The data must match its sidecar and, when given, the expected checksum."""
    sidecar = read_sidecar(prefix)
    data = encode_timed_lines(read_timed_lines(prefix))
    actual = hashlib.sha256(data).hexdigest()
    problems = []
    if actual != sidecar["sha256"]:
        problems.append(f"data sha256 {actual} differs from the sidecar {sidecar['sha256']}")
    if "bytes" in sidecar and len(data) != sidecar["bytes"]:
        problems.append(f"data has {len(data)} bytes, the sidecar says {sidecar['bytes']}")
    if expected_sha256 and actual != expected_sha256:
        problems.append(f"data sha256 {actual} differs from the expected {expected_sha256}")
    for key, suffix in (("golden_sha256", "golden.jsonl.zst"), ("cases_sha256", "cases.jsonl.zst")):
        if key in sidecar:
            digest = hashlib.sha256(_read_all(Path(f"{prefix}.{suffix}"))).hexdigest()
            if digest != sidecar[key]:
                problems.append(f"{suffix} sha256 {digest} differs from the sidecar {sidecar[key]}")
    return problems
