"""Scores of one library in six categories, from the result files of one run. The functions are pure: no I/O.

Each category gives a score from 0 to 100, or None when its input is missing, and a sentence that says why. The
categories accuracy, completeness, robustness, and capability also give a sentence that says what would raise the
score. `overall_score` is the weighted mean of the available categories. It is internal: it orders the libraries on
the site and appears nowhere else. A change to any formula or constant needs a new `SCORE_VERSION`.
"""

from __future__ import annotations

import math
from collections import Counter

from ais_bench.groups import group_rank
from ais_bench.score.completeness import all_reference

SCORE_VERSION = 3

CATEGORIES = ("accuracy", "completeness", "robustness", "capability", "performance", "maintenance")
CATEGORY_LABELS = {
    "accuracy": "Accuracy",
    "completeness": "Completeness",
    "robustness": "Robustness",
    "capability": "Capability",
    "performance": "Performance",
    "maintenance": "Maintenance",
}
CATEGORY_WEIGHTS = dict.fromkeys(CATEGORIES, 1.0)

MESSAGE_TYPE_COUNT = 27
CAPABILITY_MIN_DECODED = 1

SYNTHETIC_DATASET = "synthetic-v1"
OVERDECODE_PENALTY_CAP = 0.2

BAD_ROBUSTNESS_OUTCOMES = frozenset(
    {"false_accept", "lost", "wrong_content", "internal_error", "crash", "hang", "adapter_error"}
)

PERFORMANCE_MODES = ("parse", "extract")
PERFORMANCE_DECADES = 3

MAINTENANCE_FRESH_DAYS = 180
MAINTENANCE_STALE_DAYS = 730
MAINTENANCE_POINTS_PER_RELEASE_BEHIND = 10

LISTED_CONTRIBUTORS = 3


def _round(value: float) -> float:
    return round(value, 1)


def _percent(share: float) -> str:
    return f"{share * 100:.1f}%"


def _count(number: float) -> str:
    return f"{number:,.0f}"


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _missing(why: str) -> dict:
    return {"score": None, "why": why, "raise": ""}


def _result(score: float, why: str, raise_text: str = "") -> dict:
    return {"score": _round(max(0.0, min(100.0, score))), "why": why, "raise": raise_text}


def _type_label(type_id: str) -> str:
    return f"type {type_id}"


def _field_losses(accuracy: dict) -> Counter:
    """Wrong and absent fields, counted for each (type, field)."""
    losses: Counter = Counter()
    for type_id, stats in accuracy["types"].items():
        for name, counts in stats["fields"].items():
            lost = counts.get("wrong", 0) + counts.get("absent", 0)
            if lost:
                losses[(type_id, name)] += lost
    return losses


def coverage(totals: dict) -> float | None:
    """Share of the golden messages that the library decoded. None when the totals name no golden message.

    It is shown next to each accuracy number, because accuracy covers decoded messages only. It is not part of the
    accuracy score.
    """
    golden = totals.get("golden", 0)
    return totals.get("decoded", 0) / golden if golden else None


def accuracy_score(accuracy: dict | None) -> dict:
    """Share of scored fields that are correct. A scored field is correct, wrong, or absent."""
    if not accuracy or "totals" not in accuracy:
        return _missing("No accuracy result in this run.")
    totals = accuracy["totals"]
    correct = totals.get("field_correct", 0)
    wrong, absent = totals.get("field_wrong", 0), totals.get("field_absent", 0)
    scored = correct + wrong + absent
    if not scored:
        return _missing("The accuracy result has no scored fields.")
    share = correct / scored
    why = (
        f"{_percent(share)} of {_count(scored)} scored fields correct; {_count(wrong)} wrong, {_count(absent)} absent."
    )
    covered = coverage(totals)
    if covered is not None:
        why += (
            f" Coverage: {_percent(covered)} of {_count(totals['golden'])} messages decoded on {SYNTHETIC_DATASET}. "
            "Accuracy counts decoded messages only."
        )
    losses = _field_losses(accuracy)
    top = losses.most_common(LISTED_CONTRIBUTORS)
    if not top:
        return _result(share * 100, why, "No wrong or absent fields are left.")
    gain = sum(count for _, count in top) / scored * 100
    named = _join([f"{_type_label(t)} {name} ({_count(n)})" for (t, name), n in top])
    return _result(share * 100, why, f"Fix {named} to add {gain:.1f} points.")


def _synthetic_gaps(accuracy: dict | None) -> list[tuple[str, int]]:
    if not accuracy:
        return []
    gaps = [(t, s["golden"] - s["decoded"]) for t, s in accuracy["types"].items() if s["golden"] > s["decoded"]]
    return sorted(gaps, key=lambda item: -item[1])


def completeness_score(accuracy: dict | None, completeness: dict[str, dict]) -> dict:
    """Mean over datasets. Synthetic: decoded share of golden. Others: decoded share of the whole reference, minus an
    overdecode penalty. A message of a type that the library does not decode counts as missed on every dataset.

    `completeness` maps a dataset ID to the completeness report of the run on it.
    """
    parts: list[tuple[str, float, str]] = []
    if accuracy and "totals" in accuracy and accuracy["totals"].get("golden"):
        totals = accuracy["totals"]
        share = totals["decoded"] / totals["golden"]
        missed = totals["golden"] - totals["decoded"]
        parts.append(
            (
                SYNTHETIC_DATASET,
                share,
                f"decoded {_percent(share)} of golden messages on {SYNTHETIC_DATASET}; missed {_count(missed)}",
            )
        )
    for dataset in sorted(completeness):
        report = completeness[dataset]
        counts = all_reference(report)
        total = counts["total"]
        penalty = min(OVERDECODE_PENALTY_CAP, report["overdecode"]["total"] / total) if total else 0.0
        share = max(0.0, counts["share"] - penalty)
        text = (
            f"decoded {_percent(counts['share'])} of reference messages on {dataset}; missed {_count(counts['missed'])}"
        )
        if counts["unsupported"]:
            text += f" ({_count(counts['unsupported'])} are of types that the library does not decode)"
        if penalty:
            text += f", overdecode costs {penalty * 100:.1f} points"
        parts.append((dataset, share, text))
    if not parts:
        return _missing("No golden file result and no completeness result in this run.")
    score = sum(share for _, share, _ in parts) / len(parts) * 100
    why = "; ".join(text for _, _, text in parts) + "."
    why = why[0].upper() + why[1:]
    if len(parts) < 2 and not completeness:
        why += " No completeness result for the public or private datasets in this run."
    gaps = _synthetic_gaps(accuracy)[:LISTED_CONTRIBUTORS]
    if gaps:
        named = _join([f"{_type_label(t)} ({_count(n)} missed)" for t, n in gaps])
        raise_text = f"Decode more of {named}."
    elif any(report["overdecode"]["total"] for report in completeness.values()):
        raise_text = "Reject the lines that the reference does not hold (overdecode)."
    else:
        raise_text = "No decoded gaps are left."
    return _result(score, why, raise_text)


def robustness_score(robustness: dict | None) -> dict:
    """Share of scored adversarial cases with the outcome `ok`. Cases with the outcome `unsupported` are not scored."""
    if not robustness or "totals" not in robustness:
        return _missing("No robustness result in this run (the harness has no robustness mode).")
    totals = robustness["totals"]
    unsupported = totals.get("unsupported", 0)
    cases = sum(totals.values()) - unsupported
    if not cases:
        return _missing("The robustness result has no scored cases.")
    ok = totals.get("ok", 0)
    bad = {name: n for name, n in totals.items() if name in BAD_ROBUSTNESS_OUTCOMES and n}
    parts = [f"{name.replace('_', ' ')} ({_count(n)})" for name, n in sorted(bad.items(), key=lambda i: -i[1])]
    if unsupported:
        parts.append(f"{_count(unsupported)} unsupported cases not scored")
    why = f"{_percent(ok / cases)} of {_count(cases)} scored adversarial cases handled correctly" + (
        f"; {_join(parts)}." if parts else "."
    )
    failures = []
    for name, entry in robustness.get("mutations", {}).items():
        lost = sum(n for o, n in entry["outcomes"].items() if o in BAD_ROBUSTNESS_OUTCOMES)
        if lost:
            failures.append((name, lost))
    failures.sort(key=lambda item: (-item[1], item[0]))
    top = failures[:LISTED_CONTRIBUTORS]
    if not top:
        return _result(ok / cases * 100, why, "No failed cases are left.")
    gain = sum(n for _, n in top) / cases * 100
    named = _join([f"{name} ({n} of {robustness['mutations'][name]['cases']})" for name, n in top])
    return _result(ok / cases * 100, why, f"Handle {named} to add {gain:.1f} points.")


def capability_score(accuracy: dict | None) -> dict:
    """Message types with at least `CAPABILITY_MIN_DECODED` decoded golden messages, as a share of the 27 types."""
    if not accuracy or "types" not in accuracy:
        return _missing("No accuracy result in this run, so no decoded types are known.")
    decoded = sorted((int(t) for t, s in accuracy["types"].items() if s["decoded"] >= CAPABILITY_MIN_DECODED))
    absent = sorted(set(range(1, MESSAGE_TYPE_COUNT + 1)) - set(decoded))
    why = f"Decodes {len(decoded)} of {MESSAGE_TYPE_COUNT} message types."
    raise_text = (
        f"Decode type{'s' if len(absent) != 1 else ''} {_join([str(t) for t in absent])}."
        if absent
        else "All types decode."
    )
    return _result(len(decoded) / MESSAGE_TYPE_COUNT * 100, why, raise_text)


def _performance_points(rate: float, fastest: float) -> float:
    if rate <= 0 or fastest <= 0:
        return 0.0
    return max(0.0, min(1.0, 1 + math.log10(rate / fastest) / PERFORMANCE_DECADES)) * 100


def _rate(report: dict, mode: str) -> float:
    return report[mode]["messages_per_second"]["median"]


def performance_scores(perf: dict[str, dict[str, dict]]) -> dict[str, dict]:
    """Score every adapter. `perf` maps a dataset ID to {adapter: headline perf report}.

    Only the headline run of each library counts (see `ais_bench.runs`). Points for one dataset and mode:
    100 * clamp(1 + log10(rate / fastest rate) / PERFORMANCE_DECADES, 0, 1). The fastest run on the dataset is the
    reference. The score is the mean over modes and datasets.
    """
    points: dict[str, list[float]] = {}
    notes: dict[str, list[str]] = {}
    for dataset in sorted(perf):
        reports = perf[dataset]
        fastest = {mode: max((_rate(r, mode) for r in reports.values()), default=0.0) for mode in PERFORMANCE_MODES}
        for adapter, report in reports.items():
            shares = []
            for mode in PERFORMANCE_MODES:
                rate = _rate(report, mode)
                points.setdefault(adapter, []).append(_performance_points(rate, fastest[mode]))
                share = _percent(rate / fastest[mode]) if fastest[mode] else "0.0%"
                shares.append(f"{mode} {share}")
            notes.setdefault(adapter, []).append(f"{dataset}: {' and '.join(shares)}")
    out = {}
    for adapter, values in points.items():
        why = "Median throughput as a share of the fastest run on the same dataset. " + "; ".join(notes[adapter]) + "."
        out[adapter] = _result(sum(values) / len(values), why)
    return out


def maintenance_score(entry: dict | None) -> dict:
    """100 for a release within `MAINTENANCE_FRESH_DAYS`, falling linearly to 0 at `MAINTENANCE_STALE_DAYS`.

    Each release behind the benchmarked version takes `MAINTENANCE_POINTS_PER_RELEASE_BEHIND` points off.
    """
    if not entry:
        return _missing("No maintenance.json entry for this library in this run.")
    if "error" in entry:
        return _missing("The registry lookup failed for this library in this run.")
    days = entry["days_since_latest_release"]
    behind = entry.get("releases_behind") or 0
    span = MAINTENANCE_STALE_DAYS - MAINTENANCE_FRESH_DAYS
    age = 100 * (1 - min(1.0, max(0.0, (days - MAINTENANCE_FRESH_DAYS) / span)))
    why = (
        f"Latest release {entry['latest_version']} was {_count(days)} days before {entry.get('retrieved_at', '')[:10]}"
    )
    why += (
        f"; benchmarked version is {_count(behind)} release{'s' if behind != 1 else ''} behind."
        if behind
        else "; benchmarked version is the latest."
    )
    return _result(age - MAINTENANCE_POINTS_PER_RELEASE_BEHIND * behind, why)


def overall_score(scores: dict[str, dict]) -> float | None:
    """Weighted mean of the available category scores, with `CATEGORY_WEIGHTS`. None when no category has a score."""
    weighted = [(CATEGORY_WEIGHTS[c], scores[c]["score"]) for c in CATEGORIES if scores[c]["score"] is not None]
    total = sum(weight for weight, _ in weighted)
    return sum(weight * value for weight, value in weighted) / total if total else None


def score_library(adapter: str, results: dict, performance: dict[str, dict] | None = None) -> dict:
    """Return {category: {score, why, raise}} for one adapter, plus `overall` (internal)."""
    accuracy = results["accuracy"].get(adapter)
    completeness = {d: reports[adapter] for d, reports in results["completeness"].items() if adapter in reports}
    entries = results["maintenance"].get("libraries", {}) if results["maintenance"] else {}
    perf = (performance or performance_scores(results["perf"])).get(adapter) or _missing(
        "No performance report for this library in this run."
    )
    categories = {
        "accuracy": accuracy_score(accuracy),
        "completeness": completeness_score(accuracy, completeness),
        "robustness": robustness_score(results["robustness"].get(adapter)),
        "capability": capability_score(accuracy),
        "performance": perf,
        "maintenance": maintenance_score(entries.get(adapter)),
    }
    return {"categories": categories, "overall": overall_score(categories)}


def score_all(results: dict, adapters: list[str]) -> dict[str, dict]:
    performance = performance_scores(results["perf"])
    return {a: score_library(a, results, performance) for a in adapters}


def order_adapters(scores: dict[str, dict], libraries: dict | None = None) -> list[str]:
    """By group (`GROUP_ORDER`), then descending by overall score. A library with no score comes last in its group.

    Ties break alphabetically.
    """
    libraries = libraries or {}

    def key(adapter: str) -> tuple:
        overall = scores[adapter]["overall"]
        return (group_rank(libraries.get(adapter, {})), -(overall if overall is not None else -1.0), adapter)

    return sorted(scores, key=key)
