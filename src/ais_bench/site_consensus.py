"""The Accuracy page section for datasets that have no golden file, rendered from the consensus result files.

The section holds counts only. See "Consensus reference" in `docs/design.md`.
"""

from __future__ import annotations

from html import escape

from ais_bench.score.consensus import OPEN_VISIBILITIES

SECTION_TITLE = "Accuracy on datasets without a golden file"
VALIDATION_ROWS = 6


def _count(value) -> str:
    return "fewer than 10" if value is None else f"{value:,}"


def _share(part: int, whole: int) -> str:
    return f"{part / whole:.2%}" if whole else ""


def _caveat(validation: dict | None, method: dict) -> str:
    need, allow = method["min_families"], method["max_dissent"]
    text = (
        "<p>These datasets have no golden file, so nobody knows the true value of each field. "
        "The site builds a <b>consensus reference</b> instead. A neutral reader finds the messages. "
        "Independent decoder families decode each message. "
        f"A field value enters the reference only when at least {need} families return that value "
        f"and at most {allow} family returns another value. "
        "Libraries that share one decoder (a Python binding and a compiled harness of the same library, or the "
        "variants of one JavaScript library) count as one family and cast one vote. "
        "Each library is scored against the reference that the other families make, so a library never scores "
        "against its own vote.</p>"
        "<p><b>We have high confidence in this reference. We cannot prove it.</b> "
        "The ground truth of a real dataset is not known. The reference is wrong where all agreeing families make "
        "the same mistake, for example when they read the standard in the same wrong way. "
        "A value that every library gets wrong looks correct here. "
        "This is a known limitation. The reference holds only the fields where independent decoders agree, "
        "so we expect the share of wrong values in it to be small.</p>"
    )
    if validation:
        fields = validation["fields"]
        text += (
            "<p>We tested the method on the synthetic dataset, where the true golden file exists. "
            f"The same procedure gave a reference with {fields['in_consensus']:,} field values. "
            f"{fields['agreement']:.2%} of them equal the true value, and the reference covers "
            f"{fields['coverage']:.2%} of the true fields. "
            "The table below lists the fields where the reference is wrong.</p>"
        )
    return text


def _validation_table(validation: dict) -> str:
    from ais_bench.site import _table

    rows = [
        [
            f"type {entry['message_type']}",
            escape(entry["field"]),
            f"{entry['compared']:,}",
            f"{entry['wrong']:,}",
            _share(entry["wrong"], entry["compared"]),
        ]
        for entry in validation["wrong_fields"][:VALIDATION_ROWS]
    ]
    if not rows:
        return "<p>On the synthetic dataset, the reference has no wrong value.</p>"
    omitted = len(validation["wrong_fields"]) - len(rows)
    note = f'<p class="note">{omitted} more fields have a wrong value.</p>' if omitted > 0 else ""
    return _table(["Message type", "Field", "Compared", "Wrong in reference", "Share"], rows, numeric=True) + note


def _reference_summary(aggregate: dict) -> str:
    messages, tiers = aggregate["messages"], aggregate["field_values"]
    total = sum(tiers.values())
    return (
        f"<p>Reference: {_count(messages['in_consensus'])} of {_count(messages['reference'])} messages hold at least "
        f"one field with agreement. Field values: {_count(tiers['unanimous'])} unanimous, "
        f"{_count(tiers['majority'])} majority with dissent, {_count(tiers['split'])} split, "
        f"{_count(tiers['insufficient'])} with too few voters. "
        f"Only the unanimous and majority values are in the reference ({total:,} values were voted).</p>"
    )


def _run_row(run: str, report: dict, label: str) -> list[str]:
    totals = report["totals"]
    correct, wrong = totals.get("field_correct", 0), totals.get("field_wrong", 0)
    absent, sentinel = totals.get("field_absent", 0), totals.get("field_sentinel", 0)
    scored = correct + wrong + absent + sentinel
    return [
        label,
        escape(report["family"]),
        _count(totals.get("golden", 0)),
        _share(totals.get("decoded") or 0, totals.get("golden") or 0),
        _count(scored),
        _count(correct),
        _count(wrong),
        _count(sentinel),
        _count(absent),
        _share(correct, scored),
    ]


def consensus_section(results: dict, adapters: list[str], label) -> str:
    """Return the section for the Accuracy page, or an empty string when the run has no consensus result."""
    from ais_bench.site import _h2, _h3, _slug, _table

    aggregates = results.get("consensus", {})
    scored = results.get("consensus_accuracy", {})
    validated = next((a["validation"] for a in aggregates.values() if "validation" in a), None)
    datasets = sorted(d for d in aggregates if scored.get(d) and "validation" not in aggregates[d])
    if not datasets:
        return ""
    method = aggregates[datasets[0]]["method"]
    out = [_h2(SECTION_TITLE, "consensus-accuracy"), _caveat(validated, method)]
    if validated:
        out.append(_validation_table(validated))
    for dataset in datasets:
        aggregate = aggregates[dataset]
        if aggregate["visibility"] not in OPEN_VISIBILITIES:
            out.append(_h3(f"{dataset} (private)", f"consensus-{_slug(dataset)}"))
        else:
            out.append(_h3(dataset, f"consensus-{_slug(dataset)}"))
        out.append(_reference_summary(aggregate))
        rows = [_run_row(run, scored[dataset][run], label(run)) for run in adapters if run in scored[dataset]]
        out.append(
            _table(
                [
                    "Library",
                    "Decoder family",
                    "Messages",
                    "Coverage",
                    "Fields scored",
                    "Correct",
                    "Wrong",
                    "Raw not-available code",
                    "Absent",
                    "Correct share",
                ],
                rows,
                numeric=True,
            )
        )
    out.append(
        "<p>A wrong value here means that the library disagrees with the families that vote on the field. "
        "It does not prove that the library is wrong. The score measures agreement with the other decoders. "
        'A "raw not-available code" is a library that returns the code of the standard (for example 511 for '
        "course) where the others return no value. The vote reads the code and no value as the same, and the score "
        "counts the code apart from a wrong value. "
        "Coverage is the share of the Messages column that the library decodes. The correct share counts decoded "
        "messages only. "
        "The message counts differ between families, because each library is scored against the reference "
        "without its own family. A library is not scored on fields where the other families do not agree. "
        "The site shows counts only.</p>"
    )
    return "".join(out)
