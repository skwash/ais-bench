"""Remove NMEA tag blocks from raw lines, for the runs with `tags = stripped` (see `ais_bench/runs.py`).

The rule is the one of the native reassemblers (`native/libais`, `native/marlin`) and of the Node harness
(`harnesses/node/lib/tagblock.mjs`): a line that starts with a backslash loses everything up to the next backslash.
The sentence after the tag block is not changed, so it keeps its own checksum. A line with no closing backslash is
not changed.
"""

from __future__ import annotations

from collections.abc import Iterable

BACKSLASH = 0x5C


def strip_tag_block(line: bytes) -> bytes:
    if not line or line[0] != BACKSLASH:
        return line
    close = line.find(b"\\", 1)
    return line if close == -1 else line[close + 1 :]


def strip_tag_blocks(lines: Iterable[bytes]) -> list[bytes]:
    return [strip_tag_block(line) for line in lines]
