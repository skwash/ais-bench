import json
from pathlib import Path

from ais_bench.site import build_site, type_support

LIBRARIES = Path(__file__).parent.parent / "libraries"


def _stats(golden, decoded, wrong=0, absent=0):
    return {
        "golden": golden,
        "decoded": decoded,
        "fields": {"a": {"correct": decoded, "wrong": wrong}, "b": {"absent": absent}},
    }


def test_type_support():
    assert type_support(_stats(10, 10)) == ("full", "full")
    assert type_support(_stats(10, 0)) == ("none", "none")
    assert type_support(_stats(10, 5, wrong=2)) == ("partial", "50% decoded, wrong: a")
    assert type_support(_stats(10, 10, absent=3)) == ("partial", "absent: b")


def _write_results(directory: Path) -> None:
    accuracy = {
        "types": {"1": _stats(10, 10), "5": _stats(4, 0)},
        "totals": {
            "golden": 14,
            "decoded": 10,
            "unsupported": 4,
            "errors": 0,
            "field_correct": 10,
            "field_wrong": 0,
            "field_absent": 0,
        },
    }
    robustness = {
        "mutations": {"bad_checksum": {"cases": 2, "expect": "reject", "outcomes": {"false_accept": 2}}},
        "totals": {"false_accept": 2},
    }
    (directory / "pyais.accuracy.json").write_text(json.dumps(accuracy))
    (directory / "pyais.robustness.json").write_text(json.dumps(robustness))
    (directory / "demo.describe.json").write_text(
        json.dumps({"lines": 3, "messages": 1, "message_counts": {"1": "<10"}})
    )


def test_build_site(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    written = build_site(results, LIBRARIES, out)
    assert {p.name for p in written} == {p.name for p in out.iterdir()}
    capability = (out / "capability.html").read_text()
    assert "accepts some" in capability
    assert 'class="none">none' in capability
    assert "&lt;10" in (out / "datasets.html").read_text() or "&lt;10" in (out / "datasets.html").read_text()
    assert "<script" not in capability


def test_validate_results(tmp_path):
    from ais_bench.site import validate_results

    assert validate_results(tmp_path)
    _write_results(tmp_path)
    assert validate_results(tmp_path) == []
    (tmp_path / "pyais.accuracy.json").write_text("{}")
    (tmp_path / "notes.json").write_text("{}")
    problems = validate_results(tmp_path)
    assert any("missing keys" in p for p in problems)
    assert any("unknown file name" in p for p in problems)
