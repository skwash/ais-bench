"""Read datasets in the common format."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import zstandard


def _read_text(path: Path) -> str:
    with path.open("rb") as stream:
        return zstandard.ZstdDecompressor().stream_reader(stream).read().decode("ascii")


def read_lines(prefix: Path) -> list[bytes]:
    """Return the raw input lines of `<prefix>.nmea.zst`, without the receive time."""
    text = _read_text(Path(f"{prefix}.nmea.zst"))
    return [line.split("\t", 1)[1].encode("ascii") for line in text.splitlines()]


def read_golden(prefix: Path) -> Iterator[dict]:
    for line in _read_text(Path(f"{prefix}.golden.jsonl.zst")).splitlines():
        yield json.loads(line)


def read_sidecar(prefix: Path) -> dict:
    return json.loads(Path(f"{prefix}.json").read_text())


def read_records(path: Path) -> Iterator[dict]:
    for line in _read_text(path).splitlines():
        yield json.loads(line)
