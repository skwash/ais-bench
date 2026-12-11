"""Encode and decode AIS messages from the declarative schema.

`raw` dicts hold the integers that go on the wire: unsigned and signed
integers, 0 or 1 for flags, `str` for text, and a string of `0` and `1` for
opaque bits. `to_canonical` turns a raw dict into the values that the golden
file holds.
"""

from __future__ import annotations

from ais_bench.generator.bits import BitReader, BitWriter
from ais_bench.generator.schema import MESSAGE_SCHEMAS, Field, Kind, Layout

AUXILIARY_MMSI_PREFIX = 98


def tail_bits(layout: Layout, total_bits: int) -> int:
    """Return the length of the layout's tail field for a message of `total_bits`."""
    return total_bits - layout.min_bits


def encode(type_id: int, layout_name: str, raw: dict) -> str:
    """Encode one message to a bit string."""
    layout = MESSAGE_SCHEMAS[type_id].layout(layout_name)
    writer = BitWriter()
    for field in layout.fields:
        _write_field(writer, field, _value_for(layout, field, raw))
    return writer.to_bitstring()


def _value_for(layout: Layout, field: Field, raw: dict):
    if field.name in layout.fixed:
        return layout.fixed[field.name]
    if field.name in raw:
        return raw[field.name]
    if field.name.startswith("spare"):
        return 0
    if field.is_tail:
        return ""
    raise KeyError(f"layout {layout.name}: missing field {field.name}")


def _write_field(writer: BitWriter, field: Field, value) -> None:
    if field.is_tail:
        _write_tail(writer, field, value)
    elif field.kind is Kind.UINT or field.kind is Kind.BOOL:
        writer.write_uint(int(value), field.bits)
    elif field.kind is Kind.INT:
        writer.write_int(int(value), field.bits)
    elif field.kind is Kind.TEXT:
        writer.write_text(value, field.bits)
    else:
        raise ValueError(f"{field.name}: fixed-length raw fields are not supported")


def _write_tail(writer: BitWriter, field: Field, value: str) -> None:
    if field.kind is Kind.TEXT:
        bits = len(value) * 6
        if bits > field.max_bits:
            raise ValueError(f"{field.name}: text is longer than {field.max_bits // 6} characters")
        writer.write_text(value, bits)
    else:
        if len(value) > field.max_bits:
            raise ValueError(f"{field.name}: {len(value)} bits is more than {field.max_bits}")
        writer.write_bitstring(value)


def decode(bitstring: str) -> tuple[int, str, dict]:
    """Decode a bit string to (type ID, layout name, raw dict)."""
    type_id = int(bitstring[:6], 2)
    schema = MESSAGE_SCHEMAS.get(type_id)
    if schema is None:
        raise ValueError(f"unknown message type {type_id}")
    matches = []
    for layout in schema.layouts:
        if not _length_fits(layout, len(bitstring)):
            continue
        raw = _parse(layout, bitstring)
        if all(raw[name] == value for name, value in layout.fixed.items()):
            matches.append((layout, raw))
    if not matches:
        raise ValueError(f"type {type_id}: no layout matches {len(bitstring)} bits")
    if len(matches) > 1:
        matches = [m for m in matches if _is_auxiliary_layout(m[0]) == _is_auxiliary_mmsi(m[1])] or matches
    layout, raw = matches[0]
    return type_id, layout.name, raw


def _length_fits(layout: Layout, total_bits: int) -> bool:
    if not layout.has_tail:
        return total_bits == layout.min_bits
    if not layout.min_bits <= total_bits <= layout.max_bits:
        return False
    tail = next(f for f in layout.fields if f.is_tail)
    return tail_bits(layout, total_bits) % tail.step == 0


def _parse(layout: Layout, bitstring: str) -> dict:
    reader = BitReader(bitstring)
    raw = {}
    for field in layout.fields:
        bits = tail_bits(layout, len(bitstring)) if field.is_tail else field.bits
        if field.kind is Kind.UINT:
            raw[field.name] = reader.read_uint(bits)
        elif field.kind is Kind.BOOL:
            raw[field.name] = reader.read_uint(bits)
        elif field.kind is Kind.INT:
            raw[field.name] = reader.read_int(bits)
        elif field.kind is Kind.TEXT:
            raw[field.name] = reader.read_text(bits)
        else:
            raw[field.name] = reader.read_bitstring(bits)
    return raw


def _is_auxiliary_layout(layout: Layout) -> bool:
    return any(f.name == "mothership_mmsi" for f in layout.fields)


def _is_auxiliary_mmsi(raw: dict) -> bool:
    return raw["mmsi"] // 10_000_000 == AUXILIARY_MMSI_PREFIX


def to_canonical(type_id: int, layout_name: str, raw: dict) -> dict:
    """Turn a raw dict into canonical values.

    Spare fields are dropped. A field that holds its not-available sentinel
    becomes None. Scaled fields are divided by their scale. An opaque field
    becomes hex, with its bit length in `<name>_bits`.
    """
    layout = MESSAGE_SCHEMAS[type_id].layout(layout_name)
    canonical = {}
    for field in layout.fields:
        if field.name.startswith("spare"):
            continue
        value = raw[field.name]
        if field.not_available is not None and value == field.not_available:
            canonical[field.name] = None
        elif field.kind is Kind.BOOL:
            canonical[field.name] = bool(value)
        elif field.kind is Kind.RAW:
            canonical[field.name] = _bits_to_hex(value)
            canonical[f"{field.name}_bits"] = len(value)
        elif field.scale != 1.0:
            canonical[field.name] = value / field.scale
        else:
            canonical[field.name] = value
    return canonical


def _bits_to_hex(bitstring: str) -> str:
    """Hex of the bits, left-aligned and zero-padded to a whole nibble."""
    if not bitstring:
        return ""
    padded = bitstring + "0" * (-len(bitstring) % 4)
    return format(int(padded, 2), f"0{len(padded) // 4}x")
