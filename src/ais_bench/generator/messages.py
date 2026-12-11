"""Build realistic raw messages: valid value ranges, fleet identities, and simulated positions."""

from __future__ import annotations

from datetime import UTC, datetime

from ais_bench.generator.rng import Rng
from ais_bench.generator.sample import uniform_raw
from ais_bench.generator.schema import MESSAGE_SCHEMAS, Field, Kind, Layout
from ais_bench.generator.vessels import Vessel, advance

SENDER_KIND = {
    1: "class_a",
    2: "class_a",
    3: "class_a",
    4: "base_stations",
    5: "class_a",
    6: "class_a",
    7: "base_stations",
    8: "base_stations",
    9: "aircraft",
    10: "base_stations",
    11: "base_stations",
    12: "base_stations",
    13: "class_a",
    14: "base_stations",
    15: "base_stations",
    16: "base_stations",
    17: "base_stations",
    18: "class_b",
    19: "class_b",
    20: "base_stations",
    21: "atons",
    22: "base_stations",
    23: "base_stations",
    24: "class_b",
    25: "class_a",
    26: "class_a",
    27: "class_a",
}
LAYOUT_WEIGHTS = {
    7: {"acks_1": 70, "acks_2": 20, "acks_3": 7, "acks_4": 3},
    13: {"acks_1": 70, "acks_2": 20, "acks_3": 7, "acks_4": 3},
    15: {"bits_88": 60, "bits_110": 25, "bits_160": 15},
    16: {"one_station": 70, "two_stations": 30},
    20: {"reservations_1": 40, "reservations_2": 30, "reservations_3": 20, "reservations_4": 10},
    22: {"broadcast_area": 70, "addressed_stations": 30},
    24: {"part_a": 50, "part_b": 50},
    25: {"broadcast_plain": 40, "broadcast_structured": 30, "addressed_plain": 20, "addressed_structured": 10},
    26: {"broadcast_plain": 40, "broadcast_structured": 30, "addressed_plain": 20, "addressed_structured": 10},
}
NOT_AVAILABLE_SHARE = 0.02
APPLICATION_DACS = (1, 200, 366, 367)
SAFETY_WORDS = ("NAVIGATION", "WARNING", "VESSEL", "ADRIFT", "BUOY", "OFF", "STATION", "CHANNEL", "CLOSED", "TEST")
SPARSE_TYPE_17_SHARE = 0.1


def choose_layout(type_id: int, rng: Rng) -> Layout:
    schema = MESSAGE_SCHEMAS[type_id]
    weights = LAYOUT_WEIGHTS.get(type_id)
    if weights is None:
        return schema.layouts[0]
    names = list(weights)
    return schema.layout(rng.weighted_choice(names, [weights[n] for n in names]))


def build_raw(
    layout: Layout,
    vessel: Vessel,
    fleet: dict[str, list[Vessel]],
    now_ms: int,
    rng: Rng,
) -> dict:
    advance(vessel, now_ms, rng)
    raw = uniform_raw(layout, rng)
    fields = {f.name: f for f in layout.fields}
    builder = _Builder(raw, fields, vessel, fleet, now_ms, rng)
    builder.fill()
    return raw


class _Builder:
    def __init__(self, raw: dict, fields: dict[str, Field], vessel: Vessel, fleet: dict, now_ms: int, rng: Rng):
        self.raw = raw
        self.fields = fields
        self.vessel = vessel
        self.fleet = fleet
        self.now_ms = now_ms
        self.rng = rng

    def put(self, name: str, value) -> None:
        field = self.fields.get(name)
        if field is None or name not in self.raw:
            return
        if field.kind is Kind.TEXT:
            self.raw[name] = value
        elif isinstance(value, float) or field.scale != 1.0:
            self.raw[name] = self._clamp(field, round(value))
        else:
            self.raw[name] = self._clamp(field, int(value))

    @staticmethod
    def _clamp(field: Field, value: int) -> int:
        if field.kind is Kind.INT:
            return max(-(1 << (field.bits - 1)), min((1 << (field.bits - 1)) - 1, value))
        return max(0, min((1 << field.bits) - 1, value))

    def scaled(self, name: str, value: float) -> None:
        field = self.fields.get(name)
        if field is not None:
            self.put(name, value * field.scale)

    def other_mmsi(self) -> int:
        kind = self.rng.choice(list(self.fleet))
        return self.rng.choice(self.fleet[kind]).mmsi

    def fill(self) -> None:
        rng, vessel = self.rng, self.vessel
        self.put("mmsi", vessel.mmsi)
        self.put("repeat", 0 if rng.chance(0.97) else rng.randint(1, 3))
        self._position()
        self._motion()
        self._clock()
        self._identity()
        self._messaging()
        self._regional()
        self._binary()

    def _position(self) -> None:
        vessel, rng = self.vessel, self.rng
        self.scaled("lon", vessel.lon)
        self.scaled("lat", vessel.lat)
        if rng.chance(NOT_AVAILABLE_SHARE):
            for name in ("lon", "lat"):
                field = self.fields.get(name)
                if field is not None and name in self.raw:
                    self.raw[name] = field.not_available
        self.put("position_accuracy", int(rng.chance(0.7)))
        self.put("raim", int(rng.chance(0.3)))
        self.put("epfd", vessel.epfd)

    def _motion(self) -> None:
        vessel, rng = self.vessel, self.rng
        self.scaled("sog", vessel.sog_kn)
        self.scaled("cog", vessel.cog_deg)
        self.put("true_heading", vessel.heading_deg)
        self.put("nav_status", vessel.nav_status)
        self.put("maneuver", 0 if rng.chance(0.9) else rng.randint(1, 2))
        self.put("rot", 0 if rng.chance(0.6) else max(-127, min(127, round(rng.gauss(0, 20)))))
        self.put("altitude", rng.randint(0, 3000))
        for name in ("sog", "cog", "true_heading", "rot"):
            field = self.fields.get(name)
            if field is not None and name in self.raw and field.not_available is not None:
                if rng.chance(NOT_AVAILABLE_SHARE):
                    self.raw[name] = field.not_available

    def _clock(self) -> None:
        now = datetime.fromtimestamp(self.now_ms // 1000, UTC)
        self.put("timestamp", now.second)
        for name, value in (
            ("year", now.year),
            ("month", now.month),
            ("day", now.day),
            ("hour", now.hour),
            ("minute", now.minute),
            ("second", now.second),
        ):
            self.put(name, value)

    def _identity(self) -> None:
        vessel, rng = self.vessel, self.rng
        self.put("name", vessel.name)
        self.put("callsign", vessel.callsign)
        self.put("imo", vessel.imo)
        self.put("ship_type", vessel.ship_type)
        self.put("ais_version", 0)
        self.put("dim_bow", vessel.dim_bow)
        self.put("dim_stern", vessel.dim_stern)
        self.put("dim_port", vessel.dim_port)
        self.put("dim_starboard", vessel.dim_starboard)
        self.put("draught", vessel.draught_dm)
        self.put("destination", vessel.destination)
        self.put("eta_month", rng.randint(1, 12))
        self.put("eta_day", rng.randint(1, 28))
        self.put("eta_hour", rng.randint(0, 23))
        self.put("eta_minute", rng.randint(0, 59))
        self.put("dte", 0)
        self.put("aton_type", rng.randint(1, 31))
        self.put("off_position", int(rng.chance(0.02)))
        self.put("virtual_aton", int(rng.chance(0.1)))
        self.put("regional", 0)
        self.put("vendor_id", "".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(3)))
        self.put("unit_model", rng.randint(0, 15))
        if "name_extension" in self.raw:
            extra = rng.randint(0, 14) if rng.chance(0.15) else 0
            self.raw["name_extension"] = "".join(
                rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ ") for _ in range(extra)
            ).strip()

    def _messaging(self) -> None:
        rng = self.rng
        self.put("dest_mmsi", self.other_mmsi())
        self.put("dest_mmsi1", self.other_mmsi())
        self.put("dest_mmsi2", self.other_mmsi())
        for n in range(1, 5):
            self.put(f"mmsi{n}", self.other_mmsi())
            self.put(f"sequence{n}", rng.randint(0, 3))
        self.put("sequence", rng.randint(0, 3))
        self.put("retransmit", 0)
        for name in ("mmsi_a", "mmsi_b"):
            self.put(name, self.other_mmsi())
        message_types = (3, 5, 18, 24, 27)
        for name in ("type1_1", "type1_2", "type2_1"):
            self.put(name, rng.choice(message_types))
        if "text" in self.raw:
            field = self.fields["text"]
            limit = field.max_bits // 6
            words = " ".join(rng.choice(SAFETY_WORDS) for _ in range(rng.randint(1, 8)))
            self.raw["text"] = words[:limit].strip()

    def _regional(self) -> None:
        rng, vessel = self.rng, self.vessel
        self.put("channel_a", 2087)
        self.put("channel_b", 2088)
        self.put("txrx_mode", rng.randint(0, 2))
        self.put("power_low", int(rng.chance(0.2)))
        self.put("zone_size", rng.randint(0, 7))
        self.put("station_type", rng.randint(0, 9))
        self.put("report_interval", rng.randint(0, 11))
        self.put("quiet_time", rng.randint(0, 15))
        span = rng.uniform(0.2, 2.0)
        self.scaled("ne_lon", vessel.lon + span)
        self.scaled("ne_lat", vessel.lat + span)
        self.scaled("sw_lon", vessel.lon - span)
        self.scaled("sw_lat", vessel.lat - span)

    def _binary(self) -> None:
        rng = self.rng
        self.put("dac", rng.choice(APPLICATION_DACS))
        self.put("fid", rng.randint(0, 40))
        self.put("application_id", rng.randint(0, 65535))
        field = self.fields.get("data")
        if field is None or "data" not in self.raw:
            return
        if field.max_bits == 736 and not rng.chance(SPARSE_TYPE_17_SHARE):
            length = rng.randint(40, 200)
        else:
            length = min(field.max_bits, int(rng.expovariate(1 / 120.0)))
        self.raw["data"] = "".join(rng.choice("01") for _ in range(length))
