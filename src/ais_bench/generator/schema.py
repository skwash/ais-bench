"""Declarative bit layouts for AIS message types 1-27 (ITU-R M.1371-5).

The encoder and the golden-file writer both read this table, so the golden
file cannot drift from the bits that the encoder writes. The canonical field
names and units defined here are the target of every library adapter.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum


class Kind(Enum):
    UINT = "uint"
    INT = "int"
    BOOL = "bool"
    TEXT = "text"  # 6-bit ASCII, padded with "@"
    RAW = "raw"  # opaque bits, such as application payloads


@dataclass(frozen=True, slots=True)
class Field:
    """One field of a message layout.

    `bits` is None for a variable-length tail. A tail uses `max_bits`, and
    `step` is the size of one unit of its length (6 for text, 1 for raw).
    `scale` divides the raw integer to give the canonical value in `unit`.
    `not_available` is the raw sentinel that means "no data".
    """

    name: str
    bits: int | None
    kind: Kind = Kind.UINT
    scale: float = 1.0
    unit: str = ""
    not_available: int | None = None
    max_bits: int | None = None
    step: int = 1

    def __post_init__(self) -> None:
        if self.bits is None:
            if self.max_bits is None:
                raise ValueError(f"{self.name}: a tail field needs max_bits")
        elif self.bits <= 0:
            raise ValueError(f"{self.name}: bits must be positive")

    @property
    def is_tail(self) -> bool:
        return self.bits is None


@dataclass(frozen=True, slots=True)
class Layout:
    """One concrete bit layout of a message type.

    `fixed` names fields that hold a constant value in this layout. The
    discriminator of a layout, such as the part number of type 24, is one of
    these. A layout has at most one tail. Fields after the tail, such as the
    radio status of type 26, count from the end of the message.
    """

    name: str
    fields: tuple[Field, ...]
    fixed: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        names = [f.name for f in self.fields]
        if len(names) != len(set(names)):
            raise ValueError(f"layout {self.name}: duplicate field names")
        if sum(f.is_tail for f in self.fields) > 1:
            raise ValueError(f"layout {self.name}: at most one tail field is allowed")
        for fixed_name in self.fixed:
            if fixed_name not in names:
                raise ValueError(f"layout {self.name}: fixed field {fixed_name} is missing")

    @property
    def min_bits(self) -> int:
        return sum(f.bits or 0 for f in self.fields)

    @property
    def max_bits(self) -> int:
        return sum(f.bits if f.bits is not None else f.max_bits or 0 for f in self.fields)

    @property
    def has_tail(self) -> bool:
        return any(f.is_tail for f in self.fields)


@dataclass(frozen=True, slots=True)
class MessageSchema:
    type_id: int
    name: str
    layouts: tuple[Layout, ...]

    def layout(self, name: str) -> Layout:
        for candidate in self.layouts:
            if candidate.name == name:
                return candidate
        raise KeyError(f"type {self.type_id} has no layout {name}")


MAX_MESSAGE_BITS = 1008  # five slots, the longest message the spec allows


def _uint(name: str, bits: int, **kw) -> Field:
    return Field(name, bits, Kind.UINT, **kw)


def _int(name: str, bits: int, **kw) -> Field:
    return Field(name, bits, Kind.INT, **kw)


def _bool(name: str) -> Field:
    return Field(name, 1, Kind.BOOL)


def _text(name: str, chars: int) -> Field:
    return Field(name, chars * 6, Kind.TEXT)


def _spare(bits: int, tag: str = "") -> Field:
    return Field(f"spare{tag}", bits, Kind.UINT)


def _raw_tail(name: str, max_bits: int) -> Field:
    return Field(name, None, Kind.RAW, max_bits=max_bits)


def _text_tail(name: str, max_chars: int) -> Field:
    return Field(name, None, Kind.TEXT, max_bits=max_chars * 6, step=6)


# Position fields. 1/10000 minute for 28/27 bits, 1/10 minute for 18/17 bits.
LON_28 = _int("lon", 28, scale=600000.0, unit="deg", not_available=181 * 600000)
LAT_27 = _int("lat", 27, scale=600000.0, unit="deg", not_available=91 * 600000)
LON_18 = _int("lon", 18, scale=600.0, unit="deg", not_available=181 * 600)
LAT_17 = _int("lat", 17, scale=600.0, unit="deg", not_available=91 * 600)

HEADER = (_uint("message_type", 6), _uint("repeat", 2), _uint("mmsi", 30))

DIMENSIONS = (
    _uint("dim_bow", 9, unit="m"),
    _uint("dim_stern", 9, unit="m"),
    _uint("dim_port", 6, unit="m"),
    _uint("dim_starboard", 6, unit="m"),
)

_POSITION_CLASS_A = HEADER + (
    _uint("nav_status", 4, not_available=15),
    _int("rot", 8, not_available=-128),
    _uint("sog", 10, scale=10.0, unit="kn", not_available=1023),
    _bool("position_accuracy"),
    LON_28,
    LAT_27,
    _uint("cog", 12, scale=10.0, unit="deg", not_available=3600),
    _uint("true_heading", 9, unit="deg", not_available=511),
    _uint("timestamp", 6, unit="s", not_available=60),
    _uint("maneuver", 2, not_available=0),
    _spare(3),
    _bool("raim"),
    _uint("radio", 19),
)

_BASE_STATION = HEADER + (
    _uint("year", 14, not_available=0),
    _uint("month", 4, not_available=0),
    _uint("day", 5, not_available=0),
    _uint("hour", 5, not_available=24),
    _uint("minute", 6, not_available=60),
    _uint("second", 6, not_available=60),
    _bool("position_accuracy"),
    LON_28,
    LAT_27,
    _uint("epfd", 4),
    _spare(10),
    _bool("raim"),
    _uint("radio", 19),
)

_STATIC_VOYAGE = (
    HEADER
    + (
        _uint("ais_version", 2),
        _uint("imo", 30, not_available=0),
        _text("callsign", 7),
        _text("name", 20),
        _uint("ship_type", 8),
    )
    + DIMENSIONS
    + (
        _uint("epfd", 4),
        _uint("eta_month", 4, not_available=0),
        _uint("eta_day", 5, not_available=0),
        _uint("eta_hour", 5, not_available=24),
        _uint("eta_minute", 6, not_available=60),
        _uint("draught", 8, scale=10.0, unit="m"),
        _text("destination", 20),
        _bool("dte"),
        _spare(1),
    )
)

_ADDRESSED_PREFIX = HEADER + (
    _uint("sequence", 2),
    _uint("dest_mmsi", 30),
    _bool("retransmit"),
    _spare(1),
)

_ACK_SLOTS = tuple(f for n in range(1, 5) for f in (_uint(f"mmsi{n}", 30), _uint(f"sequence{n}", 2)))


def _ack_layout(type_id: int, count: int) -> Layout:
    return Layout(
        f"acks_{count}",
        HEADER + (_spare(2),) + _ACK_SLOTS[: count * 2],
        fixed={"message_type": type_id},
    )


_INTERROGATION = HEADER + (
    _spare(2),
    _uint("mmsi1", 30),
    _uint("type1_1", 6),
    _uint("offset1_1", 12),
    _spare(2, "1"),
    _uint("type1_2", 6),
    _uint("offset1_2", 12),
    _spare(2, "2"),
    _uint("mmsi2", 30),
    _uint("type2_1", 6),
    _uint("offset2_1", 12),
    _spare(2, "3"),
)


def _interrogation_layout(name: str, bits: int) -> Layout:
    kept: list[Field] = []
    total = 0
    for f in _INTERROGATION:
        if total + (f.bits or 0) > bits:
            break
        kept.append(f)
        total += f.bits or 0
    return Layout(name, tuple(kept))


def _assignment_station(suffix: str) -> tuple[Field, ...]:
    return (
        _uint(f"mmsi_{suffix}", 30),
        _uint(f"offset_{suffix}", 12),
        _uint(f"increment_{suffix}", 10),
    )


def _reservation(n: int) -> tuple[Field, ...]:
    return (
        _uint(f"offset{n}", 12),
        _uint(f"slots{n}", 4),
        _uint(f"timeout{n}", 3),
        _uint(f"increment{n}", 11),
    )


def _reservation_layout(count: int) -> Layout:
    fields: tuple[Field, ...] = HEADER + (_spare(2),)
    for n in range(1, count + 1):
        fields += _reservation(n)
    used = fields_bits(fields)
    padded = ((used + 7) // 8) * 8 if used < 160 else used
    if padded > used:
        fields += (_spare(padded - used, "_tail"),)
    return Layout(f"reservations_{count}", fields)


def fields_bits(fields: tuple[Field, ...]) -> int:
    return sum(f.bits or 0 for f in fields)


def _corner(prefix: str) -> tuple[Field, ...]:
    return (
        _int(f"{prefix}_lon", 18, scale=600.0, unit="deg", not_available=181 * 600),
        _int(f"{prefix}_lat", 17, scale=600.0, unit="deg", not_available=91 * 600),
    )


_CHANNEL_MANAGEMENT_HEAD = HEADER + (
    _spare(2),
    _uint("channel_a", 12),
    _uint("channel_b", 12),
    _uint("txrx_mode", 4),
    _bool("power_low"),
)
_CHANNEL_MANAGEMENT_TAIL = (
    _bool("addressed"),
    _bool("band_a"),
    _bool("band_b"),
    _uint("zone_size", 3),
    _spare(23, "_tail"),
)

_CLASS_B_POSITION_HEAD = HEADER + (
    _uint("reserved_regional", 8),
    _uint("sog", 10, scale=10.0, unit="kn", not_available=1023),
    _bool("position_accuracy"),
    LON_28,
    LAT_27,
    _uint("cog", 12, scale=10.0, unit="deg", not_available=3600),
    _uint("true_heading", 9, unit="deg", not_available=511),
    _uint("timestamp", 6, unit="s", not_available=60),
)


def _short_binary_layout(addressed: bool, structured: bool, max_total: int, with_radio: bool) -> Layout:
    prefix = HEADER + (_bool("addressed"), _bool("structured"))
    middle: tuple[Field, ...] = ()
    if addressed:
        middle += (_uint("dest_mmsi", 30),)
    if structured:
        middle += (_uint("application_id", 16),)
    radio = (_uint("radio", 20),) if with_radio else ()
    used = fields_bits(prefix + middle + radio)
    name = ("addressed" if addressed else "broadcast") + ("_structured" if structured else "_plain")
    return Layout(
        name,
        prefix + middle + (_raw_tail("data", max_total - used),) + radio,
        fixed={"addressed": int(addressed), "structured": int(structured)},
    )


MESSAGE_SCHEMAS: dict[int, MessageSchema] = {}


def _register(type_id: int, name: str, *layouts: Layout) -> None:
    pinned = tuple(replace(layout, fixed={**layout.fixed, "message_type": type_id}) for layout in layouts)
    MESSAGE_SCHEMAS[type_id] = MessageSchema(type_id, name, pinned)


for _type, _name in ((1, "position_report_scheduled"), (2, "position_report_assigned"), (3, "position_report_special")):
    _register(_type, _name, Layout("class_a", _POSITION_CLASS_A, fixed={"message_type": _type}))

_register(4, "base_station_report", Layout("base_station", _BASE_STATION, fixed={"message_type": 4}))
_register(5, "static_and_voyage", Layout("static_voyage", _STATIC_VOYAGE, fixed={"message_type": 5}))
_register(
    6,
    "addressed_binary",
    Layout(
        "addressed_binary",
        _ADDRESSED_PREFIX + (_uint("dac", 10), _uint("fid", 6), _raw_tail("data", 920 - 16)),
        fixed={"message_type": 6},
    ),
)
_register(7, "binary_acknowledge", *(_ack_layout(7, n) for n in range(1, 5)))
_register(
    8,
    "broadcast_binary",
    Layout(
        "broadcast_binary",
        HEADER + (_spare(2), _uint("dac", 10), _uint("fid", 6), _raw_tail("data", 952)),
        fixed={"message_type": 8},
    ),
)
_register(
    9,
    "sar_aircraft_position",
    Layout(
        "sar_aircraft",
        HEADER
        + (
            _uint("altitude", 12, unit="m", not_available=4095),
            _uint("sog", 10, unit="kn", not_available=1023),
            _bool("position_accuracy"),
            LON_28,
            LAT_27,
            _uint("cog", 12, scale=10.0, unit="deg", not_available=3600),
            _uint("timestamp", 6, unit="s", not_available=60),
            _bool("altitude_sensor"),
            _spare(7),
            _bool("dte"),
            _spare(3, "_tail"),
            _bool("assigned"),
            _bool("raim"),
            _uint("radio", 20),
        ),
        fixed={"message_type": 9},
    ),
)
_register(
    10,
    "utc_date_inquiry",
    Layout("utc_inquiry", HEADER + (_spare(2), _uint("dest_mmsi", 30), _spare(2, "_tail")), fixed={"message_type": 10}),
)
_register(11, "utc_date_response", Layout("base_station", _BASE_STATION, fixed={"message_type": 11}))
_register(
    12,
    "addressed_safety_text",
    Layout("addressed_text", _ADDRESSED_PREFIX + (_text_tail("text", 156),), fixed={"message_type": 12}),
)
_register(13, "safety_acknowledge", *(_ack_layout(13, n) for n in range(1, 5)))
_register(
    14,
    "broadcast_safety_text",
    Layout("broadcast_text", HEADER + (_spare(2), _text_tail("text", 161)), fixed={"message_type": 14}),
)
_register(
    15,
    "interrogation",
    *(_interrogation_layout(f"bits_{bits}", bits) for bits in (88, 110, 160)),
)
_register(
    16,
    "assignment_mode_command",
    Layout(
        "one_station",
        HEADER + (_spare(2),) + _assignment_station("a") + (_spare(4, "_tail"),),
        fixed={"message_type": 16},
    ),
    Layout(
        "two_stations",
        HEADER + (_spare(2),) + _assignment_station("a") + _assignment_station("b"),
        fixed={"message_type": 16},
    ),
)
_register(
    17,
    "dgnss_broadcast",
    Layout(
        "dgnss",
        HEADER + (_spare(2), LON_18, LAT_17, _spare(5, "_tail"), _raw_tail("data", 736)),
        fixed={"message_type": 17},
    ),
)
_register(
    18,
    "class_b_position",
    Layout(
        "class_b",
        _CLASS_B_POSITION_HEAD
        + (
            _spare(2),
            _bool("cs_unit"),
            _bool("display"),
            _bool("dsc"),
            _bool("band"),
            _bool("msg22"),
            _bool("assigned"),
            _bool("raim"),
            _uint("radio", 20),
        ),
        fixed={"message_type": 18},
    ),
)
_register(
    19,
    "class_b_extended_position",
    Layout(
        "class_b_extended",
        _CLASS_B_POSITION_HEAD
        + (_spare(4), _text("name", 20), _uint("ship_type", 8))
        + DIMENSIONS
        + (_uint("epfd", 4), _bool("raim"), _bool("dte"), _bool("assigned"), _spare(4, "_tail")),
        fixed={"message_type": 19},
    ),
)
_register(
    20,
    "data_link_management",
    *(_reservation_layout(count) for count in range(1, 5)),
)
_register(
    21,
    "aid_to_navigation",
    Layout(
        "aton",
        HEADER[:2]
        + (_uint("mmsi", 30), _uint("aton_type", 5), _text("name", 20), _bool("position_accuracy"), LON_28, LAT_27)
        + DIMENSIONS
        + (
            _uint("epfd", 4),
            _uint("timestamp", 6, unit="s", not_available=60),
            _bool("off_position"),
            _uint("regional", 8),
            _bool("raim"),
            _bool("virtual_aton"),
            _bool("assigned"),
            _spare(1),
            _text_tail("name_extension", 14),
        ),
        fixed={"message_type": 21},
    ),
)
_register(
    22,
    "channel_management",
    Layout(
        "broadcast_area",
        _CHANNEL_MANAGEMENT_HEAD + _corner("ne") + _corner("sw") + _CHANNEL_MANAGEMENT_TAIL,
        fixed={"message_type": 22, "addressed": 0},
    ),
    Layout(
        "addressed_stations",
        _CHANNEL_MANAGEMENT_HEAD
        + (_uint("dest_mmsi1", 30), _spare(5, "1"), _uint("dest_mmsi2", 30), _spare(5, "2"))
        + _CHANNEL_MANAGEMENT_TAIL,
        fixed={"message_type": 22, "addressed": 1},
    ),
)
_register(
    23,
    "group_assignment",
    Layout(
        "group",
        HEADER
        + (_spare(2),)
        + _corner("ne")
        + _corner("sw")
        + (
            _uint("station_type", 4),
            _uint("ship_type", 8),
            _spare(22, "_mid"),
            _uint("txrx_mode", 2),
            _uint("report_interval", 4),
            _uint("quiet_time", 4),
            _spare(6, "_tail"),
        ),
        fixed={"message_type": 23},
    ),
)
_PART_HEAD = HEADER + (_uint("part_number", 2),)
_register(
    24,
    "class_b_static",
    Layout("part_a", _PART_HEAD + (_text("name", 20),), fixed={"message_type": 24, "part_number": 0}),
    Layout(
        "part_b",
        _PART_HEAD
        + (
            _uint("ship_type", 8),
            _text("vendor_id", 3),
            _uint("unit_model", 4),
            _uint("serial_number", 20),
            _text("callsign", 7),
        )
        + DIMENSIONS
        + (_spare(6),),
        fixed={"message_type": 24, "part_number": 1},
    ),
    Layout(
        "part_b_auxiliary",
        _PART_HEAD
        + (
            _uint("ship_type", 8),
            _text("vendor_id", 3),
            _uint("unit_model", 4),
            _uint("serial_number", 20),
            _text("callsign", 7),
            _uint("mothership_mmsi", 30),
            _spare(6),
        ),
        fixed={"message_type": 24, "part_number": 1},
    ),
)
_register(
    25,
    "single_slot_binary",
    *(
        _short_binary_layout(addressed, structured, 168, with_radio=False)
        for addressed in (False, True)
        for structured in (False, True)
    ),
)
_register(
    26,
    "multi_slot_binary",
    *(
        _short_binary_layout(addressed, structured, 1004, with_radio=True)
        for addressed in (False, True)
        for structured in (False, True)
    ),
)
_register(
    27,
    "long_range_position",
    Layout(
        "long_range",
        HEADER
        + (
            _bool("position_accuracy"),
            _bool("raim"),
            _uint("nav_status", 4, not_available=15),
            LON_18,
            LAT_17,
            _uint("sog", 6, unit="kn", not_available=63),
            _uint("cog", 9, unit="deg", not_available=511),
            _bool("gnss_status"),
            _spare(1),
        ),
        fixed={"message_type": 27},
    ),
)
