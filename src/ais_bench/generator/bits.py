"""Bit-level reading and writing, plus the 6-bit payload armor of AIS."""

from __future__ import annotations

SIXBIT_TEXT = "@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_ !\"#$%&'()*+,-./0123456789:;<=>?"
_TEXT_INDEX = {char: index for index, char in enumerate(SIXBIT_TEXT)}


class BitWriter:
    """Appends fields to a message, most significant bit first."""

    def __init__(self) -> None:
        self._value = 0
        self._length = 0

    def __len__(self) -> int:
        return self._length

    def write_uint(self, value: int, bits: int) -> None:
        if not 0 <= value < (1 << bits):
            raise ValueError(f"{value} does not fit in {bits} unsigned bits")
        self._value = (self._value << bits) | value
        self._length += bits

    def write_int(self, value: int, bits: int) -> None:
        low = -(1 << (bits - 1))
        high = (1 << (bits - 1)) - 1
        if not low <= value <= high:
            raise ValueError(f"{value} does not fit in {bits} signed bits")
        self.write_uint(value & ((1 << bits) - 1), bits)

    def write_text(self, text: str, bits: int) -> None:
        chars = bits // 6
        if len(text) > chars:
            raise ValueError(f"{text!r} is longer than {chars} characters")
        for char in text.ljust(chars, "@"):
            if char not in _TEXT_INDEX:
                raise ValueError(f"{char!r} is not in the AIS 6-bit alphabet")
            self.write_uint(_TEXT_INDEX[char], 6)

    def write_bitstring(self, bitstring: str) -> None:
        if bitstring:
            self.write_uint(int(bitstring, 2), len(bitstring))

    def to_bitstring(self) -> str:
        return format(self._value, f"0{self._length}b") if self._length else ""


class BitReader:
    """Reads fields from a message that is held as a bit string."""

    def __init__(self, bitstring: str) -> None:
        self._bits = bitstring
        self._position = 0

    def __len__(self) -> int:
        return len(self._bits)

    @property
    def remaining(self) -> int:
        return len(self._bits) - self._position

    def read_uint(self, bits: int) -> int:
        chunk = self._take(bits)
        return int(chunk, 2)

    def read_int(self, bits: int) -> int:
        value = self.read_uint(bits)
        return value - (1 << bits) if value >> (bits - 1) else value

    def read_text(self, bits: int) -> str:
        chunk = self._take(bits)
        text = "".join(SIXBIT_TEXT[int(chunk[i : i + 6], 2)] for i in range(0, bits, 6))
        return text.rstrip("@").rstrip(" ")

    def read_bitstring(self, bits: int) -> str:
        return self._take(bits)

    def _take(self, bits: int) -> str:
        if bits > self.remaining:
            raise ValueError("message is shorter than its layout")
        chunk = self._bits[self._position : self._position + bits]
        self._position += bits
        return chunk


def armor(bitstring: str) -> tuple[str, int]:
    """Convert a bit string to a 6-bit armored payload and its pad bit count."""
    pad = (-len(bitstring)) % 6
    padded = bitstring + "0" * pad
    chars = []
    for i in range(0, len(padded), 6):
        value = int(padded[i : i + 6], 2)
        chars.append(chr(value + 48 if value < 40 else value + 56))
    return "".join(chars), pad


def dearmor(payload: str, pad: int) -> str:
    """Convert a 6-bit armored payload back to a bit string."""
    bits = []
    for char in payload:
        code = ord(char) - 48
        value = code - 8 if code > 40 else code
        if not 0 <= value < 64:
            raise ValueError(f"{char!r} is not a valid armor character")
        bits.append(format(value, "06b"))
    joined = "".join(bits)
    return joined[: len(joined) - pad] if pad else joined
