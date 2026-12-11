from collections import Counter
from pathlib import Path

import pytest

from ais_bench.dataset_io import read_golden, read_timed_lines
from ais_bench.describe import describe, message_types_by_line, suppress
from ais_bench.generator.dataset import generate
from ais_bench.generator.profile import load_profile

PROFILE = Path(__file__).parent.parent / "profiles" / "realistic-v1.toml"


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    out = tmp_path_factory.mktemp("describe")
    generate(load_profile(PROFILE), seed=8, message_count=4000, out_dir=out, dataset_id="t", profile_sha256="x")
    return out / "t"


def test_message_counts_match_the_golden_file(dataset):
    golden = Counter(str(record["message_type"]) for record in read_golden(dataset))
    report = describe(read_timed_lines(dataset), public=False)
    assert report["message_counts"] == dict(sorted(golden.items(), key=lambda item: int(item[0])))
    assert report["messages"] == sum(golden.values())


def test_transport_shares_match_the_profile(dataset):
    report = describe(read_timed_lines(dataset), public=False)
    assert 0.2 < report["tag_block_line_share"] < 0.4
    assert 0.02 < report["duplicate_message_share"] < 0.09
    assert report["malformed_line_share"] == 0.0
    assert report["distinct_sources"] == 3


def test_public_output_hides_small_counts(dataset):
    report = describe(read_timed_lines(dataset), public=True)
    hidden = [t for t, n in report["message_counts"].items() if isinstance(n, str)]
    assert hidden
    assert all(report["message_counts"][t] == "<10" for t in hidden)


def test_public_output_holds_no_identifying_values(dataset):
    text = str(describe(read_timed_lines(dataset), public=True))
    assert "RX1" not in text
    assert "mmsi" not in text.lower()


def test_every_line_of_a_message_gets_its_type(dataset):
    lines = [raw for _, raw in read_timed_lines(dataset)]
    types = message_types_by_line(lines)
    golden = {record["line"]: record["message_type"] for record in read_golden(dataset)}
    assert all(types[number - 1] == type_id for number, type_id in golden.items())
    assert sum(t is not None for t in types) == len(lines)


def test_suppress():
    assert suppress(9) == "<10"
    assert suppress(10) == 10
    assert suppress(3, minimum=5) == "<5"
