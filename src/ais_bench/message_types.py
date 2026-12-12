"""Links from AIS message type numbers to the USCG Navigation Center.

The Navigation Center site has no page for each type. Several types share one page, and types that have no page of
their own go to the index of all messages. This table is the only place that holds these URLs.
"""

from __future__ import annotations

from html import escape

NAVCEN = "https://navcen.uscg.gov"
INDEX_URL = f"{NAVCEN}/ais-messages"
CLASS_A_URL = f"{NAVCEN}/ais-class-a-reports"
CLASS_B_URL = f"{NAVCEN}/ais-class-b-reports"

MESSAGE_TYPE_URLS: dict[int, str] = {
    **dict.fromkeys((1, 2, 3, 5, 27), CLASS_A_URL),
    **dict.fromkeys((18, 19, 24), CLASS_B_URL),
    21: f"{NAVCEN}/ais-aton-report",
    6: f"{NAVCEN}/ais-addressed-binary-message6",
    8: f"{NAVCEN}/ais-binary-broadcast-message8",
}


def message_type_url(number: int) -> str:
    return MESSAGE_TYPE_URLS.get(int(number), INDEX_URL)


def message_type_link(number: int, text: str | None = None) -> str:
    """Return an HTML anchor for a message type. The text defaults to the number."""
    label = escape(text if text is not None else str(number))
    return f'<a href="{message_type_url(number)}" rel="noopener">{label}</a>'


def message_type_markdown(number: int, text: str | None = None) -> str:
    """Return a Markdown link for a message type. The text defaults to `type <number>`."""
    return f"[{text if text is not None else f'type {number}'}]({message_type_url(number)})"
