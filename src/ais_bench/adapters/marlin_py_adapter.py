"""marlin-ais: `AisParser.streaming()` takes bytes and yields typed messages.

Marlin decodes types 1, 2, 3, 5, 9, 18, 19, 21, and 24 only. Any other type
arrives as `Other`, which has the type number and the raw payload. The adapter
reports it as a message with no decoded fields. Marlin joins the type 21 name with
its extension, so the adapter splits it at 20 characters.

Timing mode feeds 16 KiB chunks, the idiomatic fast path. Correctness mode feeds
one line at a time, so each message maps to the line that completed it.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence

from marlin.ais import (
    AidToNavigationReport,
    AisError,
    AisParser,
    ExtendedPositionReportB,
    Other,
    PositionReportA,
    PositionReportB,
    SarAircraftPositionReport,
    StaticAndVoyageA,
    StaticDataB24A,
    StaticDataB24B,
    Timestamp,
    Type24BExtent,
)

from ais_bench.adapters.base import Adapter, ParseFailure, split_aton_name

CHUNK_BYTES = 16 * 1024  # The streaming buffer holds 64 KiB. A larger single feed() drops data.


def _value(state):
    """Return the value of a FieldState, or None when the field has no value."""
    value = state.value
    if value is None:
        return None
    if isinstance(value, Timestamp.Second):
        return value.second
    if isinstance(value, Timestamp.PositioningStatus):
        return int(value.status)  # The wire code, 61 to 63.
    if hasattr(value, "__int__") and not isinstance(value, (int, float, bool)):
        return int(value)
    return value


def _dimensions(dimensions) -> dict:
    return {
        "dim_bow": _value(dimensions.to_bow_m),
        "dim_stern": _value(dimensions.to_stern_m),
        "dim_port": _value(dimensions.to_port_m),
        "dim_starboard": _value(dimensions.to_starboard_m),
    }


def _position_a(body) -> dict:
    return {
        "mmsi": body.mmsi,
        "nav_status": _value(body.navigation_status),
        "sog": _value(body.speed_over_ground),
        "position_accuracy": body.position_accuracy,
        "lon": _value(body.longitude_deg),
        "lat": _value(body.latitude_deg),
        "cog": _value(body.course_over_ground),
        "true_heading": _value(body.true_heading),
        "timestamp": _value(body.timestamp),
        "maneuver": _value(body.special_maneuver),
        "raim": body.raim,
        "radio": body.radio_status,
    }


def _static_voyage(body) -> dict:
    return {
        "mmsi": body.mmsi,
        "ais_version": int(body.ais_version),
        "imo": _value(body.imo_number),
        "callsign": _value(body.call_sign),
        "name": _value(body.vessel_name),
        "ship_type": _value(body.ship_type),
        **_dimensions(body.dimensions),
        "epfd": _value(body.epfd),
        "eta_month": _value(body.eta.month),
        "eta_day": _value(body.eta.day),
        "eta_hour": _value(body.eta.hour),
        "eta_minute": _value(body.eta.minute),
        "draught": _value(body.draught_m),
        "destination": _value(body.destination),
        "dte": _value(body.dte),
    }


def _sar(body) -> dict:
    return {
        "mmsi": body.mmsi,
        "altitude": _value(body.altitude_m),
        "sog": _value(body.speed_over_ground),
        "position_accuracy": body.position_accuracy,
        "lon": _value(body.longitude_deg),
        "lat": _value(body.latitude_deg),
        "cog": _value(body.course_over_ground),
        "timestamp": _value(body.timestamp),
        "altitude_sensor": int(body.altitude_sensor),
        "dte": body.dte,
        "assigned": body.assigned_flag,
        "raim": body.raim,
        "radio": body.radio_status,
    }


def _class_b(body) -> dict:
    return {
        "mmsi": body.mmsi,
        "sog": _value(body.speed_over_ground),
        "position_accuracy": body.position_accuracy,
        "lon": _value(body.longitude_deg),
        "lat": _value(body.latitude_deg),
        "cog": _value(body.course_over_ground),
        "true_heading": _value(body.true_heading),
        "timestamp": _value(body.timestamp),
        "cs_unit": body.class_b_cs_flag,
        "display": body.class_b_display_flag,
        "dsc": body.class_b_dsc_flag,
        "band": body.class_b_band_flag,
        "msg22": body.class_b_message22_flag,
        "assigned": body.assigned_flag,
        "raim": body.raim,
        "radio": body.radio_status,
    }


def _class_b_extended(body) -> dict:
    return {
        "mmsi": body.mmsi,
        "sog": _value(body.speed_over_ground),
        "position_accuracy": body.position_accuracy,
        "lon": _value(body.longitude_deg),
        "lat": _value(body.latitude_deg),
        "cog": _value(body.course_over_ground),
        "true_heading": _value(body.true_heading),
        "timestamp": _value(body.timestamp),
        "name": _value(body.vessel_name),
        "ship_type": _value(body.ship_type),
        **_dimensions(body.dimensions),
        "epfd": _value(body.epfd),
        "raim": body.raim,
        "dte": body.dte,
        "assigned": body.assigned_flag,
    }


def _aton(body) -> dict:
    name, extension = split_aton_name(_value(body.name) or "")
    return {
        "mmsi": body.mmsi,
        "aton_type": int(body.aton_type),
        "name": name,
        "name_extension": extension,
        "position_accuracy": body.position_accuracy,
        "lon": _value(body.longitude_deg),
        "lat": _value(body.latitude_deg),
        **_dimensions(body.dimensions),
        "epfd": _value(body.epfd),
        "timestamp": _value(body.timestamp),
        "off_position": body.off_position,
        "regional": body.aton_status,
        "raim": body.raim,
        "virtual_aton": body.virtual_aton,
        "assigned": body.assigned_flag,
    }


def _static_24a(body) -> dict:
    return {"mmsi": body.mmsi, "part_number": 0, "name": _value(body.vessel_name)}


def _static_24b(body) -> dict:
    record = {
        "mmsi": body.mmsi,
        "part_number": 1,
        "ship_type": _value(body.ship_type),
        "vendor_id": _value(body.vendor_id),
        "callsign": _value(body.call_sign),
    }
    extent = body.extent
    if isinstance(extent, Type24BExtent.MothershipMmsi):
        record["mothership_mmsi"] = extent.mmsi
    else:
        record.update(_dimensions(extent.dimensions))
    return record


CONVERTERS = (
    (PositionReportA, _position_a),
    (StaticAndVoyageA, _static_voyage),
    (SarAircraftPositionReport, _sar),
    (PositionReportB, _class_b),
    (ExtendedPositionReportB, _class_b_extended),
    (AidToNavigationReport, _aton),
    (StaticDataB24A, _static_24a),
    (StaticDataB24B, _static_24b),
)
TYPE_BY_TAG = {
    "type1": 1,
    "type2": 2,
    "type3": 3,
    "type5": 5,
    "type9": 9,
    "type18": 18,
    "type19": 19,
    "type21": 21,
    "type24a": 24,
    "type24b": 24,
}


class MarlinPyAdapter(Adapter):
    name = "marlin-py"
    package = "marlin-py"

    def parse(self, lines: Sequence[bytes]) -> Iterator[tuple[int, object]]:
        parser = AisParser.streaming()
        for number, line in enumerate(lines, start=1):
            parser.feed(line + b"\r\n")
            while True:
                try:
                    message = parser.next_message()
                except AisError as error:
                    yield number, ParseFailure(error)
                    continue
                if message is None:
                    break
                yield number, message

    def parse_bulk(self, lines: Sequence[bytes]) -> int:
        parser = AisParser.streaming()
        count = 0
        buffer = bytearray()
        for line in lines:
            buffer += line + b"\r\n"
            if len(buffer) >= CHUNK_BYTES:
                count += self._drain(parser, bytes(buffer))
                buffer.clear()
        if buffer:
            count += self._drain(parser, bytes(buffer))
        return count

    @staticmethod
    def _drain(parser: AisParser, chunk: bytes) -> int:
        parser.feed(chunk)
        count = 0
        while True:
            try:
                message = parser.next_message()
            except AisError:
                continue
            if message is None:
                return count
            count += 1

    def convert(self, native: object) -> dict:
        body = native.body  # type: ignore[attr-defined]
        if isinstance(body, Other):
            return {"message_type": body.msg_type, "unsupported": True}
        for body_type, converter in CONVERTERS:
            if isinstance(body, body_type):
                return {"message_type": TYPE_BY_TAG[native.type_tag], **converter(body)}  # type: ignore[attr-defined]
        return {"unsupported": True}
