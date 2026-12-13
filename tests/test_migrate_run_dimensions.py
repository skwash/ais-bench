import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "scripts" / "migrate-run-dimensions.py"
LIBRARIES = {
    "aisparser": {"tags_supported": False, "checksum_options": ["default", "enforce"]},
    "ais-nmea-decoder": {"tags_supported": False},
    "pyais": {"tags_supported": True},
}


def _module():
    spec = importlib.util.spec_from_file_location("migrate_run_dimensions", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(directory: Path, name: str, data: dict) -> None:
    (directory / name).write_text(json.dumps(data))


def _old_layout(directory: Path) -> None:
    for run, messages in (
        ("aisparser", 10),
        ("aisparser-notags", 20),
        ("aisparser-checksum", 11),
        ("aisparser-checksum-notags", 21),
        ("ais-nmea-decoder", 5),
        ("ais-nmea-decoder-notags", 6),
    ):
        _write(directory, f"{run}.perf.synthetic-v1.json", {"adapter": run, "config": {"repeats": 5}, "n": messages})
        _write(directory, f"{run}.accuracy.json", {"types": {}, "totals": {}, "run": run})
        _write(directory, f"{run}.robustness.json", {"mutations": {}, "totals": {}, "run": run})
        _write(directory, f"{run}.completeness.vernon-2016.json", {"adapter": run, "n": messages})
    _write(directory, "pyais.perf.synthetic-v1.json", {"adapter": "pyais", "config": {"repeats": 5}})
    _write(
        directory,
        "maintenance.json",
        {"libraries": {"aisparser": {}, "aisparser-checksum": {}, "pyais": {}}},
    )
    sample = {"libraries": {"aisparser": {"o": "as-is"}, "aisparser-notags": {"o": "stripped"}, "pyais": {}}}
    _write(directory, "type-samples.json", {"types": {"1": [sample]}})


def _migrate(directory: Path, *extra: str) -> int:
    module = _module()
    return module.migrate(directory, LIBRARIES, dry_run="--dry-run" in extra)


def _read(directory: Path, name: str) -> dict:
    return json.loads((directory / name).read_text())


def test_headline_files_come_from_the_notags_runs(tmp_path):
    _old_layout(tmp_path)
    _migrate(tmp_path)
    perf = _read(tmp_path, "aisparser.perf.synthetic-v1.json")
    assert perf["n"] == 20 and perf["adapter"] == "aisparser"
    assert perf["config"]["tags"] == "stripped" and perf["config"]["harness_strips_tags"] is True
    assert perf["config"]["migrated_from"] == "aisparser-notags"
    assert _read(tmp_path, "aisparser.accuracy.json")["run"] == "aisparser-notags"
    assert _read(tmp_path, "aisparser.robustness.json")["run"] == "aisparser-notags"
    assert _read(tmp_path, "aisparser.completeness.vernon-2016.json")["adapter"] == "aisparser"
    assert _read(tmp_path, "ais-nmea-decoder.perf.synthetic-v1.json")["n"] == 6


def test_other_runs_become_extra_perf_files(tmp_path):
    _old_layout(tmp_path)
    _migrate(tmp_path)
    as_is = _read(tmp_path, "aisparser.perf.synthetic-v1.as-is-default.json")
    assert as_is["n"] == 10 and as_is["config"]["tags"] == "as-is" and as_is["config"]["checksum"] == "default"
    enforce = _read(tmp_path, "aisparser.perf.synthetic-v1.as-is-enforce.json")
    assert enforce["n"] == 11 and enforce["config"]["checksum"] == "enforce"
    stripped = _read(tmp_path, "aisparser.perf.synthetic-v1.stripped-enforce.json")
    assert stripped["n"] == 21 and stripped["config"]["harness_strips_tags"] is True
    assert _read(tmp_path, "ais-nmea-decoder.perf.synthetic-v1.as-is-default.json")["n"] == 5


def test_variant_files_and_non_headline_results_are_removed(tmp_path):
    _old_layout(tmp_path)
    _migrate(tmp_path)
    names = {p.name for p in tmp_path.glob("*.json")}
    assert not [n for n in names if "-notags" in n or n.startswith("aisparser-checksum")]
    assert "aisparser.accuracy.json" in names and "aisparser.perf.synthetic-v1.json" in names


def test_other_libraries_get_a_config_note(tmp_path):
    _old_layout(tmp_path)
    _migrate(tmp_path)
    config = _read(tmp_path, "pyais.perf.synthetic-v1.json")["config"]
    assert config["tags"] == "as-is" and config["checksum"] == "default" and config["harness_strips_tags"] is False


def test_samples_and_maintenance_follow_the_new_names(tmp_path):
    _old_layout(tmp_path)
    _migrate(tmp_path)
    sample = _read(tmp_path, "type-samples.json")["types"]["1"][0]
    assert set(sample["libraries"]) == {"aisparser", "pyais"}
    assert sample["libraries"]["aisparser"]["o"] == "stripped"
    assert set(_read(tmp_path, "maintenance.json")["libraries"]) == {"aisparser", "pyais"}


def test_migration_is_idempotent(tmp_path):
    _old_layout(tmp_path)
    _migrate(tmp_path)
    before = {p.name: p.read_text() for p in tmp_path.glob("*.json")}
    assert _migrate(tmp_path) == 0
    assert {p.name: p.read_text() for p in tmp_path.glob("*.json")} == before


def test_dry_run_changes_nothing(tmp_path, capsys):
    _old_layout(tmp_path)
    before = {p.name: p.read_text() for p in tmp_path.glob("*.json")}
    _migrate(tmp_path, "--dry-run")
    assert {p.name: p.read_text() for p in tmp_path.glob("*.json")} == before
    assert "dry run" in capsys.readouterr().out
