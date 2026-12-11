"""Uniform random raw values for a layout. The profile-driven sampler builds on this."""

from __future__ import annotations

import random

from ais_bench.generator.schema import Kind, Layout

TEXT_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
AUXILIARY_MMSI_BASE = 980_000_000


def uniform_raw(layout: Layout, rng: random.Random) -> dict:
    """Return a raw dict that fills every non-fixed field with a uniform value."""
    raw: dict = {}
    for field in layout.fields:
        if field.name in layout.fixed or field.name.startswith("spare"):
            continue
        if field.is_tail:
            units = rng.randrange(field.max_bits // field.step + 1)
            raw[field.name] = _random_tail(field.kind, units, field.step, rng)
        elif field.kind is Kind.TEXT:
            raw[field.name] = "".join(rng.choice(TEXT_ALPHABET) for _ in range(field.bits // 6))
        elif field.kind is Kind.INT:
            raw[field.name] = rng.randrange(-(1 << (field.bits - 1)), 1 << (field.bits - 1))
        else:
            raw[field.name] = rng.randrange(1 << field.bits)
    if "mmsi" in raw:
        raw["mmsi"] = _mmsi_for(layout, rng)
    return raw


def _random_tail(kind: Kind, units: int, step: int, rng: random.Random) -> str:
    if kind is Kind.TEXT:
        return "".join(rng.choice(TEXT_ALPHABET) for _ in range(units))
    return "".join(rng.choice("01") for _ in range(units * step))


def _mmsi_for(layout: Layout, rng: random.Random) -> int:
    if layout.name == "part_b_auxiliary":
        return AUXILIARY_MMSI_BASE + rng.randrange(10_000_000)
    return 200_000_000 + rng.randrange(500_000_000)
