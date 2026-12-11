"""A simulated fleet. Each vessel keeps its identity and moves between messages."""

from __future__ import annotations

import math
from dataclasses import dataclass

from ais_bench.generator.profile import Profile
from ais_bench.generator.rng import Rng

# Whole-degree trigonometry rounded to 9 places keeps the output independent of the platform's libm.
_SIN = [round(math.sin(math.radians(d)), 9) for d in range(360)]
_COS = [round(math.cos(math.radians(d)), 9) for d in range(360)]

REGIONS = (
    (47.6, -122.4, 3.0),
    (37.8, -122.5, 2.0),
    (29.3, -89.5, 4.0),
    (40.6, -73.9, 2.5),
    (57.7, 11.9, 3.0),
    (51.9, 4.1, 2.0),
    (1.3, 103.8, 2.0),
    (35.0, 139.7, 2.5),
    (-33.9, 151.3, 2.0),
)
SHIP_TYPES = (30, 31, 32, 33, 36, 37, 52, 60, 70, 71, 72, 79, 80, 81, 89, 90)
NAME_WORDS = (
    "OCEAN",
    "STAR",
    "NORTHERN",
    "PACIFIC",
    "ATLANTIC",
    "HARBOR",
    "SEA",
    "WIND",
    "LADY",
    "SPIRIT",
    "TRADER",
    "PIONEER",
    "EAGLE",
    "FALCON",
    "MARINER",
    "VOYAGER",
    "CAPE",
    "BAY",
    "ISLAND",
    "QUEEN",
)
PORTS = ("SEATTLE", "ROTTERDAM", "SINGAPORE", "NEW YORK", "GOTHENBURG", "SYDNEY", "TOKYO", "HOUSTON", "OAKLAND")
MID_CODES = (366, 367, 338, 219, 230, 244, 563, 431, 503)  # Maritime identification digits.

NAV_STATUSES = (0, 1, 5, 8, 15)
NAV_STATUS_WEIGHTS = (60.0, 12.0, 15.0, 3.0, 10.0)


@dataclass(slots=True)
class Vessel:
    kind: str
    mmsi: int
    name: str
    callsign: str
    imo: int
    ship_type: int
    dim_bow: int
    dim_stern: int
    dim_port: int
    dim_starboard: int
    draught_dm: int
    destination: str
    epfd: int
    nav_status: int
    lat: float
    lon: float
    sog_kn: float
    cog_deg: float
    heading_deg: int
    last_ms: int


def cos_deg(degrees: float) -> float:
    return _COS[int(degrees) % 360]


def sin_deg(degrees: float) -> float:
    return _SIN[int(degrees) % 360]


def _name(rng: Rng, words: int = 2) -> str:
    return " ".join(rng.choice(NAME_WORDS) for _ in range(words))


def _callsign(rng: Rng) -> str:
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return rng.choice("KWNV") + "".join(rng.choice(letters) for _ in range(3)) + str(rng.randint(100, 999))[:3]


def _mmsi(kind: str, index: int, rng: Rng) -> int:
    mid = rng.choice(MID_CODES)
    if kind == "base_stations":
        return int(f"{mid}{index % 10_000:04d}")
    if kind == "atons":
        return int(f"99{mid}{index % 10_000:04d}")
    if kind == "aircraft":
        return int(f"111{mid}{index % 1_000:03d}")
    return int(f"{mid}{rng.randint(0, 999_999):06d}")


def _new_vessel(kind: str, index: int, start_ms: int, rng: Rng) -> Vessel:
    lat_center, lon_center, spread = rng.choice(REGIONS)
    moving = kind in ("class_a", "class_b", "aircraft")
    status = rng.weighted_choice(NAV_STATUSES, NAV_STATUS_WEIGHTS) if kind == "class_a" else 0
    speed = 0.0
    if moving and status in (0, 8):
        speed = round(abs(rng.gauss(10.0 if kind == "class_a" else 6.0, 5.0)), 1)
    if kind == "aircraft":
        speed = float(rng.randint(40, 160))
    return Vessel(
        kind=kind,
        mmsi=_mmsi(kind, index, rng),
        name=_name(rng),
        callsign=_callsign(rng),
        imo=rng.randint(9_000_000, 9_999_999),
        ship_type=rng.choice(SHIP_TYPES),
        dim_bow=rng.randint(5, 250),
        dim_stern=rng.randint(5, 80),
        dim_port=rng.randint(2, 20),
        dim_starboard=rng.randint(2, 20),
        draught_dm=rng.randint(15, 140),
        destination=rng.choice(PORTS),
        epfd=rng.choice((1, 1, 1, 3, 7)),
        nav_status=status,
        lat=max(-80.0, min(80.0, lat_center + rng.uniform(-spread, spread))),
        lon=lon_center + rng.uniform(-spread, spread),
        sog_kn=speed,
        cog_deg=round(rng.uniform(0, 359.9), 1),
        heading_deg=rng.randint(0, 359),
        last_ms=start_ms,
    )


def build_fleet(profile: Profile, rng: Rng) -> dict[str, list[Vessel]]:
    return {
        kind: [_new_vessel(kind, index, profile.start_epoch_ms, rng) for index in range(count)]
        for kind, count in profile.fleet.items()
    }


def advance(vessel: Vessel, now_ms: int, rng: Rng) -> None:
    """Move the vessel along its course for the time since its last message."""
    elapsed_hours = (now_ms - vessel.last_ms) / 3_600_000.0
    vessel.last_ms = now_ms
    if vessel.sog_kn > 0:
        if rng.chance(0.05):
            vessel.cog_deg = round((vessel.cog_deg + rng.gauss(0.0, 20.0)) % 360.0, 1)
            vessel.heading_deg = int(vessel.cog_deg) % 360
        nautical_miles = vessel.sog_kn * elapsed_hours
        vessel.lat += nautical_miles * cos_deg(vessel.cog_deg) / 60.0
        scale = max(cos_deg(abs(vessel.lat)), 0.05)
        vessel.lon += nautical_miles * sin_deg(vessel.cog_deg) / (60.0 * scale)
        vessel.lat = max(-85.0, min(85.0, vessel.lat))
        vessel.lon = (vessel.lon + 180.0) % 360.0 - 180.0
