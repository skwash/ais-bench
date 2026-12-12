"""Describe a dataset with aggregate statistics only.

The reader is neutral: it does not use any library under test. It reads the
sentence framing and the first bits of the payload, which is enough for the
message type and the MMSI. The output holds counts and distributions. It never
holds a message, an MMSI, a position, or a receiver name.
"""

from __future__ import annotations

import re
from collections import Counter, deque
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import quantiles

MIN_PUBLIC_COUNT = 10
DUPLICATE_WINDOW = 2000
SENTENCE = re.compile(rb"^[!$][A-Z]{2}VD[MO],(\d),(\d),(\d?),([AB12]?),([^,]*),(\d)\*([0-9A-Fa-f]{2})")
TYPE_BITS = 6
MMSI_START, MMSI_BITS = 8, 30


@dataclass(slots=True)
class Message:
    type_id: int
    mmsi: int
    payload_chars: int
    first_index: int
    line_indexes: list[int]
    payload: str
    channel: str
    fill_bits: int = 0


def _armor_value(char: int) -> int:
    value = char - 48
    return value - 8 if value > 40 else value


def _header(payload: str) -> tuple[int, int] | None:
    """Return (type, MMSI) from the first 38 bits, or None if the payload is too short or invalid."""
    if len(payload) < 7:
        return None
    try:
        values = [_armor_value(ord(c)) for c in payload[:7]]
    except TypeError:
        return None
    if any(not 0 <= v < 64 for v in values):
        return None
    bits = "".join(format(v, "06b") for v in values)
    return int(bits[:TYPE_BITS], 2), int(bits[MMSI_START : MMSI_START + MMSI_BITS], 2)


def _checksum_ok(sentence: bytes) -> bool:
    body, _, given = sentence[1:].partition(b"*")
    value = 0
    for byte in body:
        value ^= byte
    return f"{value:02X}".encode() == given[:2].upper()


def checksum_fails(line: bytes) -> bool:
    """Return True when the line holds an AIS sentence whose checksum is wrong."""
    sentence = split_tag_block(line)[1]
    return SENTENCE.match(sentence) is not None and not _checksum_ok(sentence)


def split_tag_block(line: bytes) -> tuple[bytes | None, bytes]:
    """Return (tag block body, sentence). The tag block body is None when the line has none."""
    if line.startswith(b"\\"):
        end = line.find(b"\\", 1)
        if end > 0:
            return line[1:end], line[end + 1 :]
    return None, line


def read_messages(lines: Sequence[bytes]):
    """Yield messages and, for lines that are not part of a message, a (kind, index) event.

    Events: ("message", Message), ("malformed", index), ("non_ais", index), ("orphan", index).
    """
    pending: dict[str, tuple[int, int, list[str], list[int]]] = {}
    for index, line in enumerate(lines):
        _, sentence = split_tag_block(line)
        match = SENTENCE.match(sentence)
        if not match:
            kind = "malformed" if (b"VDM" in line or b"VDO" in line) else "non_ais"
            yield kind, index
            continue
        total, number, sequence, channel, payload, _pad, _ = match.groups()
        if not _checksum_ok(sentence):
            yield "malformed", index
            continue
        total, number = int(total), int(number)
        text = payload.decode("ascii", "replace")
        if total == 1:
            yield from _finish([text], [index], index, channel.decode(), int(_pad))
            continue
        key = sequence.decode()
        if number == 1:
            pending[key] = (total, 2, [text], [index])
            continue
        state = pending.get(key)
        if state is None or state[0] != total or state[1] != number:
            yield "orphan", index
            continue
        _, _, payloads, indexes = state
        payloads.append(text)
        indexes.append(index)
        if number == total:
            del pending[key]
            yield from _finish(payloads, indexes, index, channel.decode(), int(_pad))
        else:
            pending[key] = (total, number + 1, payloads, indexes)


def _finish(payloads: list[str], indexes: list[int], index: int, channel: str, fill_bits: int):
    joined = "".join(payloads)
    header = _header(joined)
    if header is None:
        for i in indexes:
            yield "malformed", i
        return
    yield "message", Message(header[0], header[1], len(joined), indexes[0], indexes, joined, channel, fill_bits)


def message_types_by_line(lines: Sequence[bytes]) -> list[int | None]:
    """Return the message type that each line belongs to, or None for a line that is not part of a message."""
    types: list[int | None] = [None] * len(lines)
    for kind, value in read_messages(lines):
        if kind == "message":
            for i in value.line_indexes:
                types[i] = value.type_id
    return types


def suppress(count: int, minimum: int = MIN_PUBLIC_COUNT) -> int | str:
    """Hide a small count, so a rare cell cannot point at one vessel."""
    return count if count >= minimum else f"<{minimum}"


def _share(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


def _percentiles(values: list[int]) -> dict:
    if len(values) < 2:
        return {"p50": values[0] if values else 0, "p90": values[0] if values else 0, "max": values[0] if values else 0}
    cuts = quantiles(values, n=100, method="inclusive")
    return {"p50": round(cuts[49]), "p90": round(cuts[89]), "max": max(values)}


def describe(timed_lines: Sequence[tuple[int, bytes]], public: bool = True) -> dict:
    """Return aggregate statistics. With `public`, counts below the minimum are hidden."""
    times = [t for t, _ in timed_lines]
    lines = [raw for _, raw in timed_lines]
    counts: Counter = Counter()
    types: Counter = Counter()
    multipart = 0
    mmsis: set[int] = set()
    sources: set[bytes] = set()
    channels: Counter = Counter()
    payload_lengths: list[int] = []
    recent: deque = deque(maxlen=DUPLICATE_WINDOW)
    recent_set: Counter = Counter()
    duplicates = 0
    per_second: Counter = Counter()
    tagged = 0
    for raw in lines:
        tag, _ = split_tag_block(raw)
        if tag is not None:
            tagged += 1
            for field in tag.split(b"*")[0].split(b","):
                if field.startswith(b"s:"):
                    sources.add(field[2:])
    for kind, value in read_messages(lines):
        if kind != "message":
            counts[kind] += 1
            continue
        types[value.type_id] += 1
        mmsis.add(value.mmsi)
        channels[value.channel or "none"] += 1
        payload_lengths.append(value.payload_chars)
        multipart += len(value.line_indexes) > 1
        fingerprint = (value.type_id, value.mmsi, value.payload)
        if recent_set[fingerprint]:
            duplicates += 1
        if len(recent) == recent.maxlen:
            recent_set[recent[0]] -= 1
        recent.append(fingerprint)
        recent_set[fingerprint] += 1
        per_second[times[value.line_indexes[-1]] // 1000] += 1
    messages = sum(types.values())
    hide = (lambda n: suppress(n)) if public else (lambda n: n)
    duration = (max(times) - min(times)) / 1000 if times else 0.0
    return {
        "lines": len(lines),
        "bytes": sum(len(raw) + 1 for raw in lines),
        "messages": messages,
        "duration_seconds": round(duration, 1),
        "messages_per_second": {
            "mean": round(messages / duration, 1) if duration else 0.0,
            "peak": max(per_second.values()) if per_second else 0,
        },
        "message_counts": {str(t): hide(types[t]) for t in sorted(types)},
        "multipart_message_share": _share(multipart, messages),
        "tag_block_line_share": _share(tagged, len(lines)),
        "duplicate_message_share": _share(duplicates, messages),
        "malformed_line_share": _share(counts["malformed"], len(lines)),
        "non_ais_line_share": _share(counts["non_ais"], len(lines)),
        "orphan_fragment_share": _share(counts["orphan"], len(lines)),
        "channel_share": {c: _share(n, messages) for c, n in sorted(channels.items())},
        "payload_chars": _percentiles(payload_lengths),
        "distinct_vessels": hide(len(mmsis)),
        "distinct_sources": hide(len(sources)),
    }
