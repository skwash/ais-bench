from pathlib import Path

import pytest

from ais_bench.dataset_io import read_cases, read_lines
from ais_bench.generator.adversarial import MUTATIONS, RECOVER, REJECT, make_cases, write_dataset
from ais_bench.generator.nmea import checksum
from ais_bench.generator.profile import load_profile

PROFILE_PATH = Path(__file__).parent.parent / "profiles" / "realistic-v1.toml"


@pytest.fixture(scope="module")
def profile():
    return load_profile(PROFILE_PATH)


@pytest.fixture(scope="module")
def cases(profile):
    return make_cases(profile, seed=4, per_mutation=8)


def of(cases, mutation):
    return [c for c in cases if c.mutation == mutation]


def sentence_valid(line: bytes) -> bool:
    text = line.decode("latin-1")
    body, _, given = text[1:].rpartition("*")
    return text.startswith("!") and checksum(body) == given


def test_every_mutation_makes_the_requested_number_of_cases(cases):
    assert {c.mutation for c in cases} == set(MUTATIONS)
    assert all(len(of(cases, name)) == 8 for name in MUTATIONS)


def test_reject_cases_have_no_golden_and_recover_cases_have_a_baseline(cases):
    for case in cases:
        if case.expect == REJECT:
            assert case.golden is None
        if case.expect == RECOVER:
            assert case.golden is not None
            assert case.clean and all(sentence_valid(line.encode("latin-1")) for line in case.clean)


def test_bad_checksum_cases_fail_the_checksum(cases):
    assert not any(sentence_valid(c.lines[0]) for c in of(cases, "bad_checksum"))


def test_truncated_payload_is_shorter_than_the_valid_message(cases):
    for case in of(cases, "truncated_payload"):
        assert sentence_valid(case.lines[0])
        assert len(case.lines[0].split(b",")[5]) < 60


def test_truncated_then_valid_ends_with_a_valid_sentence(cases):
    for case in of(cases, "truncated_then_valid"):
        assert not sentence_valid(case.lines[0])
        assert sentence_valid(case.lines[1])


def test_orphan_fragments_claim_two_parts_and_carry_one(cases):
    for case in of(cases, "orphan_first_fragment") + of(cases, "orphan_last_fragment"):
        assert len(case.lines) == 1
        assert case.lines[0].split(b",")[1] == b"2"


def test_no_line_holds_a_newline(cases):
    assert not any(b"\n" in line for case in cases for line in case.lines)


def test_same_seed_gives_the_same_dataset(profile, tmp_path):
    first = write_dataset(make_cases(profile, 9, 3), tmp_path / "a", "t", 9, profile, "x")
    second = write_dataset(make_cases(profile, 9, 3), tmp_path / "b", "t", 9, profile, "x")
    assert first["sha256"] == second["sha256"]
    assert first["cases_sha256"] == second["cases_sha256"]


def test_written_dataset_reads_back_in_case_order(profile, tmp_path):
    cases = make_cases(profile, 2, 3)
    write_dataset(cases, tmp_path, "t", 2, profile, "x")
    lines = read_lines(tmp_path / "t")
    records = read_cases(tmp_path / "t")
    assert len(records) == len(cases)
    for record, case in zip(records, cases, strict=True):
        first = record["first_line"] - 1
        assert lines[first : first + record["lines"]] == case.lines
        assert record["mutation"] == case.mutation
