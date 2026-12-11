"""Score the records of one adapter against a golden file.

A golden message and a record match when they share a line number. A record at
a line with no golden message is an extra. Each golden field gets one outcome:

- correct: the value matches within the resolution of the wire format.
- sentinel: the golden value is not available, and the library returned the raw
  not-available code instead of None. The library did not normalize it.
- wrong: the library returned another value.
- absent: the library did not return the field.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable

from ais_bench.generator.schema import MESSAGE_SCHEMAS, Field, Kind

META_KEYS = {"line", "layout", "message_type"}
NOT_SCORED = {"rot"}  # Libraries report rate of turn in different units. See docs/findings.md.
TOLERANCE_STEPS = 0.25  # Allowed error, as a fraction of the wire resolution.
EXAMPLES_PER_FIELD = 3
CRASH_MODULE = "ais_bench"  # `ais_bench.decode` writes this for a line where the library ended the process.


def _compare(expected, actual, field: Field) -> str:
    if expected is None:
        if actual is None:
            return "correct"
        if field.not_available is not None and _numeric_match(actual, field.not_available / field.scale, field):
            return "sentinel"
        return "wrong"
    if actual is None:
        return "correct" if expected == "" else "wrong"
    if field.kind is Kind.TEXT:
        return "correct" if isinstance(actual, str) and actual.rstrip("@ ") == expected else "wrong"
    if field.kind is Kind.BOOL:
        return "correct" if isinstance(actual, (bool, int)) and bool(actual) == expected else "wrong"
    return "correct" if _numeric_match(actual, expected, field) else "wrong"


def _numeric_match(actual, expected, field: Field) -> bool:
    if isinstance(actual, bool) or not isinstance(actual, (int, float)):
        return False
    if math.isnan(actual):
        return False
    tolerance = TOLERANCE_STEPS / field.scale if field.scale != 1.0 else 0.0
    return abs(actual - expected) <= tolerance + 1e-9


def score(golden: Iterable[dict], records: Iterable[dict]) -> dict:
    by_line: dict[int, list[dict]] = defaultdict(list)
    for record in records:
        by_line[record["line"]].append(record)
    golden_lines = set()
    crash_lines: list[dict] = []
    types: dict[int, dict] = {}
    for expected in golden:
        type_id = expected["message_type"]
        golden_lines.add(expected["line"])
        stats = types.setdefault(type_id, _empty_type())
        stats["golden"] += 1
        candidates = by_line.get(expected["line"], [])
        if not candidates:
            stats["missing"] += 1
            continue
        record = candidates[0]
        if record.get("error_module") == CRASH_MODULE:
            stats["crashes"] += 1
            crash_lines.append({"line": expected["line"], "message_type": type_id, "layout": expected.get("layout")})
        elif "error" in record:
            stats["errors"] += 1
            stats["error_examples"].setdefault(record["error"].split(":")[0], record["error"])
        elif record.get("message_type") != type_id:
            stats["wrong_type"] += 1
        elif record.get("unsupported"):
            stats["unsupported"] += 1
        else:
            stats["decoded"] += 1
            _score_fields(expected, record, stats)
    extras = sum(len(group) for line, group in by_line.items() if line not in golden_lines)
    return {
        "types": {str(t): types[t] for t in sorted(types)},
        "extra_records": extras,
        "crash_lines": crash_lines,
        "totals": _totals(types),
    }


def _empty_type() -> dict:
    return {
        "golden": 0,
        "decoded": 0,
        "unsupported": 0,
        "errors": 0,
        "crashes": 0,
        "missing": 0,
        "wrong_type": 0,
        "fields": {},
        "examples": {},
        "error_examples": {},
    }


def compare_fields(expected: dict, record: dict) -> dict[str, str]:
    """Return the outcome of each scored golden field: correct, sentinel, wrong, or absent."""
    layout = {f.name: f for f in MESSAGE_SCHEMAS[expected["message_type"]].layout(expected["layout"]).fields}
    outcomes = {}
    for name, value in expected.items():
        field = layout.get(name)
        if name in META_KEYS or name in NOT_SCORED or field is None or field.kind is Kind.RAW:
            continue
        outcomes[name] = "absent" if name not in record else _compare(value, record[name], field)
    return outcomes


def _score_fields(expected: dict, record: dict, stats: dict) -> None:
    for name, outcome in compare_fields(expected, record).items():
        stats["fields"].setdefault(name, Counter())[outcome] += 1
        if outcome == "wrong":
            examples = stats["examples"].setdefault(name, [])
            if len(examples) < EXAMPLES_PER_FIELD:
                examples.append({"line": expected["line"], "expected": expected[name], "actual": record[name]})


def _totals(types: dict[int, dict]) -> dict:
    totals = Counter()
    for stats in types.values():
        for key in ("golden", "decoded", "unsupported", "errors", "crashes", "missing", "wrong_type"):
            totals[key] += stats[key]
        for counts in stats["fields"].values():
            totals.update({f"field_{k}": v for k, v in counts.items()})
    return dict(totals)
