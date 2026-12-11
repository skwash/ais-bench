"""Generate a synthetic dataset in the common format, with an exact golden file."""

from __future__ import annotations

import hashlib
import heapq
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import zstandard

from ais_bench import __version__
from ais_bench.generator.encode import decode, encode, to_canonical
from ais_bench.generator.messages import SENDER_KIND, build_raw, choose_layout
from ais_bench.generator.nmea import checksum, fragment_count, sentences
from ais_bench.generator.profile import Profile
from ais_bench.generator.rng import Rng
from ais_bench.generator.vessels import build_fleet

ZSTD_LEVEL = 9
SEQUENCE_ID_COUNT = 10
GROUP_ID_COUNT = 10_000
DUPLICATE_DELAY_MS = (5, 200)


@dataclass(order=True)
class _Pending:
    rx_ms: int
    order: int
    text: str = field(compare=False)
    golden: dict | None = field(compare=False, default=None)


class _HashingWriter:
    """Writes zstd-compressed text and hashes the uncompressed bytes."""

    def __init__(self, path: Path) -> None:
        self._file = path.open("wb")
        self._stream = zstandard.ZstdCompressor(level=ZSTD_LEVEL).stream_writer(self._file)
        self._hash = hashlib.sha256()
        self.bytes = 0

    def write(self, text: str) -> None:
        data = text.encode("ascii")
        self._hash.update(data)
        self.bytes += len(data)
        self._stream.write(data)

    def close(self) -> str:
        self._stream.close()
        self._file.close()
        return self._hash.hexdigest()


def _tag_block(fields: list[str]) -> str:
    body = ",".join(fields)
    return f"\\{body}*{checksum(body)}\\"


class _Transport:
    """Turns an encoded message into the lines that a receiver would log."""

    def __init__(self, profile: Profile, rng: Rng) -> None:
        self.profile = profile
        self.rng = rng
        self._sequence = 0
        self._group = 0
        self._order = 0
        self._busy_until: dict[int, int] = {}

    def lines_for(self, bitstring: str, rx_ms: int, golden: dict) -> list[_Pending]:
        rng, profile = self.rng, self.profile
        channel = "A" if rng.chance(profile.channel_a_share) else "B"
        parts = fragment_count(bitstring)
        span_ms = (parts - 1) * profile.fragment_gap_ms
        copies = [(0, rng.choice(profile.receivers))]
        if rng.chance(profile.duplicate_share):
            # A copy starts after the original ends, so the fragments of the two copies never overlap.
            copies.append((span_ms + rng.randint(*DUPLICATE_DELAY_MS), rng.choice(profile.receivers)))
        sequence, delay = self._free_sequence(rx_ms, rx_ms + copies[-1][0] + span_ms) if parts > 1 else (None, 0)
        rx_ms += delay
        sentence_lines = sentences(bitstring, channel=channel, sequence_id=sequence)
        group = self._next_group() if parts > 1 else 0
        pending = []
        for delay_ms, receiver in copies:
            tagged = rng.chance(profile.tag_block_share)
            for part, sentence in enumerate(sentence_lines, start=1):
                part_ms = rx_ms + delay_ms + (part - 1) * profile.fragment_gap_ms
                text = sentence
                if tagged:
                    fields = [f"c:{part_ms // 1000}", f"s:{receiver}"]
                    if group:
                        fields.append(f"g:{part}-{parts}-{group}")
                    text = _tag_block(fields) + sentence
                last = part == parts
                pending.append(self._entry(part_ms, text, golden if last else None))
        return pending

    def _free_sequence(self, start_ms: int, end_ms: int) -> tuple[int, int]:
        """Pick a sequence ID that no other multipart message is using on either channel.

        NMEA does not make the channel part of a fragment's identity, so decoders can
        reasonably join fragments that share an ID across channels. When all IDs are busy,
        the message waits for the earliest one. Return the ID and the wait in milliseconds."""
        for _ in range(SEQUENCE_ID_COUNT):
            candidate = self._sequence
            self._sequence = (self._sequence + 1) % SEQUENCE_ID_COUNT
            if self._busy_until.get(candidate, -1) < start_ms:
                self._busy_until[candidate] = end_ms
                return candidate, 0
        candidate = min(self._busy_until, key=self._busy_until.__getitem__)
        delay = self._busy_until[candidate] + 1 - start_ms
        self._busy_until[candidate] = end_ms + delay
        self._sequence = (candidate + 1) % SEQUENCE_ID_COUNT
        return candidate, delay

    def _next_group(self) -> int:
        self._group = self._group % GROUP_ID_COUNT + 1
        return self._group

    def _entry(self, rx_ms: int, text: str, golden: dict | None) -> _Pending:
        self._order += 1
        return _Pending(rx_ms, self._order, text, golden)


def generate(
    profile: Profile, seed: int, message_count: int, out_dir: Path, dataset_id: str, profile_sha256: str
) -> dict:
    """Write `<id>.nmea.zst`, `<id>.golden.jsonl.zst`, and `<id>.json` to `out_dir`. Return the sidecar."""
    out_dir.mkdir(parents=True, exist_ok=True)
    root = Rng(seed)
    fleet = build_fleet(profile, root.spawn("fleet"))
    traffic = root.spawn("traffic")
    transport = _Transport(profile, root.spawn("transport"))
    types = sorted(profile.type_mix)
    weights = [profile.type_mix[t] for t in types]
    data_writer = _HashingWriter(out_dir / f"{dataset_id}.nmea.zst")
    golden_writer = _HashingWriter(out_dir / f"{dataset_id}.golden.jsonl.zst")
    type_counts: Counter = Counter()
    heap: list[_Pending] = []
    line_number = 0
    now_ms = profile.start_epoch_ms
    rate_per_ms = profile.messages_per_second / 1000.0

    def emit(entry: _Pending) -> None:
        nonlocal line_number
        line_number += 1
        data_writer.write(f"{entry.rx_ms}\t{entry.text}\n")
        if entry.golden is not None:
            golden_writer.write(json.dumps({"line": line_number, **entry.golden}, separators=(",", ":")) + "\n")

    for _ in range(message_count):
        now_ms += max(1, round(traffic.expovariate(rate_per_ms)))
        while heap and heap[0].rx_ms < now_ms:
            emit(heapq.heappop(heap))
        type_id = traffic.weighted_choice(types, weights)
        vessel = traffic.choice(fleet[SENDER_KIND[type_id]])
        layout = choose_layout(type_id, traffic)
        raw = build_raw(layout, vessel, fleet, now_ms, traffic)
        bitstring = encode(type_id, layout.name, raw)
        _, _, decoded = decode(bitstring)
        golden = {"layout": layout.name, **to_canonical(type_id, layout.name, decoded)}
        for entry in transport.lines_for(bitstring, now_ms, golden):
            heapq.heappush(heap, entry)
        type_counts[type_id] += 1
    while heap:
        emit(heapq.heappop(heap))

    data_sha = data_writer.close()
    golden_sha = golden_writer.close()
    sidecar = {
        "id": dataset_id,
        "visibility": "synthetic",
        "license": "CC0-1.0",
        "source": "Generated by ais-bench from a traffic profile and a seed.",
        "lines": line_number,
        "bytes": data_writer.bytes,
        "sha256": data_sha,
        "golden_sha256": golden_sha,
        "generator": {
            "version": __version__,
            "seed": seed,
            "profile": profile.label,
            "profile_sha256": profile_sha256,
            "messages": message_count,
        },
        "message_counts": {str(t): type_counts[t] for t in sorted(type_counts)},
    }
    (out_dir / f"{dataset_id}.json").write_text(json.dumps(sidecar, indent=2) + "\n")
    return sidecar
