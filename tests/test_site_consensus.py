import json

from ais_bench.score.consensus import OPEN_VISIBILITIES, allowed_words, run_consensus, suppress_small, write_reports
from ais_bench.site import build_site, validate_results
from test_consensus import FAMILIES, raw_records, record, reference_of
from test_site import LIBRARIES, _write_results

RUNS = "abcd"


def _consensus_files(directory, dataset, visibility, lines, validation=None):
    reference = reference_of(*[5] * lines)
    secrets = {"name": "SECRETSHIP", "mmsi": 227000123}
    per_run = {run: [record(n, **secrets) | {"message_type": 5} for n in range(1, lines + 1)] for run in RUNS}
    streams = {run: raw_records(*records) for run, records in per_run.items()}
    aggregate, scores = run_consensus(reference, streams, {run: FAMILIES[run] for run in RUNS})
    members = {FAMILIES[run]: [run] for run in RUNS}
    result = {
        "schema": 1,
        "dataset": dataset,
        "visibility": visibility,
        "method": {"min_families": 3, "max_dissent": 1, "families": members},
        **aggregate,
    }
    if validation:
        result["validation"] = validation
    reports = {
        run: {"schema": 1, "run": run, "family": FAMILIES[run], "dataset": dataset, "visibility": visibility, **report}
        for run, report in scores.items()
    }
    if visibility not in OPEN_VISIBILITIES:
        result, reports = suppress_small(result), {run: suppress_small(r) for run, r in reports.items()}
    write_reports(result, reports, directory)


VALIDATION = {
    "messages": {"truth": 10, "consensus": 10, "both": 10, "truth_only": 0, "consensus_only": 0, "type_mismatch": 0},
    "fields": {
        "true_fields": 40,
        "in_consensus": 30,
        "correct": 29,
        "wrong": 1,
        "sentinel": 0,
        "agreement": 0.966667,
        "coverage": 0.75,
    },
    "by_tier": {},
    "wrong_fields": [{"message_type": 5, "field": "draught", "compared": 10, "wrong": 1, "examples": []}],
}


def test_the_accuracy_page_shows_the_consensus_section(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    _consensus_files(results, "demo-public", "public", 12)
    _consensus_files(results, "demo-private", "private", 12)
    _consensus_files(results, "synthetic-v1", "synthetic", 12, VALIDATION)
    assert validate_results(results) == []
    build_site(results, LIBRARIES, out)
    page = (out / "accuracy.html").read_text()
    assert "Accuracy on datasets without a golden file" in page
    assert "We have high confidence in this reference. We cannot prove it." in page
    assert "96.67%" in page
    assert "draught" in page
    assert "demo-private (private)" in page
    assert "demo-public" in page
    assert 'id="consensus-synthetic-v1"' not in page  # The dataset with a true golden file only validates.


def test_no_consensus_result_leaves_the_page_without_the_section(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    build_site(results, LIBRARIES, out)
    assert "datasets without a golden file" not in (out / "accuracy.html").read_text()


def test_a_private_result_with_a_value_fails_validation(tmp_path):
    _write_results(tmp_path)
    _consensus_files(tmp_path, "demo-private", "private", 12)
    assert validate_results(tmp_path) == []
    path = tmp_path / "demo-private.consensus.json"
    report = json.loads(path.read_text())
    report["dissent"] = {"fa": {"5": {"name": "SECRETSHIP"}}}
    path.write_text(json.dumps(report))
    assert any("SECRETSHIP" in problem for problem in validate_results(tmp_path))


def test_every_run_name_is_a_known_word():
    result = {"dataset": "d", "visibility": "private", "method": {"families": {"fa": ["a", "a-native"]}}}
    assert {"d", "fa", "a", "a-native", "private"} <= allowed_words(result)


def test_a_synthetic_validation_may_hold_values_but_a_private_result_may_not(tmp_path):
    _consensus_files(tmp_path, "synthetic-v1", "synthetic", 12, VALIDATION | {"extra": {"examples": ["XEO"]}})
    assert (tmp_path / "synthetic-v1.consensus.json").exists()
