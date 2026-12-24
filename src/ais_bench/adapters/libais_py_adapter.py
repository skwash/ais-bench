"""libais: `NmeaQueue` assembles multipart messages and decodes them.

The queue drops a message that fails to decode and logs the error, so a failure
shows up as a missing record.

Documented conversions: none for units. libais returns degrees for every position.
The adapter splits the type 21 name at the 20-character boundary, because libais
appends the name extension to `name`. It inverts `gnss` of type 27, which libais
sets to the inverse of the wire bit.

libais splits the radio status (the communication state) into its components.
The adapter joins them again (ITU-R M.1371, SOTDMA and ITDMA communication
state), only when the binding returns enough to know every bit:

- Types 1, 2, 3, 4, 9, and 11: always.
- Type 18: only for a carrier sense unit. The binding returns no `sync_state`
  for the other units.
- Type 26: ITDMA, and SOTDMA with slot time-out 0 or 1. The binding returns no
  `slot_timeout`. A slot offset or a UTC time shows that it is 0 or 1. A slot
  number (2, 4, 6) or a station count (3, 5, 7) does not.

In the other cases `radio` stays absent, so the scorer sees the gap.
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


RADIO_TYPES = {1, 2, 3, 4, 9, 11, 18, 26}
SELECTOR_TYPES = {9, 18, 26}  # A 20-bit radio status: the first bit selects SOTDMA (0) or ITDMA (1).


def radio_status(decoded: dict) -> int | None:
    """Join the libais communication state components into the radio status. None if a bit is unknown."""
    if "commstate_cs_fill" in decoded:  # A type 18 carrier sense unit has a fill value and no state.
        return decoded["commstate_flag"] << 19 | decoded["commstate_cs_fill"]
    sync_state = decoded.get("sync_state")
    if sync_state is None:
        return None
    if "slot_increment" in decoded:  # ITDMA
        state = decoded["slot_increment"] << 4 | decoded["slots_to_allocate"] << 1 | decoded["keep_flag"]
        selector = 1
    else:  # SOTDMA: the slot time-out decides what the 14-bit sub message holds.
        slot_timeout = decoded.get("slot_timeout")
        if "slot_offset" in decoded:
            implied, sub_message = 0, decoded["slot_offset"]
        elif "utc_hour" in decoded:
            implied, sub_message = 1, decoded["utc_hour"] << 9 | decoded["utc_min"] << 2 | decoded["utc_spare"]
        else:
            implied, sub_message = None, decoded.get("slot_number", decoded.get("received_stations"))
        slot_timeout = implied if slot_timeout is None else slot_timeout
        if slot_timeout is None or sub_message is None:
            return None
        state = slot_timeout << 14 | sub_message
        selector = 0
    radio = sync_state << 17 | state
    if decoded["id"] in SELECTOR_TYPES:
        radio |= selector << 19
    return radio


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
        if type_id in RADIO_TYPES and (radio := radio_status(decoded)) is not None:
            record["radio"] = radio
        if type_id == 21 and "name" in record:
            record["name"], record["name_extension"] = split_aton_name(record["name"])
        if type_id == 27 and "gnss_status" in record:
            record["gnss_status"] = not record["gnss_status"]  # libais sets `gnss` to the inverse of the wire bit.
        return record
