"""libais: `NmeaQueue` assembles multipart messages and decodes them.

The queue drops a message that fails to decode and logs the error, so a failure
shows up as a missing record.

Documented conversions: none for units. libais returns degrees for every position.
The adapter splits the type 21 name at the 20-character boundary, because libais
appends the name extension to `name`. It inverts `gnss` of type 27, which libais
sets to the inverse of the wire bit.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence

from ais.nmea_queue import NmeaQueue

from ais_bench.adapters.base import Adapter, ParseFailure, split_aton_name

RENAME = {
    "id": "message_type",
    "repeat_indicator": "repeat",
    "x": "lon",
    "y": "lat",
    "special_manoeuvre": "maneuver",
    "imo_num": "imo",
    "type_and_cargo": "ship_type",
    "dim_a": "dim_bow",
    "dim_b": "dim_stern",
    "dim_c": "dim_port",
    "dim_d": "dim_starboard",
    "fix_type": "epfd",
    "alt": "altitude",
    "alt_sensor": "altitude_sensor",
    "assigned_mode": "assigned",
    "seq_num": "sequence",
    "retransmitted": "retransmit",
    "part_num": "part_number",
    "off_pos": "off_position",
    "aton_status": "regional",
    "gnss": "gnss_status",
}
PER_TYPE_RENAME = {
    5: {"eta_month": "eta_month"},
    15: {
        "mmsi_1": "mmsi1",
        "msg_1_1": "type1_1",
        "slot_offset_1_1": "offset1_1",
        "dest_msg_1_2": "type1_2",
        "slot_offset_1_2": "offset1_2",
        "mmsi_2": "mmsi2",
        "msg_2": "type2_1",
        "slot_offset_2": "offset2_1",
    },
    16: {"dest_mmsi_a": "mmsi_a", "inc_a": "increment_a", "dest_mmsi_b": "mmsi_b", "inc_b": "increment_b"},
    18: {
        "unit_flag": "cs_unit",
        "display_flag": "display",
        "dsc_flag": "dsc",
        "band_flag": "band",
        "m22_flag": "msg22",
        "mode_flag": "assigned",
    },
    22: {
        "chan_a": "channel_a",
        "chan_b": "channel_b",
        "x1": "ne_lon",
        "y1": "ne_lat",
        "x2": "sw_lon",
        "y2": "sw_lat",
        "chan_a_bandwidth": "band_a",
        "chan_b_bandwidth": "band_b",
        "dest_mmsi_1": "dest_mmsi1",
        "dest_mmsi_2": "dest_mmsi2",
    },
    23: {
        "x1": "ne_lon",
        "y1": "ne_lat",
        "x2": "sw_lon",
        "y2": "sw_lat",
        "interval_raw": "report_interval",
        "quiet": "quiet_time",
    },
}
DROPPED = {
    "rot",
    "rot_over_range",
    "spare",
    "spare2",
    "spare3",
    "spare4",
    "sync_state",
    "slot_timeout",
    "received_stations",
    "slot_number",
    "utc_hour",
    "utc_min",
    "utc_spare",
    "keep_flag",
    "slot_increment",
    "slots_to_allocate",
    "transmission_ctl",
    "commstate_flag",
    "commstate_cs_fill",
    "slot_offset",
    "submessage",
    "slot_num",
    "utc_hour_min",
}


logging.getLogger("ais").setLevel(logging.CRITICAL)  # libais logs every decode error to stderr.


class LibaisPyAdapter(Adapter):
    name = "libais-py"
    package = "libais"

    def parse(self, lines: Sequence[bytes]) -> Iterator[tuple[int, object]]:
        queue = NmeaQueue()
        for number, line in enumerate(lines, start=1):
            try:
                queue.put(line.decode("latin-1"), number)
                assembled = queue.GetOrNone()
            except Exception as error:
                yield number, ParseFailure(error)
                continue
            if assembled and "decoded" in assembled:
                yield number, assembled["decoded"]

    def convert(self, native: object) -> dict:
        decoded: dict = native  # type: ignore[assignment]
        type_id = decoded["id"]
        rename = {**RENAME, **PER_TYPE_RENAME.get(type_id, {})}
        record = {}
        for key, value in decoded.items():
            if key in DROPPED:
                continue
            if key == "acks":
                for n, (mmsi, sequence) in enumerate(value, start=1):
                    record[f"mmsi{n}"] = mmsi
                    record[f"sequence{n}"] = sequence
            elif key == "reservations":
                for n, slot in enumerate(value, start=1):
                    record[f"offset{n}"] = slot["offset"]
                    record[f"slots{n}"] = slot["num_slots"]
                    record[f"timeout{n}"] = slot["timeout"]
                    record[f"increment{n}"] = slot["incr"]
            else:
                record[rename.get(key, key)] = value
        if type_id == 21 and "name" in record:
            record["name"], record["name_extension"] = split_aton_name(record["name"])
        if type_id == 27 and "gnss_status" in record:
            record["gnss_status"] = not record["gnss_status"]  # libais sets `gnss` to the inverse of the wire bit.
        return record
