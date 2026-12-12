import pytest

from ais_bench.message_types import MESSAGE_TYPE_URLS, message_type_link, message_type_markdown, message_type_url

NAVCEN = "https://navcen.uscg.gov"


@pytest.mark.parametrize(
    ("numbers", "path"),
    [
        ((1, 2, 3, 5, 27), "ais-class-a-reports"),
        ((18, 19, 24), "ais-class-b-reports"),
        ((21,), "ais-aton-report"),
        ((6,), "ais-addressed-binary-message6"),
        ((8,), "ais-binary-broadcast-message8"),
        ((4, 7, 9, 10, 11, 12, 13, 14, 15, 16, 17, 20, 22, 23, 25, 26), "ais-messages"),
    ],
)
def test_urls(numbers, path):
    for number in numbers:
        assert message_type_url(number) == f"{NAVCEN}/{path}"


def test_table_has_only_the_named_types():
    assert set(MESSAGE_TYPE_URLS) == {1, 2, 3, 5, 27, 18, 19, 24, 21, 6, 8}


def test_link_helpers():
    assert message_type_link(8) == f'<a href="{NAVCEN}/ais-binary-broadcast-message8" rel="noopener">8</a>'
    assert message_type_link(8, "type 8").endswith(">type 8</a>")
    assert message_type_markdown(21) == f"[type 21]({NAVCEN}/ais-aton-report)"
