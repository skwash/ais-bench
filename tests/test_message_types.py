import pytest

from ais_bench.message_types import (
    GPSD_ANCHORS,
    GPSD_URL,
    NAVCEN_URLS,
    TYPE_NUMBERS,
    gpsd_url,
    message_type_link,
    message_type_markdown,
    message_type_url,
)

NAVCEN = "https://navcen.uscg.gov"


@pytest.mark.parametrize("number", TYPE_NUMBERS)
def test_primary_link_is_the_site_page(number):
    assert message_type_url(number) == f"type-{number}.html"


def test_every_type_has_a_gpsd_anchor():
    assert set(GPSD_ANCHORS) == set(TYPE_NUMBERS)
    assert gpsd_url(5) == f"{GPSD_URL}#_type_5_static_and_voyage_related_data"


def test_secondary_table_has_only_the_named_types():
    assert set(NAVCEN_URLS) == {1, 2, 3, 5, 27, 18, 19, 24, 21, 6, 8}
    assert NAVCEN_URLS[21] == f"{NAVCEN}/ais-aton-report"


def test_link_helpers():
    assert message_type_link(8) == '<a href="type-8.html">8</a>'
    assert message_type_link(8, "type 8").endswith(">type 8</a>")
    assert message_type_markdown(21) == f"[type 21]({gpsd_url(21)})"
