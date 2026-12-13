import json

import pytest
import zstandard

from ais_bench.generator.schema import MESSAGE_SCHEMAS
from ais_bench.score import consensus
from ais_bench.score.accuracy import ANY_LAYOUT, score
from ais_bench.score.consensus import (
    INSUFFICIENT,
    MAJORITY,
    SPLIT,
    UNANIMOUS,
    Rules,
    check_no_values,
    collect_values,
    family_of,
    golden_record,
    iter_run_lines,
    merge_runs,
    normalize,
    run_consensus,
    scored_fields,
    suppress_small,
    validate_against_golden,
    verdicts,
    vote,
    write_reports,
)

MMSI = scored_fields(1)["mmsi"]
LON = scored_fields(1)["lon"]
NAME = scored_fields(5)["name"]
FAMILIES = {"a": "fa", "b": "fb", "c": "fc", "d": "fd", "e": "fe"}


def record(line, **fields):
    return {"line": line, "message_type": 1, **fields}


def raw_records(*records):
    return iter([(r["line"], json.dumps(r).encode()) for r in records])


def reference_of(*types_by_line):
    """Return a reference with the given types at lines 1, 2, and so on. None marks a line that is not a message."""
    reference = bytearray([consensus.NOT_REFERENCE]) * (len(types_by_line) + 1)
    for line, type_id in enumerate(types_by_line, start=1):
        if type_id is not None:
            reference[line] = type_id
    return reference


def test_family_of_collapses_one_decoder_and_keeps_others_apart():
    assert family_of("libais") == family_of("libais-native") == "libais"
    assert family_of("marlin") == family_of("marlin-native") == "marlin"
    assert len({family_of(n) for n in ("aisparser", "aisparser-checksum", "aisparser-notags")}) == 1
    assert family_of("pyais") == "pyais"
    assert family_of("libaisfoo") == "libaisfoo"
    assert family_of("mystery") == "mystery"
    assert family_of("mystery", {"mystery": "libais"}) == "libais"


def test_scored_fields_skip_metadata_spares_and_raw():
    names = scored_fields(1)
    assert "mmsi" in names
    assert "message_type" not in names
    assert "rot" not in names
    assert all(not name.startswith("spare") for name in names)
    assert "data" not in scored_fields(8)


def test_vote_tiers():
    rules = Rules(min_families=3, max_dissent=1)
    unanimous = vote({"a": 5, "b": 5, "c": 5}, MMSI, rules)
    assert (unanimous.tier, unanimous.value, unanimous.dissent) == (UNANIMOUS, 5, ())
    majority = vote({"a": 5, "b": 5, "c": 5, "d": 9}, MMSI, rules)
    assert (majority.tier, majority.value, majority.dissent) == (MAJORITY, 5, ("d",))
    assert vote({"a": 5, "b": 5, "c": 9, "d": 9}, MMSI, rules).tier == SPLIT
    assert vote({"a": 5, "b": 5, "c": 5, "d": 9, "e": 8}, MMSI, rules).tier == SPLIT
    few = vote({"a": 5, "b": 5}, MMSI, rules)
    assert (few.tier, few.value) == (INSUFFICIENT, None)


def test_vote_uses_the_tolerance_of_the_scorer():
    close = vote({"a": 10.0, "b": 10.0000001, "c": 10.0000004}, LON, Rules())
    assert close.tier == UNANIMOUS
    apart = vote({"a": 10.0, "b": 10.0, "c": 10.001}, LON, Rules(max_dissent=0))
    assert apart.tier == SPLIT


def test_vote_normalizes_text_padding_and_none_against_sentinel():
    padded = {family: normalize(text, NAME) for family, text in {"a": "NAME@@", "b": "NAME", "c": "NAME  "}.items()}
    assert vote(padded, NAME, Rules()).value == "NAME"
    assert normalize(None, NAME) == normalize("@@@", NAME) == ""
    assert normalize(1, scored_fields(1)["raim"]) is True
    raw = normalize(181.0, LON)
    assert raw is None and normalize(12.5, LON) == 12.5 and normalize(180.0, LON) == 180.0
    values = {"a": None, "b": None, "c": None, "d": raw}
    result = vote(values, LON, Rules())
    assert (result.tier, result.value, result.dissent) == (UNANIMOUS, None, ())  # The raw code says "not available".
    mixed = vote({"a": raw, "b": raw, "c": None, "d": 12.5}, LON, Rules())
    assert (mixed.tier, mixed.value, mixed.dissent) == (MAJORITY, None, ("d",))


def test_excluding_a_family_removes_its_vote_and_can_drop_the_quorum():
    values = {"a": 5, "b": 5, "c": 5}
    assert vote(values, MMSI, Rules(), exclude="a").tier == INSUFFICIENT
    four = {"a": 5, "b": 5, "c": 5, "d": 9}
    leave_d = vote(four, MMSI, Rules(), exclude="d")
    assert (leave_d.tier, leave_d.dissent) == (UNANIMOUS, ())
    leave_a = vote(four, MMSI, Rules(), exclude="a")
    assert leave_a.tier == SPLIT


def test_runs_of_one_family_vote_once_and_a_family_split_abstains():
    decoded = {
        "libais": [record(1, mmsi=7), record(1, mmsi=7)],
        "marlin": [record(1, mmsi=7), record(1, mmsi=8)],
        "pyais": [record(1, mmsi=7)],
    }
    values, inner = collect_values(1, decoded)
    assert values["mmsi"] == {"libais": 7, "pyais": 7}
    assert inner[("marlin", "mmsi")] == 1
    assert verdicts(1, values, Rules())["mmsi"].tier == INSUFFICIENT


def test_a_family_with_a_majority_of_runs_casts_that_value():
    runs = [record(1, mmsi=7), record(1, mmsi=7), record(1, mmsi=8)]
    values, inner = collect_values(1, {"x": runs})
    assert values["mmsi"] == {"x": 7}
    assert not inner


def test_only_families_that_report_a_field_vote_on_it():
    decoded = {f: [record(1, mmsi=7, repeat=0)] for f in ("fa", "fb", "fc")}
    decoded["fd"] = [record(1, mmsi=7)]
    values, _ = collect_values(1, decoded)
    assert set(values["repeat"]) == {"fa", "fb", "fc"}
    assert set(values["mmsi"]) == {"fa", "fb", "fc", "fd"}


def test_the_raw_not_available_code_enters_the_golden_file_as_none_and_scores_as_sentinel():
    reference = reference_of(1)
    per_run = {run: [record(1, mmsi=5, nav_status=15)] for run in "abcd"}
    per_run["e"] = [record(1, mmsi=5, nav_status=None)]
    _, scores = run_five(per_run, reference)
    assert scores["a"]["types"]["1"]["fields"]["nav_status"] == {"sentinel": 1}
    assert scores["e"]["types"]["1"]["fields"]["nav_status"] == {"correct": 1}


def test_golden_record_keeps_only_fields_with_majority_and_marks_tiers():
    by_field = {
        "mmsi": vote({"a": 5, "b": 5, "c": 5}, MMSI, Rules()),
        "lon": vote({"a": 1.0, "b": 1.0, "c": 1.0, "d": 3.0}, LON, Rules()),
        "repeat": vote({"a": 0, "b": 9}, scored_fields(1)["repeat"], Rules()),
    }
    golden = golden_record(4, 1, by_field)
    assert golden == {
        "line": 4,
        "layout": ANY_LAYOUT,
        "message_type": 1,
        "lon": 1.0,
        "mmsi": 5,
        "confidence": MAJORITY,
        "majority": ["lon"],
    }
    assert golden_record(4, 1, {"repeat": by_field["repeat"]}) is None


def test_merge_runs_groups_by_line_and_drops_a_repeated_line(tmp_path):
    path = tmp_path / "a.jsonl"
    path.write_text('{"line":1,"a":1}\n{"line":1,"a":2}\n{"line":3,"a":3}\n')
    other = raw_records(record(1), record(2))
    merged = list(merge_runs({"x": iter_run_lines(path), "y": other}))
    assert [(line, sorted(group)) for line, group in merged] == [(1, ["x", "y"]), (2, ["y"]), (3, ["x"])]
    assert json.loads(merged[0][1]["x"])["a"] == 1


def test_a_records_file_out_of_order_is_refused(tmp_path):
    path = tmp_path / "a.jsonl"
    path.write_text('{"line":5}\n{"line":2}\n')
    with pytest.raises(ValueError, match="Sort the records"):
        list(iter_run_lines(path))


def test_a_zstd_records_file_streams(tmp_path):
    path = tmp_path / "a.zst"
    path.write_bytes(zstandard.ZstdCompressor().compress(b'{"line":2}\n{"line":4,"error":"x"}\n'))
    assert [line for line, _ in iter_run_lines(path)] == [2, 4]


def run_five(per_run, reference, golden_out=None, families=None, rules=None):
    streams = {run: raw_records(*records) for run, records in per_run.items()}
    families = families or {run: FAMILIES[run] for run in per_run}
    return run_consensus(reference, streams, families, golden_out, rules or Rules())


def test_consensus_golden_and_leave_one_family_out(tmp_path):
    reference = reference_of(1, 1)
    full = {"mmsi": 5, "repeat": 0}
    per_run = {run: [record(1, **full), record(2, **full)] for run in "abcd"}
    per_run["e"] = [record(1, mmsi=6, repeat=0), record(2, **full)]  # The family fe dissents on line 1.
    out = tmp_path / "x.consensus.jsonl.zst"
    aggregate, scores = run_five(per_run, reference, out)
    golden = list(consensus.iter_golden(out))
    assert [g["line"] for g in golden] == [1, 2]
    assert golden[0]["mmsi"] == 5
    assert golden[0]["confidence"] == MAJORITY
    assert golden[0]["majority"] == ["mmsi"]
    assert golden[1]["confidence"] == UNANIMOUS
    assert aggregate["dissent"] == {"fe": {"1": {"mmsi": 1}}}
    assert aggregate["field_values"][MAJORITY] == 1
    # Run e is scored against a, b, c, d (unanimous on both lines), so line 1 counts as wrong for e.
    e_fields = scores["e"]["types"]["1"]["fields"]
    assert e_fields["mmsi"] == {"correct": 1, "wrong": 1}
    # Run a is scored without family fa: b, c, d, e vote 5, 5, 5, 6 on line 1, which is a majority again.
    assert scores["a"]["types"]["1"]["fields"]["mmsi"] == {"correct": 2}
    assert scores["a"]["by_tier"][MAJORITY]["correct"] == 1


def test_a_run_never_scores_against_its_own_vote():
    """With exactly the quorum, the run that is left out leaves no reference, so a wrong run cannot make one."""
    reference = reference_of(1)
    per_run = {run: [record(1, mmsi=5)] for run in "abc"}
    aggregate, scores = run_five(per_run, reference)
    assert aggregate["messages"]["in_consensus"] == 1
    for run in "abc":
        assert scores[run]["types"] == {}


def test_leave_one_family_out_matches_the_scorer_on_the_reduced_golden():
    reference = reference_of(1, 1, 1)
    per_run = {
        "a": [record(1, mmsi=5), record(2, mmsi=6), record(3, mmsi=7)],
        "b": [record(1, mmsi=5), record(2, mmsi=6), record(3, mmsi=7)],
        "c": [record(1, mmsi=5), record(2, mmsi=6), record(3, mmsi=7)],
        "d": [record(1, mmsi=5), record(2, mmsi=6), record(3, mmsi=7)],
        "e": [record(1, mmsi=5), record(2, mmsi=9), {"line": 3, "error": "boom"}],
    }
    _, scores = run_five(per_run, reference)
    golden_without_e = [
        {"line": n, "layout": ANY_LAYOUT, "message_type": 1, "mmsi": v, "confidence": UNANIMOUS}
        for n, v in ((1, 5), (2, 6), (3, 7))
    ]
    expected = score(golden_without_e, per_run["e"])
    assert scores["e"]["types"]["1"]["fields"] == expected["types"]["1"]["fields"]
    assert scores["e"]["types"]["1"]["errors"] == expected["types"]["1"]["errors"] == 1
    assert scores["e"]["totals"] == expected["totals"]


def test_a_member_run_of_a_family_is_left_out_with_its_family():
    reference = reference_of(1)
    names = ("libais", "libais-native", "marlin", "pyais", "aisparser")
    per_run = {name: [record(1, mmsi=5)] for name in names}
    families = {name: family_of(name) for name in names}
    aggregate, scores = run_five(per_run, reference, families=families)
    assert aggregate["field_values"][UNANIMOUS] == 1  # Four families vote, not five runs.
    assert aggregate["family_decoded"]["libais"] == {"1": 1}  # One message, decoded by two runs of one family.
    for name in names:
        assert scores[name]["types"]["1"]["fields"]["mmsi"] == {"correct": 1}
    two_families = {name: per_run[name] for name in ("libais", "libais-native", "marlin", "pyais")}
    _, scores = run_five(two_families, reference, families=families)
    # Without libais only marlin and pyais remain, below the quorum, so neither libais run has a reference.
    assert scores["libais"]["types"] == scores["libais-native"]["types"] == {}


def test_outcomes_unsupported_error_wrong_type_and_missing():
    reference = reference_of(1, 1, 1, 1)
    base = {"mmsi": 5}
    per_run = {run: [record(n, **base) for n in (1, 2, 3, 4)] for run in "abcd"}
    per_run["e"] = [
        {"line": 1, "message_type": 1, "unsupported": True},
        {"line": 2, "error": "ValueError: x"},
        {"line": 3, "message_type": 3, "mmsi": 5},
    ]
    aggregate, scores = run_five(per_run, reference)
    stats = scores["e"]["types"]["1"]
    assert (stats["golden"], stats["unsupported"], stats["errors"], stats["wrong_type"], stats["missing"]) == (
        4,
        1,
        1,
        1,
        1,
    )
    assert aggregate["family_wrong_type"] == {"fe": {"1": 1}}
    assert "examples" not in stats and "error_examples" not in stats


def test_lines_that_the_neutral_reader_does_not_name_are_ignored():
    reference = reference_of(None, 1)
    per_run = {run: [record(1, mmsi=5), record(2, mmsi=5), record(9, mmsi=5)] for run in "abc"}
    aggregate, _ = run_five(per_run, reference)
    assert aggregate["messages"] == {"reference": 1, "in_consensus": 1, "no_consensus": 0}


def test_a_message_with_no_quorum_is_not_in_the_reference():
    reference = reference_of(1, 1)
    per_run = {"a": [record(1, mmsi=5), record(2, mmsi=5)], "b": [record(1, mmsi=5)], "c": [record(2, mmsi=5)]}
    aggregate, _ = run_five(per_run, reference)
    assert aggregate["messages"]["in_consensus"] == 0
    assert aggregate["messages"]["no_consensus"] == 2
    assert aggregate["field_values"][INSUFFICIENT] == 2


def test_a_known_bad_field_shows_up_as_dissent_without_special_cases():
    reference = reference_of(*[24] * 3)
    records = [{"line": n, "message_type": 24, "mmsi": 5, "vendor_id": "ABC"} for n in (1, 2, 3)]
    wrong = [{**r, "vendor_id": "ABC@@@@@@@"[:3] + "X"} for r in records]
    per_run = {"a": records, "b": records, "c": records, "d": wrong}
    aggregate, _ = run_five(per_run, reference)
    assert aggregate["dissent"] == {"fd": {"24": {"vendor_id": 3}}}


def test_streaming_holds_one_line_at_a_time():
    reference = reference_of(*[1] * 2000)
    pulled = {"a": 0}

    def lazy(run):
        for n in range(1, 2001):
            if run == "a":
                pulled["a"] += 1
                assert pulled["a"] - n <= 1  # The merge never reads ahead more than one line.
            yield n, json.dumps(record(n, mmsi=5)).encode()

    streams = {run: lazy(run) for run in "abc"}
    aggregate, _ = run_consensus(reference, streams, {r: FAMILIES[r] for r in "abc"})
    assert aggregate["messages"]["in_consensus"] == 2000


def test_validation_against_the_true_golden_counts_wrong_values_and_coverage():
    truth = [
        {"line": 1, "layout": "class_a", "message_type": 1, "mmsi": 5, "lon": 1.0},
        {"line": 2, "layout": "class_a", "message_type": 1, "mmsi": 6, "lon": 2.0},
        {"line": 3, "layout": "class_a", "message_type": 1, "mmsi": 7, "lon": 3.0},
    ]
    cons = [
        {"line": 1, "layout": ANY_LAYOUT, "message_type": 1, "mmsi": 5, "lon": 1.0, "confidence": UNANIMOUS},
        {"line": 2, "layout": ANY_LAYOUT, "message_type": 1, "mmsi": 8, "confidence": MAJORITY, "majority": ["mmsi"]},
        {"line": 9, "layout": ANY_LAYOUT, "message_type": 1, "mmsi": 1, "confidence": UNANIMOUS},
    ]
    report = validate_against_golden(cons, truth)
    assert report["messages"] == {
        "truth": 3,
        "consensus": 3,
        "both": 2,
        "truth_only": 1,
        "consensus_only": 1,
        "type_mismatch": 0,
    }
    assert report["fields"]["correct"] == 2
    assert report["fields"]["wrong"] == 1
    assert report["fields"]["in_consensus"] == 3
    assert report["fields"]["true_fields"] == 4  # The line 2 lon has no consensus value.
    assert report["by_tier"][MAJORITY]["wrong"] == 1
    assert report["wrong_fields"][0]["field"] == "mmsi"
    assert report["wrong_fields"][0]["examples"] == [{"line": 2, "true": 6, "consensus": 8}]


def test_the_consensus_golden_file_scores_with_the_existing_scorer(tmp_path):
    reference = reference_of(1)
    per_run = {run: [record(1, mmsi=5, lon=10.0, repeat=0)] for run in "abc"}
    out = tmp_path / "g.jsonl.zst"
    run_five(per_run, reference, out)
    report = score(consensus.iter_golden(out), [record(1, mmsi=5, lon=10.0, repeat=1)])
    assert report["types"]["1"]["fields"]["mmsi"] == {"correct": 1}
    assert report["types"]["1"]["fields"]["repeat"] == {"wrong": 1}


def private_secrets():
    return {"mmsi": 227000123, "name": "SECRETSHIP", "callsign": "CALLSECRET", "lon": 12.345678, "lat": 45.678901}


def test_an_aggregate_for_a_private_dataset_holds_no_value(tmp_path):
    reference = reference_of(*[5] * 12)
    secrets = private_secrets()
    per_run = {run: [{"line": n, "message_type": 5, **secrets} for n in range(1, 13)] for run in "abcd"}
    per_run["d"][0] = {"line": 1, "message_type": 5, **{**secrets, "name": "OTHERNAME"}}
    out = tmp_path / "private.consensus.jsonl.zst"
    aggregate, scores = run_five(per_run, reference, out)
    members = {FAMILIES[r]: [r] for r in "abcd"}
    result = {"dataset": "private-z", "visibility": "private", "method": {"families": members}, **aggregate}
    result = suppress_small(result)
    reports = {
        run: {"run": run, "family": FAMILIES[run], "dataset": "private-z", "visibility": "private", **report}
        for run, report in scores.items()
    }
    write_reports(result, reports, tmp_path / "results")
    text = "".join(p.read_text() for p in (tmp_path / "results").iterdir())
    for secret in ("SECRETSHIP", "CALLSECRET", "OTHERNAME", "227000123", "12.345678", "45.678901"):
        assert secret not in text
    assert "SECRETSHIP" in "".join(
        json.dumps(g) for g in consensus.iter_golden(out)
    )  # Only the local golden file has it.


def test_write_reports_refuses_a_private_aggregate_with_a_value(tmp_path):
    result = {
        "dataset": "private-z",
        "visibility": "private",
        "method": {"families": {"fa": ["a"]}},
        "leak": "SECRETSHIP",
    }
    with pytest.raises(ValueError, match="more than counts"):
        write_reports(result, {}, tmp_path)
    assert not list(tmp_path.iterdir())
    assert check_no_values({"x": {"12.5": 1}}, set())  # A key that is a value, not a name.


def test_small_counts_of_a_private_dataset_are_hidden():
    node = {"a": {"b": 3, "c": 12, "d": 0}, "e": [1], "visibility": "private", "share": 0.5}
    assert suppress_small(node) == {"a": {"b": None, "c": 12, "d": 0}, "e": [1], "visibility": "private", "share": 0.5}


def test_every_scored_field_name_exists_in_a_layout_of_its_type():
    for type_id in MESSAGE_SCHEMAS:
        for name in scored_fields(type_id):
            assert any(name in {f.name for f in layout.fields} for layout in MESSAGE_SCHEMAS[type_id].layouts)


def test_the_true_accuracy_of_a_run_is_attached_when_its_result_exists(tmp_path):
    (tmp_path / "a.accuracy.json").write_text(json.dumps({"totals": {"field_correct": 9, "field_wrong": 1}}))
    reports = {"a": {}, "b": {}}
    consensus.attach_true_accuracy(reports, tmp_path)
    assert reports["a"]["true_accuracy"] == {"correct": 9, "sentinel": 0, "wrong": 1, "absent": 0}
    assert "true_accuracy" not in reports["b"]
