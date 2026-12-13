"""Links from AIS message type numbers to their pages.

Every message type has a page on this site (`type-<n>.html`). That page is the primary link. The external
references (the gpsd AIVDM page, the ITU-R M.1371 page, and the USCG Navigation Center pages) are secondary links
for the type pages. This table is the only place that holds these URLs.
"""

from __future__ import annotations

from html import escape

NAVCEN = "https://navcen.uscg.gov"
CLASS_A_URL = f"{NAVCEN}/ais-class-a-reports"
CLASS_B_URL = f"{NAVCEN}/ais-class-b-reports"
GPSD_URL = "https://gpsd.gitlab.io/gpsd/AIVDM.html"
ITU_URL = "https://www.itu.int/rec/R-REC-M.1371/en"
TYPE_NUMBERS = tuple(range(1, 28))

# Section anchors of the gpsd page. Types 1, 2, and 3 share one section.
GPSD_ANCHORS: dict[int, str] = {
    **dict.fromkeys((1, 2, 3), "_types_1_2_and_3_position_report_class_a"),
    4: "_type_4_base_station_report",
    5: "_type_5_static_and_voyage_related_data",
    6: "_type_6_binary_addressed_message",
    7: "_type_7_binary_acknowledge",
    8: "_type_8_binary_broadcast_message",
    9: "_type_9_standard_sar_aircraft_position_report",
    10: "_type_10_utcdate_inquiry",
    11: "_type_11_utcdate_response",
    12: "_type_12_addressed_safety_related_message",
    13: "_type_13_safety_related_acknowledgment",
    14: "_type_14_safety_related_broadcast_message",
    15: "_type_15_interrogation",
    16: "_type_16_assignment_mode_command",
    17: "_type_17_dgnss_broadcast_binary_message",
    18: "_type_18_standard_class_b_cs_position_report",
    19: "_type_19_extended_class_b_cs_position_report",
    20: "_type_20_data_link_management_message",
    21: "_type_21_aid_to_navigation_report",
    22: "_type_22_channel_management",
    23: "_type_23_group_assignment_command",
    24: "_type_24_static_data_report",
    25: "_type_25_single_slot_binary_message",
    26: "_type_26_multiple_slot_binary_message",
    27: "_type_27_long_range_ais_broadcast_message",
}

# The Navigation Center has pages for only a few types.
NAVCEN_URLS: dict[int, str] = {
    **dict.fromkeys((1, 2, 3, 5, 27), CLASS_A_URL),
    **dict.fromkeys((18, 19, 24), CLASS_B_URL),
    21: f"{NAVCEN}/ais-aton-report",
    6: f"{NAVCEN}/ais-addressed-binary-message6",
    8: f"{NAVCEN}/ais-binary-broadcast-message8",
}


def message_type_page(number: int) -> str:
    return f"type-{int(number)}.html"


def message_type_url(number: int) -> str:
    """The link target for a message type: its page on this site."""
    return message_type_page(number)


def gpsd_url(number: int) -> str:
    return f"{GPSD_URL}#{GPSD_ANCHORS[int(number)]}"


def message_type_link(number: int, text: str | None = None) -> str:
    """Return an HTML anchor for a message type. The text defaults to the number."""
    label = escape(text if text is not None else str(number))
    return f'<a href="{message_type_page(number)}">{label}</a>'


def message_type_markdown(number: int, text: str | None = None) -> str:
    """Return a Markdown link to the external reference, for documents that are not part of the site."""
    return f"[{text if text is not None else f'type {number}'}]({gpsd_url(number)})"
