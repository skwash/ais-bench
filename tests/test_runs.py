import tomllib
from pathlib import Path

import pytest

from ais_bench import runs
from ais_bench.runs import Configuration

LIBRARIES = Path(__file__).parent.parent / "libraries"


def _libraries() -> dict[str, dict]:
    return {p.stem: tomllib.loads(p.read_text()) for p in sorted(LIBRARIES.glob("*.toml"))}


def test_configuration_suffix_round_trips():
    for tags in runs.TAGS:
        for checksum in runs.CHECKSUMS:
            config = Configuration(tags, checksum)
            assert Configuration.from_suffix(config.suffix) == config
    assert Configuration("as-is", "enforce").suffix == "as-is-enforce"


def test_configuration_rejects_unknown_values():
    with pytest.raises(ValueError):
        Configuration("plain")
    with pytest.raises(ValueError):
        Configuration("as-is", "strict")


def test_headline_reads_tags_only_for_libraries_that_do():
    assert runs.headline({"tags_supported": True}) == Configuration("as-is", "default")
    assert runs.headline({"tags_supported": False}) == Configuration("stripped", "default")
    assert runs.headline({}) == Configuration("stripped", "default")


def test_extra_configurations_of_the_run_matrix():
    reader = {"tags_supported": True, "checksum_options": ["default", "enforce"], "default_checksum": "ignore"}
    assert runs.extra_configurations(reader) == [
        Configuration("stripped", "default"),
        Configuration("as-is", "enforce"),
    ]
    non_reader = {"tags_supported": False, "checksum_options": ["enforce", "default"]}
    assert runs.extra_configurations(non_reader) == [Configuration("stripped", "enforce")]
    assert runs.extra_configurations({"tags_supported": False}) == []
    assert runs.checksum_options({"checksum_options": ["ignore"]}) == ("default", "ignore")
    with pytest.raises(ValueError):
        runs.checksum_options({"checksum_options": ["maybe"]})


def test_effective_checksum_resolves_the_default():
    meta = {"default_checksum": "ignore"}
    assert runs.effective_checksum(meta, Configuration("as-is", "default")) == "ignore"
    assert runs.effective_checksum(meta, Configuration("as-is", "enforce")) == "enforce"
    assert runs.effective_checksum({}, Configuration("as-is", "default")) == "enforce"
    with pytest.raises(ValueError):
        runs.default_checksum({"default_checksum": "default"})


def test_file_names_round_trip():
    assert runs.perf_name("pyais", "synthetic-v1") == "pyais.perf.synthetic-v1.json"
    extra = runs.perf_name("pyais", "synthetic-v1", Configuration("stripped", "default"))
    assert extra == "pyais.perf.synthetic-v1.stripped-default.json"
    parsed = runs.parse_name(extra)
    assert (parsed.library, parsed.kind, parsed.dataset, parsed.configuration) == (
        "pyais",
        "perf",
        "synthetic-v1",
        Configuration("stripped", "default"),
    )
    assert runs.parse_name("pyais.accuracy.json") == runs.ResultName("pyais", "accuracy")
    assert runs.parse_name("pyais.completeness.private-a.json").dataset == "private-a"
    for bad in ("maintenance.json", "pyais.perf.a.b.json", "pyais.perf.a.plain-default.json", "x.accuracy.csv"):
        assert runs.parse_name(bad) is None


def test_resolve_finds_headline_and_extras(tmp_path):
    for name in (
        "aisparser.perf.synthetic-v1.json",
        "aisparser.perf.synthetic-v1.stripped-enforce.json",
        "aisparser.perf.synthetic-v1.as-is-default.json",
        "aisparser.accuracy.json",
        "pyais.perf.vernon-2016.json",
    ):
        (tmp_path / name).write_text("{}")
    found = runs.resolve(tmp_path)
    entry = found["aisparser"]["synthetic-v1"]
    assert entry["headline"].name == "aisparser.perf.synthetic-v1.json"
    assert set(entry["extras"]) == {Configuration("stripped", "enforce"), Configuration("as-is", "default")}
    assert found["pyais"]["vernon-2016"] == {"headline": tmp_path / "pyais.perf.vernon-2016.json", "extras": {}}


def test_missing_extras_lists_the_expected_files(tmp_path):
    libraries = {"pyais": {"tags_supported": True, "checksum_options": ["default", "enforce"]}}
    (tmp_path / "pyais.perf.synthetic-v1.stripped-default.json").write_text("{}")
    assert runs.missing_extras(tmp_path, libraries, ["synthetic-v1"]) == ["pyais.perf.synthetic-v1.as-is-enforce.json"]


def test_the_library_files_define_a_consistent_matrix():
    libraries = _libraries()
    assert len(libraries) == 8
    for name, meta in libraries.items():
        assert isinstance(meta.get("tags_supported"), bool), name
        assert runs.checksum_options(meta)[0] == "default", name
        assert runs.default_checksum(meta) in ("enforce", "ignore"), name
        assert "variant_of" not in meta, name
        configs = runs.all_configurations(meta)
        assert len(configs) == len(set(configs)), name
    assert runs.extra_configurations(libraries["ais-nmea-decoder"]) == []
    assert runs.headline(libraries["ais-nmea-decoder"]).tags == "stripped"
    assert runs.headline(libraries["pyais"]).tags == "as-is"
