import json
import sys
import textwrap

from ais_bench.robustness import classify, supervise

GOLDEN = {"message_type": 1, "layout": "class_a", "mmsi": 1, "sog": 13.9}
MESSAGE = {"line": 1, "message_type": 1, "mmsi": 1, "sog": 13.9}


def case(expect, golden=GOLDEN, clean=("x",), flagged_ok=False):
    return {
        "case": 0,
        "expect": expect,
        "golden": golden,
        "clean_lines": list(clean) if clean else None,
        "flagged_ok": flagged_ok,
    }


def result(records, baseline=None):
    out = {"case": 0, "records": records, "seconds": 0.0}
    if baseline is not None:
        out["baseline"] = baseline
    return out


def test_reject_cases():
    assert classify(case("reject", None, None), result([])) == "ok"
    assert (
        classify(case("reject", None, None), result([{"line": 1, "error": "DecodeError: x", "error_module": "lib"}]))
        == "ok"
    )
    assert classify(case("reject", None, None), result([MESSAGE])) == "false_accept"


def test_internal_errors_are_failures_but_value_errors_are_not():
    internal = {"line": 1, "error": "IndexError: out of range", "error_module": "builtins"}
    value = {"line": 1, "error": "ValueError: bad", "error_module": "builtins"}
    assert classify(case("reject", None, None), result([internal])) == "internal_error"
    assert classify(case("reject", None, None), result([value])) == "ok"


def test_crash_hang_and_adapter_error():
    assert classify(case("reject", None, None), {"case": 0, "crash": -11}) == "crash"
    assert classify(case("reject", None, None), {"case": 0, "hang": True}) == "hang"
    assert (
        classify(case("reject", None, None), result([{"line": 1, "adapter_error": "KeyError: x"}])) == "adapter_error"
    )


def test_recover_compares_with_the_library_baseline():
    assert classify(case("recover"), result([MESSAGE], [MESSAGE])) == "ok"
    assert classify(case("recover"), result([], [MESSAGE])) == "lost"
    assert classify(case("recover"), result([{**MESSAGE, "sog": 1.0}], [MESSAGE])) == "wrong_content"
    assert classify(case("recover"), result([MESSAGE, {**MESSAGE, "mmsi": 2}], [MESSAGE])) == "false_accept"


def test_message_the_library_cannot_decode_is_unsupported():
    assert classify(case("recover"), result([], [])) == "unsupported"
    other = {"line": 1, "message_type": 1, "unsupported": True}
    assert classify(case("recover"), result([other], [other])) == "unsupported"


def test_either_accepts_rejection_or_the_same_message_only():
    assert classify(case("either"), result([], [MESSAGE])) == "ok"
    assert classify(case("either"), result([MESSAGE], [MESSAGE])) == "ok"
    assert classify(case("either"), result([{**MESSAGE, "mmsi": 2}], [MESSAGE])) == "wrong_content"
    assert classify(case("either", GOLDEN, None), result([])) == "ok"


def test_text_none_and_empty_are_the_same():
    base = {**MESSAGE, "name_extension": None}
    assert classify(case("either"), result([{**MESSAGE, "name_extension": ""}], [base])) == "ok"


def test_without_a_baseline_values_are_checked_against_the_golden_file():
    wrong = {**MESSAGE, "sog": 1.0}
    assert classify(case("either", clean=None), result([MESSAGE])) == "ok"
    assert classify(case("either", clean=None), result([wrong])) == "wrong_content"
    assert classify(case("either", clean=None, flagged_ok=True), result([{**MESSAGE, "sog": None}])) == "ok"


def test_supervisor_records_a_crash_and_a_hang_and_continues(tmp_path):
    script = tmp_path / "child.py"
    script.write_text(
        textwrap.dedent(
            """
            import json, os, sys, time
            for case in range(int(sys.argv[1]), 6):
                if case == 2:
                    os._exit(3)
                if case == 4:
                    time.sleep(60)
                print(json.dumps({"case": case, "records": [], "seconds": 0.0}), flush=True)
            """
        )
    )
    results = supervise(lambda start: [sys.executable, str(script), str(start)], 6, timeout=1.0)
    assert sorted(results) == [0, 1, 2, 3, 4, 5]
    assert results[2] == {"crash": 3}
    assert results[4] == {"hang": True}
    assert all("records" in results[n] for n in (0, 1, 3, 5))
    assert json.dumps(results)
