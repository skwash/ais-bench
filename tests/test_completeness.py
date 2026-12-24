import json

from ais_bench.score.completeness import (
    BAD_CHECKSUM,
    all_reference,
    build_reference,
    completeness,
    iter_record_outcomes,
    run_report,
    unsupported_types,
)

PAYLOAD = "13u?etPv2;0n:dDPwUM1U1Cb069D"
TYPE_5 = "5" + "0" * 34


def sentence(total, number, sequence, payload, bad=False, pad=0):
    body = f"AIVDM,{total},{number},{sequence},A,{payload},{pad}"
    value = 0
    for char in body.encode():
        value ^= char
    value = value ^ 1 if bad else value
    return f"!{body}*{value:02X}".encode()


LINES = [
    sentence(1, 1, "", PAYLOAD),  # 1: type 1
    sentence(1, 1, "", PAYLOAD, bad=True),  # 2: bad checksum
    sentence(2, 1, "3", TYPE_5),  # 3: first fragment
    sentence(2, 2, "3", "0" * 36),  # 4: last fragment, type 5
    b"$GPGGA,1,2,3",  # 5: not AIS
    sentence(1, 1, "", "13"),  # 6: payload too short
]


def test_reference_marks_last_fragment_and_bad_checksum():
    reference = build_reference(LINES, len(LINES))
    assert reference[1] == 1
    assert reference[2] == BAD_CHECKSUM
    assert reference[3] == 255
    assert reference[4] == 5
    assert reference[5] == reference[6] == 255


def test_a_payload_may_lack_trailing_spare_bits_only():
    payload = "5" + "0" * 69  # Type 5 with 420 bits, before the fill bits.
    lines = [sentence(1, 1, "", payload, pad=2), sentence(1, 1, "", payload, pad=3), sentence(1, 1, "", payload)]
    reference = build_reference(lines, 3)
    assert [reference[1], reference[2], reference[3]] == [5, 255, 5]
    short_position = sentence(1, 1, "", PAYLOAD[:20])  # Type 1 with 120 bits cuts real fields.
    assert build_reference([short_position], 1)[1] == 255
    assert build_reference([sentence(1, 1, "", PAYLOAD)], 1)[1] == 1


def test_type_24_part_b_needs_more_bits_than_part_a():
    part_b = "H" + "0" * 5 + chr(48 + 4) + "0" * 20  # The part number bits (38-39) are 1. 27 chars give 162 bits.
    part_a = "H" + "0" * 26
    assert build_reference([sentence(1, 1, "", part_b)], 1)[1] == 24
    assert build_reference([sentence(1, 1, "", part_b[:-1])], 1)[1] == 255
    assert build_reference([sentence(1, 1, "", part_a)], 1)[1] == 24


def test_completeness_and_overdecode_are_separate():
    reference = build_reference(LINES, len(LINES))
    outcomes = [(1, "decoded"), (2, "decoded"), (4, "error"), (6, "decoded"), (6, "decoded")]
    report = completeness(reference, outcomes)
    assert report["reference_count"] == 2
    assert report["correct_decoded"] == 1
    assert report["completeness"] == 0.5
    assert report["missed"] == 1
    assert report["overdecode"] == {"total": 3, "bad_checksum": 1, "other": 2}
    assert report["records"] == 5
    assert report["error_records"] == 1


def test_a_repeated_record_counts_once_as_correct():
    reference = build_reference(LINES, len(LINES))
    assert completeness(reference, [(1, "decoded"), (1, "decoded")])["correct_decoded"] == 1


def test_unsupported_types_are_out_of_scope():
    reference = build_reference(LINES, len(LINES))
    report = completeness(reference, [(1, "decoded"), (4, "unsupported")], out_of_scope=[5])
    assert report["reference_count"] == 1
    assert report["out_of_scope_count"] == 1
    assert report["out_of_scope_types"] == [5]
    assert report["completeness"] == 1.0
    assert report["missed"] == 0


def test_record_outcomes_read_the_key_after_the_line_number(tmp_path):
    lines = [
        {"line": 1, "message_type": 1, "mmsi": 5},
        {"line": 2, "error": "ValueError: x", "error_module": "builtins"},
        {"line": 3, "message_type": 4, "unsupported": True},
        {"line": 4, "adapter_error": "KeyError: 'error'"},
    ]
    path = tmp_path / "records.jsonl"
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in lines))
    assert list(iter_record_outcomes(path)) == [(1, "decoded"), (2, "error"), (3, "unsupported"), (4, "decoded")]


def test_all_reference_counts_unsupported_types_as_missed():
    reference = build_reference(LINES, len(LINES))
    out_of_scope = [reference[1]]
    report = completeness(reference, [], out_of_scope=out_of_scope)
    counts = all_reference(report)
    assert counts["total"] == report["reference_total"] == report["reference_count"] + report["out_of_scope_count"]
    assert counts["missed"] == counts["total"] and counts["unsupported"] == report["out_of_scope_count"] > 0
    decoded = completeness(reference, [(1, "decoded"), (1, "decoded")], out_of_scope=out_of_scope)
    assert decoded["decoded_out_of_scope"] == 1
    assert all_reference(decoded)["decoded"] == 1


def test_unsupported_types_come_from_the_accuracy_result():
    accuracy = {"types": {"1": {"golden": 5, "decoded": 5}, "4": {"golden": 5, "decoded": 0}}}
    assert unsupported_types(accuracy) == [4]


def test_run_report_reads_a_dataset(tmp_path):
    import zstandard

    prefix = tmp_path / "tiny"
    data = b"".join(b"%d\t%s\n" % (i, line) for i, line in enumerate(LINES))
    (tmp_path / "tiny.nmea.zst").write_bytes(zstandard.ZstdCompressor().compress(data))
    (tmp_path / "tiny.json").write_text(json.dumps({"id": "tiny", "lines": len(LINES), "sha256": "ab" * 32}))
    records = tmp_path / "records.jsonl"
    records.write_text('{"line":1,"message_type":1}\n{"line":2,"message_type":1}\n')
    report = run_report(prefix, records, "demo", cache_dir=tmp_path)
    assert (report["adapter"], report["dataset"]) == ("demo", "tiny")
    assert report["correct_decoded"] == 1 and report["overdecode"]["bad_checksum"] == 1
    assert list(tmp_path.glob("*.reference.zst"))
    assert run_report(prefix, records, "demo", cache_dir=tmp_path) == report
    text = json.dumps(report)
    assert "AIVDM" not in text


def test_validate_results_accepts_completeness(tmp_path):
    from ais_bench.site import validate_results

    ok = {
        "schema": 1,
        "adapter": "pyais",
        "dataset": "d",
        "reference_count": 1,
        "correct_decoded": 1,
        "completeness": 1.0,
        "missed": 0,
        "overdecode": {"total": 0, "bad_checksum": 0, "other": 0},
        "records": 1,
    }
    (tmp_path / "pyais.completeness.d.json").write_text(json.dumps(ok))
    assert validate_results(tmp_path) == []
    del ok["missed"]
    (tmp_path / "pyais.completeness.d.json").write_text(json.dumps(ok))
    assert any("missing keys" in p for p in validate_results(tmp_path))


def test_site_shows_completeness_on_the_accuracy_page(tmp_path):
    from ais_bench.site import COMPLETENESS_RULE, build_site
    from test_site import LIBRARIES, _write_results

    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    report = {
        "schema": 1,
        "adapter": "pyais",
        "dataset": "vernon-2016",
        "reference_count": 100,
        "correct_decoded": 99,
        "completeness": 0.99,
        "missed": 1,
        "overdecode": {"total": 7, "bad_checksum": 5, "other": 2},
        "out_of_scope_count": 25,
        "records": 106,
    }
    (results / "pyais.completeness.vernon-2016.json").write_text(json.dumps(report))
    build_site(results, LIBRARIES, out)
    page = (out / "accuracy.html").read_text()
    assert "Completeness" in page and "<td>106</td>" in page
    assert "79.20%" in page and "99.00%" in page  # 99 of 125 counted, 99 of 100 supported shown as information
    assert COMPLETENESS_RULE in page and "Coverage" in page
    for name in ("binary.html", "method.html"):
        assert COMPLETENESS_RULE in (out / name).read_text()
    assert '<th scope="col">Coverage</th>' in (out / "index.html").read_text()
