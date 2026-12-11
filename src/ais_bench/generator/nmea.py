"""NMEA 0183 framing for AIS: checksums, AIVDM sentences, and fragments."""

from __future__ import annotations

from dataclasses import dataclass

from ais_bench.generator.bits import armor

DEFAULT_PAYLOAD_CHARS = 60  # Fits the 82-character NMEA line limit with room for tag blocks.


def checksum(body: str) -> str:
    """Return the two-digit hex XOR of the characters between `!` and `*`."""
    value = 0
    for char in body:
        value ^= ord(char)
    return f"{value:02X}"


def frame(body: str) -> str:
    return f"!{body}*{checksum(body)}"


def fragment_count(bitstring: str, payload_chars: int = DEFAULT_PAYLOAD_CHARS) -> int:
    payload_length = -(-len(bitstring) // 6)
    return max(1, -(-payload_length // payload_chars))


@dataclass(frozen=True, slots=True)
class Fragment:
    """The fields of one AIVDM sentence."""

    total: int
    number: int
    sequence: str
    channel: str
    payload: str
    pad: int

    def render(self, talker: str = "AI", vdm: str = "VDM") -> str:
        return frame(
            f"{talker}{vdm},{self.total},{self.number},{self.sequence},{self.channel},{self.payload},{self.pad}"
        )


def fragments(
    bitstring: str,
    *,
    channel: str = "A",
    sequence_id: int | None = None,
    payload_chars: int = DEFAULT_PAYLOAD_CHARS,
) -> list[Fragment]:
    """Split a message into AIVDM fragments. Only the last fragment carries the pad bit count."""
    payload, pad = armor(bitstring)
    chunks = [payload[i : i + payload_chars] for i in range(0, len(payload), payload_chars)] or [""]
    total = len(chunks)
    if total > 1 and sequence_id is None:
        raise ValueError("a multipart message needs a sequence ID")
    sequence = "" if total == 1 else str(sequence_id)
    return [
        Fragment(total, number, sequence, channel, chunk, pad if number == total else 0)
        for number, chunk in enumerate(chunks, start=1)
    ]


def sentences(
    bitstring: str,
    *,
    talker: str = "AI",
    channel: str = "A",
    sequence_id: int | None = None,
    payload_chars: int = DEFAULT_PAYLOAD_CHARS,
) -> list[str]:
    """Split a message into one or more AIVDM sentences."""
    parts = fragments(bitstring, channel=channel, sequence_id=sequence_id, payload_chars=payload_chars)
    return [part.render(talker) for part in parts]
