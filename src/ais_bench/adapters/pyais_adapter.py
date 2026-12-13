"""pyais: `IterMessages` assembles multipart messages and `decode()` builds the message object.

Checksum: pyais does not check the checksum by default. With `checksum="enforce"` the adapter does what
`decode(..., error_if_checksum_invalid=True)` documents: it raises `InvalidNMEAChecksum` for a message whose
`is_valid` flag is false, and the message becomes a `ParseFailure`.

Documented conversions: pyais documents the positions of types 17, 22, and 23 in
0.1 minute units, so the adapter converts them to degrees.
"""

from __future__ import annotations

import enum
from collections.abc import Iterator, Sequence

from pyais.exceptions import InvalidNMEAChecksum
from pyais.stream import IterMessages

from ais_bench.adapters.base import Adapter, ParseFailure

RENAME = {
    "msg_type": "message_type",
    "status": "nav_status",
    "speed": "sog",
    "accuracy": "position_accuracy",
    "course": "cog",
    "heading": "true_heading",
    "shipname": "name",
    "to_bow": "dim_bow",
    "to_stern": "dim_stern",
    "to_port": "dim_port",
    "to_starboard": "dim_starboard",
    "seqno": "sequence",
    "partno": "part_number",
    "txrx": "txrx_mode",
    "zonesize": "zone_size",
    "interval": "report_interval",
    "quiet": "quiet_time",
    "aid_type": "aton_type",
    "virtual_aid": "virtual_aton",
    "cs": "cs_unit",
    "alt": "altitude",
    "gnss": "gnss_status",
    "name_ext": "name_extension",
    "power": "power_low",
    "mmsiseq1": "sequence1",
    "mmsiseq2": "sequence2",
    "mmsiseq3": "sequence3",
    "mmsiseq4": "sequence4",
}
PER_TYPE_RENAME = {
    1: {"second": "timestamp"},
    2: {"second": "timestamp"},
    3: {"second": "timestamp"},
    9: {"second": "timestamp"},
    18: {"second": "timestamp"},
    19: {"second": "timestamp"},
    21: {"second": "timestamp"},
    5: {"month": "eta_month", "day": "eta_day", "hour": "eta_hour", "minute": "eta_minute"},
    16: {
        "mmsi1": "mmsi_a",
        "offset1": "offset_a",
        "increment1": "increment_a",
        "mmsi2": "mmsi_b",
        "offset2": "offset_b",
        "increment2": "increment_b",
    },
    20: {f"number{n}": f"slots{n}" for n in range(1, 5)},
}
MINUTE_POSITIONS = {
    (17, "lat"),
    (17, "lon"),
    (22, "ne_lat"),
    (22, "ne_lon"),
    (22, "sw_lat"),
    (22, "sw_lon"),
    (23, "ne_lat"),
    (23, "ne_lon"),
    (23, "sw_lat"),
    (23, "sw_lon"),
}
DROPPED = {"turn", "full_name"}  # Rate of turn is not scored yet; full_name is derived from name and name_ext.


class PyaisAdapter(Adapter):
    name = "pyais"
    package = "pyais"
    checksum_modes = ("default", "enforce")

    def parse(self, lines: Sequence[bytes]) -> Iterator[tuple[int, object]]:
        current = [0]

        def feed() -> Iterator[bytes]:
            for number, line in enumerate(lines, start=1):
                current[0] = number
                yield line

        for message in IterMessages(feed()):
            number = current[0]
            try:
                if self.checksum == "enforce" and not message.is_valid:
                    raise InvalidNMEAChecksum(f"The checksum is invalid for message {message.raw!r}")
                yield number, message.decode()
            except Exception as error:
                yield number, ParseFailure(error)

    def convert(self, native: object) -> dict:
        decoded = native.asdict()  # type: ignore[attr-defined]
        type_id = decoded["msg_type"]
        rename = {**RENAME, **PER_TYPE_RENAME.get(type_id, {})}
        record = {}
        for key, value in decoded.items():
            if key in DROPPED:
                continue
            name = rename.get(key, key)
            if isinstance(value, enum.Enum):
                value = value.value
            elif isinstance(value, (bytes, bytearray)):
                value = bytes(value).hex()
            if (type_id, name) in MINUTE_POSITIONS and isinstance(value, float):
                value = value / 60
            record[name] = value
        return record
