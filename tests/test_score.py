from ais_bench.score.accuracy import score

GOLDEN_POSITION = {
    "line": 1,
    "layout": "class_a",
    "message_type": 1,
    "mmsi": 1,
    "sog": 13.9,
    "lon": 11.5,
    "lat": None,
    "nav_status": 0,
}


def run(golden, records):
    return score(golden, records)["types"]["1"]


def outcome(stats, field):
    return dict(stats["fields"][field])


def test_correct_wrong_and_absent_fields():
    record = {"line": 1, "message_type": 1, "mmsi": 1, "sog": 14.5, "lon": 11.5, "lat": None}
    stats = run([GOLDEN_POSITION], [record])
    assert stats["decoded"] == 1
    assert outcome(stats, "mmsi") == {"correct": 1}
    assert outcome(stats, "sog") == {"wrong": 1}
    assert outcome(stats, "nav_status") == {"absent": 1}
    assert stats["examples"]["sog"] == [{"line": 1, "expected": 13.9, "actual": 14.5}]


def test_values_within_a_quarter_of_the_wire_step_are_correct():
    record = {"line": 1, "message_type": 1, "sog": 13.9000004, "lon": 11.5 + 1e-7, "lat": None}
    stats = run([GOLDEN_POSITION], [record])
    assert outcome(stats, "sog") == {"correct": 1}
    assert outcome(stats, "lon") == {"correct": 1}


def test_not_available_as_none_is_correct_and_as_the_sentinel_is_reported():
    expected = {**GOLDEN_POSITION, "lat": None}
    normalized = run([expected], [{"line": 1, "message_type": 1, "lat": None}])
    passthrough = run([expected], [{"line": 1, "message_type": 1, "lat": 91.0}])
    wrong = run([expected], [{"line": 1, "message_type": 1, "lat": 45.0}])
    assert outcome(normalized, "lat") == {"correct": 1}
    assert outcome(passthrough, "lat") == {"sentinel": 1}
    assert outcome(wrong, "lat") == {"wrong": 1}


def test_message_level_outcomes():
    golden = [{**GOLDEN_POSITION, "line": n} for n in range(1, 6)]
    records = [
        {"line": 1, "message_type": 1},
        {"line": 2, "error": "DecodeError: bad"},
        {"line": 3, "message_type": 1, "unsupported": True},
        {"line": 4, "message_type": 5},
        {"line": 99, "message_type": 1},
    ]
    report = score(golden, records)
    stats = report["types"]["1"]
    assert (stats["decoded"], stats["errors"], stats["unsupported"], stats["wrong_type"], stats["missing"]) == (
        1,
        1,
        1,
        1,
        1,
    )
    assert report["extra_records"] == 1


def test_text_ignores_padding_and_empty_matches_none():
    golden = {"line": 1, "layout": "static_voyage", "message_type": 5, "name": "SEA", "destination": ""}
    stats = score([golden], [{"line": 1, "message_type": 5, "name": "SEA@@@@", "destination": None}])["types"]["5"]
    assert outcome(stats, "name") == {"correct": 1}
    assert outcome(stats, "destination") == {"correct": 1}


def test_crash_records_are_counted_separately():
    golden = [{"line": 1, "message_type": 1, "layout": "1"}, {"line": 2, "message_type": 1, "layout": "1"}]
    records = [{"line": 1, "error": "Crash: x", "error_module": "ais_bench"}, {"line": 2, "error": "ValueError: y"}]
    report = score(golden, records)
    assert report["totals"]["crashes"] == 1
    assert report["totals"]["errors"] == 1
    assert report["crash_lines"] == [{"line": 1, "message_type": 1, "layout": "1"}]


def test_binary_pairs_and_name_extension():
    golden = [
        {"line": 1, "layout": "broadcast_binary", "message_type": 8, "mmsi": 1, "dac": 200, "fid": 55, "data": ""},
        {"line": 2, "layout": "broadcast_binary", "message_type": 8, "mmsi": 1, "dac": 200, "fid": 55, "data": ""},
        {"line": 3, "layout": "broadcast_binary", "message_type": 8, "mmsi": 1, "dac": 1, "fid": 0, "data": ""},
        {"line": 4, "layout": "addressed_binary", "message_type": 6, "mmsi": 1, "dac": 1, "fid": 0, "data": ""},
        {"line": 5, "layout": "aton", "message_type": 21, "mmsi": 1, "name": "ABC", "name_extension": "DEF"},
        {"line": 6, "layout": "aton", "message_type": 21, "mmsi": 1, "name": "ABC", "name_extension": "DEF"},
    ]
    records = [
        {"line": 1, "message_type": 8, "mmsi": 1},
        {"line": 3, "message_type": 8, "unsupported": True},
        {"line": 4, "error": "ValueError: short"},
        {"line": 5, "message_type": 21, "mmsi": 1, "name": "ABCDEF"},
        {"line": 6, "message_type": 21, "mmsi": 1, "name": "ABC", "name_extension": "DEF"},
    ]
    report = score(golden, records)
    assert report["binary_pairs"]["8"] == {
        "1/0": {"unsupported": 1},
        "200/55": {"decoded": 1, "dropped": 1},
    }
    assert report["binary_pairs"]["6"] == {"1/0": {"error": 1}}
    assert report["name_extension"] == {"with_extension": 2, "separate": 1, "joined": 1, "absent": 0, "wrong": 0}
