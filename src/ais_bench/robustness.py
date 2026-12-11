"""Run adversarial cases against an adapter and score how it behaves.

A supervisor starts a child process that decodes one case at a time and writes
one JSON line per case. If the child dies or stops answering, the supervisor
records a crash or a hang for the case in progress and restarts the child at
the next case.

Outcomes of a case:

- ok: the parser did what the case expects.
- false_accept: the parser returned a message that it should not return.
- lost: the parser did not return a message that it should return.
- wrong_content: the parser returned the message with a wrong value.
- internal_error: the library raised a built-in exception, such as IndexError, that it does not define.
- crash: the process died.
- hang: the process did not answer in time.
- unsupported: the library does not decode this type, so the case cannot judge it.
- adapter_error: the adapter failed to convert a result. This is a harness bug, not a library result.
"""

from __future__ import annotations

import json
import selectors
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from ais_bench.score.accuracy import compare_fields

DEFAULT_TIMEOUT_SECONDS = 10.0
OUTCOMES = (
    "ok",
    "false_accept",
    "lost",
    "wrong_content",
    "internal_error",
    "crash",
    "hang",
    "unsupported",
    "adapter_error",
)
LIBRARY_BUILTIN_ERRORS = {"ValueError"}  # Libraries use ValueError on purpose to reject input.
EXAMPLES_PER_MUTATION = 3


def run_cases(adapter, lines: list[bytes], cases: list[dict], start: int, out=sys.stdout) -> None:
    """Child process loop. Decode each case with a fresh parser and print one JSON line."""
    for case in cases[start:]:
        first = case["first_line"] - 1
        case_lines = lines[first : first + case["lines"]]
        began = time.perf_counter()
        records = [adapter.record(number, native) for number, native in adapter.parse(case_lines)]
        elapsed = time.perf_counter() - began
        result = {"case": case["case"], "records": records, "seconds": round(elapsed, 4)}
        if case.get("clean_lines"):
            clean = [line.encode("latin-1") for line in case["clean_lines"]]
            result["baseline"] = [adapter.record(number, native) for number, native in adapter.parse(clean)]
        out.write(json.dumps(result) + "\n")
        out.flush()


def supervise(
    command_for: Callable[[int], list[str]], case_count: int, timeout: float = DEFAULT_TIMEOUT_SECONDS
) -> dict[int, dict]:
    """Run the child until every case has a result. `command_for(start)` returns the child command."""
    results: dict[int, dict] = {}
    next_case = 0
    while next_case < case_count:
        child = subprocess.Popen(command_for(next_case), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        selector = selectors.DefaultSelector()
        selector.register(child.stdout, selectors.EVENT_READ)
        try:
            while next_case < case_count:
                if not selector.select(timeout):
                    results[next_case] = {"hang": True}
                    child.kill()
                    break
                raw = child.stdout.readline()
                if not raw:
                    results[next_case] = {"crash": child.wait()}
                    break
                try:
                    result = json.loads(raw)
                except json.JSONDecodeError:
                    continue  # A library printed to stdout. Ignore the line.
                results[result["case"]] = result
                next_case = result["case"] + 1
            else:
                child.wait()
                continue
            next_case += 1
        finally:
            selector.close()
            child.stdout.close()
            child.kill()
            child.wait()
    return results


def _is_internal(record: dict) -> bool:
    module, name = record.get("error_module"), record.get("error", "").split(":")[0]
    return module == "builtins" and name not in LIBRARY_BUILTIN_ERRORS


def classify(case: dict, result: dict) -> str:
    if "crash" in result:
        return "crash"
    if "hang" in result:
        return "hang"
    records = result["records"]
    if any("adapter_error" in r for r in records):
        return "adapter_error"
    if any(_is_internal(r) for r in records if "error" in r):
        return "internal_error"
    decoded = [r for r in records if "error" not in r]
    golden = case["golden"]
    expect = case["expect"]
    if expect == "reject":
        return "false_accept" if decoded else "ok"
    return _classify_expected_message(expect, golden, decoded, case["flagged_ok"], result.get("baseline"))


def _classify_expected_message(
    expect: str, golden: dict | None, decoded: list[dict], flagged_ok: bool, baseline
) -> str:
    if golden is None:
        return "ok"
    if baseline is not None:
        return _classify_against_baseline(expect, decoded, baseline)
    matching = [r for r in decoded if r.get("message_type") == golden["message_type"]]
    if not matching:
        return "ok" if not decoded else "wrong_content"
    if any(r.get("unsupported") for r in matching):
        return "unsupported"
    if any(_has_wrong_field(golden, r, flagged_ok) for r in matching):
        return "wrong_content"
    return "ok"


def _same_value(expected, actual) -> bool:
    return expected == actual or (expected in (None, "") and actual in (None, ""))


def _same_message(baseline: dict, record: dict) -> bool:
    return all(_same_value(value, record.get(key)) for key, value in baseline.items() if key != "line")


def _classify_against_baseline(expect: str, decoded: list[dict], baseline: list[dict]) -> str:
    """Compare with what the library returns for the original, unbroken message."""
    expected = [r for r in baseline if "error" not in r and "adapter_error" not in r]
    if not expected or expected[0].get("unsupported"):
        return "unsupported"
    target = expected[0]
    same = [r for r in decoded if _same_message(target, r)]
    if same:
        return "false_accept" if expect == "recover" and len(decoded) > len(same) else "ok"
    if decoded:
        return (
            "wrong_content"
            if any(r.get("message_type") == target.get("message_type") for r in decoded)
            else ("wrong_content" if expect == "either" else "lost")
        )
    return "lost" if expect == "recover" else "ok"


def _has_wrong_field(golden: dict, record: dict, flagged_ok: bool) -> bool:
    for name, outcome in compare_fields(golden, record).items():
        if outcome == "wrong" and not (flagged_ok and record.get(name) is None):
            return True
    return False


def score_cases(cases: list[dict], results: dict[int, dict], lines: list[bytes]) -> dict:
    by_mutation: dict[str, dict] = {}
    for case in cases:
        result = results[case["case"]]
        outcome = classify(case, result)
        entry = by_mutation.setdefault(
            case["mutation"],
            {"cases": 0, "expect": case["expect"], "outcomes": Counter(), "examples": [], "max_seconds": 0.0},
        )
        entry["cases"] += 1
        entry["outcomes"][outcome] += 1
        entry["max_seconds"] = max(entry["max_seconds"], result.get("seconds", 0.0))
        if outcome not in ("ok", "unsupported") and len(entry["examples"]) < EXAMPLES_PER_MUTATION:
            first = case["first_line"] - 1
            shown = [line[:120].decode("latin-1") for line in lines[first : first + min(case["lines"], 3)]]
            entry["examples"].append(
                {"case": case["case"], "outcome": outcome, "lines": shown, "detail": _detail(case, result)}
            )
    totals: Counter = Counter()
    for entry in by_mutation.values():
        totals.update(entry["outcomes"])
        entry["outcomes"] = dict(entry["outcomes"])
    return {"mutations": by_mutation, "totals": dict(totals)}


def _field_differences(result: dict) -> dict:
    """Fields where the first decoded record differs from the baseline, as (baseline, actual)."""
    baseline = [r for r in result.get("baseline", []) if "error" not in r]
    decoded = [r for r in result["records"] if "error" not in r]
    if not baseline or not decoded:
        return {}
    target, actual = baseline[0], decoded[0]
    return {k: (v, actual.get(k)) for k, v in target.items() if k != "line" and not _same_value(v, actual.get(k))}


def _golden_differences(case: dict, result: dict) -> dict:
    decoded = [
        r for r in result["records"] if "error" not in r and r.get("message_type") == case["golden"]["message_type"]
    ]
    if not decoded:
        return {}
    wrong = [name for name, outcome in compare_fields(case["golden"], decoded[0]).items() if outcome == "wrong"]
    return {name: (case["golden"][name], decoded[0].get(name)) for name in wrong}


def _detail(case: dict, result: dict) -> object:
    if "crash" in result:
        return f"exit code {result['crash']}"
    if "hang" in result:
        return "no answer in time"
    differences = (
        _golden_differences(case, result)
        if case["golden"] and not case.get("clean_lines")
        else _field_differences(result)
    )
    if differences:
        return {"differences": dict(list(differences.items())[:4])}
    return [
        {k: v for k, v in r.items() if k in ("message_type", "error", "unsupported")} for r in result["records"][:3]
    ]


def run_robustness(adapter: str, python: str, prefix: Path, cases: list[dict], timeout: float) -> dict[int, dict]:
    def command_for(start: int) -> list[str]:
        return [
            python,
            "-m",
            "ais_bench.cli",
            "run-cases",
            "--adapter",
            adapter,
            "--dataset",
            str(prefix),
            "--start",
            str(start),
        ]

    return supervise(command_for, len(cases), timeout)
