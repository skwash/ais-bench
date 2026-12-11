"""A pinned pseudo-random generator, so a seed gives the same dataset on every Python version.

It is SplitMix64. The standard `random` module does not promise the same
output for methods like `randrange` across versions.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TypeVar

T = TypeVar("T")
MASK = (1 << 64) - 1
FNV_OFFSET = 0xCBF29CE484222325
FNV_PRIME = 0x100000001B3


class Rng:
    def __init__(self, seed: int) -> None:
        self._state = seed & MASK

    def next_u64(self) -> int:
        self._state = (self._state + 0x9E3779B97F4A7C15) & MASK
        z = self._state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)

    def random(self) -> float:
        return (self.next_u64() >> 11) * (1.0 / (1 << 53))

    def randrange(self, start: int, stop: int | None = None) -> int:
        if stop is None:
            start, stop = 0, start
        span = stop - start
        if span <= 0:
            raise ValueError("empty range")
        limit = ((1 << 64) // span) * span
        while True:
            value = self.next_u64()
            if value < limit:
                return start + value % span

    def randint(self, low: int, high: int) -> int:
        return self.randrange(low, high + 1)

    def choice(self, items: Sequence[T]) -> T:
        return items[self.randrange(len(items))]

    def uniform(self, low: float, high: float) -> float:
        return low + (high - low) * self.random()

    def chance(self, probability: float) -> bool:
        return self.random() < probability

    def expovariate(self, rate: float) -> float:
        return -math.log(1.0 - self.random()) / rate

    def gauss(self, mean: float, sigma: float) -> float:
        radius = math.sqrt(-2.0 * math.log(1.0 - self.random()))
        return mean + sigma * radius * math.cos(2.0 * math.pi * self.random())

    def weighted_choice(self, items: Sequence[T], weights: Sequence[float]) -> T:
        total = sum(weights)
        point = self.random() * total
        running = 0.0
        for item, weight in zip(items, weights, strict=True):
            running += weight
            if point < running:
                return item
        return items[-1]

    def spawn(self, label: str) -> Rng:
        """Return an independent stream for `label`, so one part of the generator cannot shift another."""
        mixed = FNV_OFFSET
        for byte in label.encode():
            mixed = ((mixed ^ byte) * FNV_PRIME) & MASK
        return Rng(self._state ^ mixed)
