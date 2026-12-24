"""Every base library file documents how the library handles damaged input."""

import tomllib
from pathlib import Path

import pytest

LIBRARIES = Path(__file__).resolve().parent.parent / "libraries"
VARIANT_SUFFIXES = ("-notags", "-checksum")
BASE = sorted(p for p in LIBRARIES.glob("*.toml") if not p.stem.endswith(VARIANT_SUFFIXES))
STRING_KEYS = (
    "tag_blocks",
    "tag_blocks_note",
    "checksum_default",
    "checksum_option",
    "checksum_note",
    "invalid_data",
    "repair",
    "repair_note",
)
ENUMERATIONS = {
    "tag_blocks": {"parsed", "ignored", "error", "not_applicable"},
    "checksum_default": {"enforced", "ignored", "reported"},
    "repair": {"none", "option"},
}
NOTE_KEYS = ("tag_blocks_note", "checksum_note", "repair_note")
MAX_NOTE_LENGTH = 240


def _table(path: Path) -> dict:
    return tomllib.loads(path.read_text()).get("input_handling", {})


def test_the_eight_base_libraries_are_found():
    assert {p.stem for p in BASE} >= {
        "pyais",
        "libais-py",
        "marlin-py",
        "libais",
        "marlin",
        "ais-nmea-decoder",
        "aisparser",
        "nmea_plus",
    }


@pytest.mark.parametrize("path", BASE, ids=lambda p: p.stem)
def test_input_handling_table_has_the_required_keys(path):
    table = _table(path)
    assert table, f"{path.name} has no [input_handling] table"
    required = {*STRING_KEYS, "checksum_configurable", "sources"}
    assert required <= set(table), f"missing keys: {sorted(required - set(table))}"
    for key in STRING_KEYS:
        assert isinstance(table[key], str), key
    assert isinstance(table["checksum_configurable"], bool)
    assert isinstance(table["sources"], list) and table["sources"]
    assert all(isinstance(item, str) and item for item in table["sources"])


@pytest.mark.parametrize("path", BASE, ids=lambda p: p.stem)
def test_input_handling_values_are_valid(path):
    table = _table(path)
    for key, allowed in ENUMERATIONS.items():
        assert table[key] in allowed, f"{key} = {table[key]!r}"
    for key in NOTE_KEYS:
        assert table[key].strip(), key
        assert len(table[key]) < MAX_NOTE_LENGTH, f"{key} has {len(table[key])} characters"
    assert table["invalid_data"].strip()


@pytest.mark.parametrize("path", BASE, ids=lambda p: p.stem)
def test_checksum_option_matches_the_flag(path):
    table = _table(path)
    assert bool(table["checksum_option"]) == table["checksum_configurable"]


@pytest.mark.parametrize("path", sorted(set(LIBRARIES.glob("*.toml")) - set(BASE)), ids=lambda p: p.stem)
def test_variant_files_have_no_input_handling_table(path):
    assert "input_handling" not in tomllib.loads(path.read_text())
