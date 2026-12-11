"""Read datasets in the common format."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import zstandard


def _read_bytes(path: Path) -> bytes:
    with path.open("rb") as stream:
        return zstandard.ZstdDecompressor().stream_reader(stream).read()


def _read_text(path: Path) -> str:
    return _read_bytes(path).decode("ascii")


def read_timed_lines(prefix: Path) -> list[tuple[int, bytes]]:
    """Return (receive time in milliseconds, raw line) for each line of `<prefix>.nmea.zst`.

    Lines end at a newline byte only. A raw line can hold any other byte.
    """
    data = _read_bytes(Path(f"{prefix}.nmea.zst"))
    pairs = (line.split(b"\t", 1) for line in data.split(b"\n")[:-1])
    return [(int(time), raw) for time, raw in pairs]


def read_lines(prefix: Path) -> list[bytes]:
    """Return the raw input lines of `<prefix>.nmea.zst`, without the receive time."""
    return [raw for _, raw in read_timed_lines(prefix)]


def read_cases(prefix: Path) -> list[dict]:
    return list(read_records(Path(f"{prefix}.cases.jsonl.zst")))


def read_golden(prefix: Path) -> Iterator[dict]:
    for line in _read_text(Path(f"{prefix}.golden.jsonl.zst")).splitlines():
        yield json.loads(line)


def read_sidecar(prefix: Path) -> dict:
    return json.loads(Path(f"{prefix}.json").read_text())


def read_records(path: Path) -> Iterator[dict]:
    for line in _read_text(path).splitlines():
        yield json.loads(line)
