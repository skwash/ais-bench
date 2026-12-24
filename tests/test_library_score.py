import math

from ais_bench.score import library_score as ls


def _accuracy(correct=90, wrong=5, absent=5, golden=100, decoded=100, types=None):
    return {
        "types": types or {"1": {"golden": 10, "decoded": 10, "fields": {"cog": {"correct": 9, "wrong": 1}}}},
        "totals": {
            "golden": golden,
            "decoded": decoded,
            "field_correct": correct,
            "field_wrong": wrong,
            "field_absent": absent,
        },
    }


def test_accuracy_counts_wrong_and_absent_against():
    result = ls.accuracy_score(_accuracy())
    assert result["score"] == 90.0
    assert "90.0% of 100 scored fields correct" in result["why"]
    assert "type 1 cog (1)" in result["raise"]


def test_accuracy_without_input_is_n_a():
    assert ls.accuracy_score(None)["score"] is None
    assert "accuracy" in ls.accuracy_score(None)["why"]


def test_completeness_mixes_synthetic_and_reference_with_overdecode_penalty():
    accuracy = _accuracy(golden=100, decoded=80, types={"8": {"golden": 100, "decoded": 80, "fields": {}}})
    report = {"reference_count": 1000, "correct_decoded": 900, "overdecode": {"total": 500}}
    result = ls.completeness_score(accuracy, {"vernon-2016": report})
    penalty = min(ls.OVERDECODE_PENALTY_CAP, 0.5)
    assert math.isclose(result["score"], (80 + (0.9 - penalty) * 100) / 2, abs_tol=0.1)
    assert "vernon-2016" in result["why"] and "type 8 (20 missed)" in result["raise"]


def test_unsupported_types_count_as_missed_on_a_dataset_without_a_golden_file():
    report = {
        "reference_total": 1000,
        "reference_count": 800,
        "out_of_scope_count": 200,
        "correct_decoded": 800,
        "completeness": 1.0,
        "missed": 0,
        "overdecode": {"total": 0},
    }
    result = ls.completeness_score(None, {"vernon-2016": report})
    assert result["score"] == 80.0
    assert "missed 200 (200 are of types that the library does not decode)" in result["why"]


def test_accuracy_why_shows_coverage_and_the_score_ignores_it():
    full, half = ls.accuracy_score(_accuracy()), ls.accuracy_score(_accuracy(decoded=50))
    assert full["score"] == half["score"] == 90.0
    assert "Coverage: 50.0% of 100 messages decoded" in half["why"]


def test_completeness_n_a_without_inputs():
    assert ls.completeness_score(None, {})["score"] is None


def test_robustness_scores_only_cases_the_library_supports():
    robustness = {
        "totals": {"ok": 6, "false_accept": 2, "unsupported": 2},
        "mutations": {
            "bad_checksum": {"cases": 5, "outcomes": {"false_accept": 2, "ok": 3}},
            "noise": {"cases": 5, "outcomes": {"unsupported": 2, "ok": 3}},
        },
    }
    result = ls.robustness_score(robustness)
    assert result["score"] == 75.0
    assert "bad_checksum (2 of 5)" in result["raise"]
    assert "2 unsupported cases not scored" in result["why"]
    assert "noise" not in result["raise"]
    assert ls.robustness_score(None)["score"] is None


def test_capability_counts_decoded_types():
    types = {str(t): {"golden": 5, "decoded": 5 if t <= 9 else 0} for t in range(1, 28)}
    result = ls.capability_score({"types": types})
    assert math.isclose(result["score"], 9 / 27 * 100, abs_tol=0.1)
    assert result["raise"].startswith("Decode types 10")


def _perf(rate):
    block = {"messages_per_second": {"median": rate}}
    return {"parse": {**block, "messages": 10}, "extract": block}


def test_performance_is_log_scaled_against_the_fastest_run():
    scores = ls.performance_scores({"d": {"fast": _perf(1000.0), "tenth": _perf(100.0), "floor": _perf(1.0)}})
    assert scores["fast"]["score"] == 100.0
    assert math.isclose(scores["tenth"]["score"], 100 * (1 - 1 / ls.PERFORMANCE_DECADES), abs_tol=0.1)
    assert scores["floor"]["score"] == 0.0
    assert scores["tenth"]["raise"] == ""


def test_maintenance_thresholds():
    def entry(days, behind=0):
        return {"latest_version": "1", "days_since_latest_release": days, "releases_behind": behind}

    assert ls.maintenance_score(entry(ls.MAINTENANCE_FRESH_DAYS))["score"] == 100.0
    assert ls.maintenance_score(entry(ls.MAINTENANCE_STALE_DAYS))["score"] == 0.0
    middle = (ls.MAINTENANCE_FRESH_DAYS + ls.MAINTENANCE_STALE_DAYS) // 2
    assert math.isclose(ls.maintenance_score(entry(middle))["score"], 50.0, abs_tol=0.1)
    assert ls.maintenance_score(entry(0, behind=2))["score"] == 100 - 2 * ls.MAINTENANCE_POINTS_PER_RELEASE_BEHIND
    assert ls.maintenance_score(None)["score"] is None
    assert ls.maintenance_score({"error": "x"})["score"] is None


def _scores(**values):
    return {c: {"score": values.get(c), "why": "", "raise": ""} for c in ls.CATEGORIES}


def test_overall_is_the_mean_of_available_categories():
    assert ls.overall_score(_scores(accuracy=100.0, capability=50.0)) == 75.0
    assert ls.overall_score(_scores()) is None


def test_ordering_is_descending_with_alphabetical_ties_and_n_a_last():
    scores = {
        "b": {"overall": 50.0},
        "a": {"overall": 50.0},
        "c": {"overall": 90.0},
        "none": {"overall": None},
    }
    assert ls.order_adapters(scores) == ["c", "a", "b", "none"]


def test_ordering_groups_come_first_then_score():
    scores = {
        "low-py": {"overall": 10.0},
        "top-compiled": {"overall": 99.0},
        "js": {"overall": 50.0},
        "py": {"overall": 20.0},
    }
    libraries = {
        "low-py": {"group": "Python"},
        "py": {"group": "Python"},
        "js": {"group": "JavaScript"},
        "top-compiled": {"group": "Compiled"},
    }
    assert ls.order_adapters(scores, libraries) == ["py", "low-py", "js", "top-compiled"]


def test_score_library_never_crashes_on_missing_inputs():
    results = {"accuracy": {}, "robustness": {}, "perf": {}, "completeness": {}, "maintenance": {}, "describe": {}}
    card = ls.score_all(results, ["x"])["x"]
    assert card["overall"] is None
    assert "variant" not in card
    assert all(card["categories"][c]["score"] is None and card["categories"][c]["why"] for c in ls.CATEGORIES)
