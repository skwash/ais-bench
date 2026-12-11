"""A traffic profile: the type mix, the fleet size, and the transport behavior."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from ais_bench.generator.schema import MESSAGE_SCHEMAS


@dataclass(frozen=True, slots=True)
class Profile:
    name: str
    version: int
    start_epoch_ms: int
    messages_per_second: float
    fleet: dict[str, int]
    type_mix: dict[int, float]
    channel_a_share: float
    fragment_gap_ms: int
    tag_block_share: float
    duplicate_share: float
    receivers: tuple[str, ...]

    @property
    def label(self) -> str:
        return f"{self.name}-v{self.version}"


FLEET_KINDS = ("class_a", "class_b", "base_stations", "atons", "aircraft")


def load_profile(path: Path) -> Profile:
    data = tomllib.loads(path.read_text())
    transport = data["transport"]
    type_mix = {int(key): float(value) for key, value in data["type_mix"].items()}
    unknown = sorted(set(type_mix) - set(MESSAGE_SCHEMAS))
    if unknown:
        raise ValueError(f"type_mix has unknown message types: {unknown}")
    if not type_mix or any(weight < 0 for weight in type_mix.values()) or sum(type_mix.values()) <= 0:
        raise ValueError("type_mix needs non-negative weights with a positive sum")
    fleet = {kind: int(data["fleet"][kind]) for kind in FLEET_KINDS}
    if any(count < 1 for count in fleet.values()):
        raise ValueError("every fleet kind needs at least one member")
    for key in ("channel_a_share", "tag_block_share", "duplicate_share"):
        if not 0.0 <= transport[key] <= 1.0:
            raise ValueError(f"{key} must be between 0 and 1")
    return Profile(
        name=data["name"],
        version=int(data["version"]),
        start_epoch_ms=int(data["time"]["start_epoch_ms"]),
        messages_per_second=float(data["time"]["messages_per_second"]),
        fleet=fleet,
        type_mix=type_mix,
        channel_a_share=float(transport["channel_a_share"]),
        fragment_gap_ms=int(transport["fragment_gap_ms"]),
        tag_block_share=float(transport["tag_block_share"]),
        duplicate_share=float(transport["duplicate_share"]),
        receivers=tuple(transport["receivers"]),
    )
