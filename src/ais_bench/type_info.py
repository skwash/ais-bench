"""Plain-language names, purposes, and field notes for the message type pages.

The text is our own. The bit layouts, units, and sentinel values come from `generator/schema.py` and are not
repeated here.
"""

from __future__ import annotations

TYPE_INFO: dict[int, tuple[str, str]] = {
    1: (
        "Position report, scheduled",
        "A Class A ship sends its position, speed, course, and navigation status on a regular schedule. Type 1 is the "
        "normal report that a ship sends while it uses its own schedule. Types 1, 2, and 3 have the same layout.",
    ),
    2: (
        "Position report, assigned schedule",
        "A Class A ship sends this report when a base station has assigned a reporting schedule to it. The fields are "
        "the same as the fields of type 1.",
    ),
    3: (
        "Position report, special",
        "A Class A ship sends this report as an answer to an interrogation. The fields are the same as the fields of "
        "type 1.",
    ),
    4: (
        "Base station report",
        "A shore station sends the UTC date and time and its own position. Other stations use the time to stay in "
        "step. Type 11 has the same layout.",
    ),
    5: (
        "Static and voyage data",
        "A Class A ship sends its identity, its size, its ship type, its draught, its destination, and its estimated "
        "time of arrival. The message has 424 bits, so it needs two NMEA sentences.",
    ),
    6: (
        "Addressed binary message",
        "A station sends application data to one other station. The message holds a data block with an application "
        "identifier. The receiver can answer with type 7.",
    ),
    7: (
        "Binary acknowledge",
        "A station confirms that it received addressed binary messages. One message can confirm up to four senders.",
    ),
    8: (
        "Binary broadcast message",
        "A station sends application data to all stations in range. The data block has an application identifier. "
        "Weather and water level reports use this type.",
    ),
    9: (
        "Standard SAR aircraft position report",
        "An aircraft on a search and rescue mission sends its position, speed, course, and altitude.",
    ),
    10: (
        "UTC and date inquiry",
        "A station asks another station for the UTC date and time. The answer is a type 11 message.",
    ),
    11: (
        "UTC and date response",
        "A station answers a type 10 inquiry with the UTC date and time and its position. The layout is the same as "
        "the layout of type 4.",
    ),
    12: (
        "Addressed safety-related message",
        "A station sends a short text about safety to one other station. The receiver can answer with type 13.",
    ),
    13: (
        "Safety-related acknowledgment",
        "A station confirms that it received addressed safety messages. One message can confirm up to four senders.",
    ),
    14: (
        "Safety-related broadcast message",
        "A station sends a short text about safety to all stations in range. Search and rescue transponders use it "
        "for test and alert text.",
    ),
    15: (
        "Interrogation",
        "A station asks one or two other stations to send a message of a given type. The message asks for up to "
        "three replies.",
    ),
    16: (
        "Assignment mode command",
        "A base station tells one or two stations when to send their reports. It sets a slot offset and a reporting "
        "interval for each station.",
    ),
    17: (
        "DGNSS broadcast binary message",
        "A base station sends position correction data for satellite navigation receivers. The message holds the "
        "position of the reference point and the correction data.",
    ),
    18: (
        "Standard Class B position report",
        "A Class B transponder sends its position, speed, and course. It carries flags for the radio and display "
        "functions of the unit.",
    ),
    19: (
        "Extended Class B position report",
        "A Class B transponder sends its position, together with its name, ship type, and size. Newer transponders "
        "send type 18 and type 24 instead.",
    ),
    20: (
        "Data link management message",
        "A base station reserves radio slots for its own use. One message holds up to four reservations.",
    ),
    21: (
        "Aid to navigation report",
        "A buoy, a light, or another aid to navigation sends its type, its name, its position, and its size. A real "
        "station or a virtual one can send it.",
    ),
    22: (
        "Channel management",
        "A base station sets the radio channels, the power, and the transmit mode for a region. The message applies "
        "to an area or to up to two named stations.",
    ),
    23: (
        "Group assignment command",
        "A base station tells all stations of a chosen type, in a chosen area, how to send. It sets the transmit "
        "mode, the reporting interval, and a quiet time.",
    ),
    24: (
        "Class B static data report",
        "A Class B transponder sends its static data in two parts. Part A holds the ship name. Part B holds the ship "
        "type, the vendor, the call sign, and the size.",
    ),
    25: (
        "Single slot binary message",
        "A station sends a short application data block that fits in one radio slot. The message goes to all "
        "stations or to one station.",
    ),
    26: (
        "Multiple slot binary message",
        "A station sends a long application data block in up to five radio slots. The message goes to all stations or "
        "to one station. It ends with a radio status field.",
    ),
    27: (
        "Long-range AIS broadcast message",
        "A station sends a short position report that a satellite can receive. The position has less precision than "
        "the position of type 1.",
    ),
}

FIELD_NOTES: dict[str, str] = {
    "message_type": "The message type number.",
    "repeat": "How many times a repeater has sent the message again.",
    "mmsi": "Maritime Mobile Service Identity of the sender.",
    "nav_status": "Navigation status code, such as under way or at anchor.",
    "rot": "Rate of turn. The raw value is not a plain number of degrees per minute.",
    "sog": "Speed over ground.",
    "position_accuracy": "True when the position has high accuracy.",
    "lon": "Longitude. Positive is east.",
    "lat": "Latitude. Positive is north.",
    "cog": "Course over ground.",
    "true_heading": "Direction in which the bow points.",
    "timestamp": "Second of the UTC minute at which the position was found.",
    "maneuver": "Special maneuver indicator.",
    "spare": "Reserved bits.",
    "spare_tail": "Reserved bits at the end of the message.",
    "raim": "True when the receiver uses integrity monitoring.",
    "radio": "Radio status for the communication state.",
    "year": "UTC year.",
    "month": "UTC month.",
    "day": "UTC day.",
    "hour": "UTC hour.",
    "minute": "UTC minute.",
    "second": "UTC second.",
    "epfd": "Type of the electronic position fixing device.",
    "ais_version": "Version of the AIS standard that the sender follows.",
    "imo": "IMO ship number.",
    "callsign": "Radio call sign.",
    "name": "Name of the ship or the aid.",
    "ship_type": "Ship and cargo type code.",
    "dim_bow": "Distance from the antenna to the bow.",
    "dim_stern": "Distance from the antenna to the stern.",
    "dim_port": "Distance from the antenna to the port side.",
    "dim_starboard": "Distance from the antenna to the starboard side.",
    "eta_month": "Estimated month of arrival.",
    "eta_day": "Estimated day of arrival.",
    "eta_hour": "Estimated hour of arrival.",
    "eta_minute": "Estimated minute of arrival.",
    "draught": "Maximum present static draught.",
    "destination": "Destination text.",
    "dte": "False when a data terminal is ready.",
    "sequence": "Sequence number of the message, from 0 to 3.",
    "dest_mmsi": "MMSI of the station that receives the message.",
    "retransmit": "True when the message is a retransmission.",
    "dac": "Designated area code. It names the region that owns the data block.",
    "fid": "Functional identifier of the data block.",
    "data": "Data block. The bits are opaque to the layout.",
    "altitude": "Altitude of the aircraft.",
    "altitude_sensor": "Source of the altitude value.",
    "assigned": "True when the station uses an assigned mode.",
    "text": "Message text in 6-bit characters.",
    "reserved_regional": "Bits reserved for regional use.",
    "cs_unit": "True for a carrier-sense unit, false for a self-organizing one.",
    "display": "True when the unit has a display.",
    "dsc": "True when the unit has a DSC function.",
    "band": "True when the unit can use the whole marine band.",
    "msg22": "True when the unit accepts a channel management message.",
    "aton_type": "Type code of the aid to navigation.",
    "off_position": "True when a floating aid has moved off its position.",
    "regional": "Bits reserved for regional use.",
    "virtual_aton": "True when the aid exists only as a message.",
    "name_extension": "Second part of a name that is longer than 20 characters.",
    "channel_a": "Channel number of the first channel.",
    "channel_b": "Channel number of the second channel.",
    "txrx_mode": "Transmit and receive mode.",
    "power_low": "True for low power.",
    "ne_lon": "Longitude of the north-east corner of the area.",
    "ne_lat": "Latitude of the north-east corner of the area.",
    "sw_lon": "Longitude of the south-west corner of the area.",
    "sw_lat": "Latitude of the south-west corner of the area.",
    "addressed": "True when the message goes to named stations.",
    "band_a": "Bandwidth flag of the first channel.",
    "band_b": "Bandwidth flag of the second channel.",
    "zone_size": "Size of the transition zone around the area.",
    "dest_mmsi1": "MMSI of the first addressed station.",
    "dest_mmsi2": "MMSI of the second addressed station.",
    "station_type": "Type of the stations that the command applies to.",
    "spare_mid": "Reserved bits in the middle of the message.",
    "report_interval": "Reporting interval code.",
    "quiet_time": "Number of minutes that the stations stay quiet.",
    "part_number": "Part of the message: 0 is part A, 1 is part B.",
    "vendor_id": "Identifier of the unit vendor.",
    "unit_model": "Model code of the unit.",
    "serial_number": "Serial number of the unit.",
    "mothership_mmsi": "MMSI of the mother ship of an auxiliary craft.",
    "structured": "True when the data block starts with an application identifier.",
    "application_id": "Application identifier of the data block.",
    "gnss_status": "False when a GNSS position is in use.",
    "mmsi_a": "MMSI of the first station.",
    "offset_a": "Slot offset for the first station.",
    "increment_a": "Slot increment for the first station.",
    "mmsi_b": "MMSI of the second station.",
    "offset_b": "Slot offset for the second station.",
    "increment_b": "Slot increment for the second station.",
    "type1_1": "Message type that the first station is to send.",
    "offset1_1": "Slot offset of the first requested reply.",
    "type1_2": "Second message type that the first station is to send.",
    "offset1_2": "Slot offset of the second requested reply.",
    "type2_1": "Message type that the second station is to send.",
    "offset2_1": "Slot offset of the reply of the second station.",
}

FIELD_NOTE_PATTERNS: dict[str, str] = {
    "mmsi": "MMSI of station {n}.",
    "sequence": "Sequence number for station {n}.",
    "offset": "Slot offset of entry {n}.",
    "slots": "Number of slots of reservation {n}.",
    "timeout": "Time-out of reservation {n}.",
    "increment": "Slot increment of reservation {n}.",
}
