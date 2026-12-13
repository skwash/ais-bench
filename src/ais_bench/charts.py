"""Charts for the site, drawn with the EVA-UI meter component (`eu-mtr`). They need no scripts.

Colors that name a library come from `libraries/<adapter>.toml`. Colors that name an outcome are fixed here.
"""

from __future__ import annotations

from collections.abc import Sequence
from html import escape

FALLBACK_COLOR = "#9f9fa9"

OUTCOME_COLORS = {
    "ok": "#5ee39b",
    "correct": "#5ee39b",
    "decoded": "#5ee39b",
    "error": "#e31c18",
    "dropped": "#f08724",
    "sentinel": "#f08724",
    "unsupported": "#6b6b72",
    "absent": "#6b6b72",
    "lost": "#f08724",
    "wrong": "#e31c18",
    "false_accept": "#e31c18",
    "wrong_content": "#e24d8b",
    "crash": "#ffffff",
    "hang": "#ffffff",
    "internal_error": "#b58cff",
    "adapter_error": "#b58cff",
}


def bar_chart(title: str, unit: str, rows: Sequence[tuple[str, float, str, str]], chart_id: str = "") -> str:
    """Meters that start at zero and share one scale. A row is (label, value, color, value text)."""
    top = max(value for _, value, _, _ in rows) or 1.0
    meters = []
    for label, value, color, shown in rows:
        percent = value / top * 100
        meters.append(
            f'<div class="eu-progress eu-mtr" role="meter" aria-label="{escape(label)}" aria-valuemin="0" '
            f'aria-valuemax="{top:.0f}" aria-valuenow="{value:.0f}" style="--mtr-c:{color}" '
            f'title="{escape(label)}: {escape(shown)} {escape(unit)}">'
            f'<div class="eu-prog-head"><span class="eu-field-label">{escape(label)}</span>'
            f'<span class="eu-ctrl-val eu-mtr-val">{escape(shown)}</span></div>'
            f'<div class="eu-mtr-rail"><div class="eu-prog-track"><div class="eu-prog-fill eu-mtr-fill" '
            f'style="width:{percent:.2f}%"></div></div></div></div>'
        )
    anchor = f' id="{chart_id}"' if chart_id else ""
    caption = f"{escape(title)} ({escape(unit)})"
    return f'<figure class="chart"{anchor}><figcaption>{caption}</figcaption>{"".join(meters)}</figure>'


def stacked_chart(title: str, rows: Sequence[tuple[str, Sequence[tuple[str, float]]]]) -> str:
    """Bars of equal length. A row is (label, [(outcome, count)]). A 2px gap separates the segments."""
    names = [n for n in OUTCOME_COLORS if any(n == name and count for _, parts in rows for name, count in parts)]
    names += sorted({n for _, parts in rows for n, c in parts if c and n not in OUTCOME_COLORS})
    meters = []
    for label, parts in rows:
        total = sum(count for _, count in parts) or 1
        segments = "".join(
            f'<span class="stack-segment" style="width:{count / total * 100:.3f}%;background:'
            f'{OUTCOME_COLORS.get(name, FALLBACK_COLOR)}" title="{escape(label)}: {escape(name)} '
            f'{count:,} of {total:,} ({count / total:.2%})"></span>'
            for name, count in parts
            if count
        )
        meters.append(
            f'<div class="eu-progress eu-mtr"><div class="eu-prog-head"><span class="eu-field-label">{escape(label)}'
            f'</span><span class="eu-ctrl-val eu-mtr-val">{total:,}</span></div><div class="eu-mtr-rail">'
            f'<div class="eu-prog-track stack">{segments}</div></div></div>'
        )
    legend = "".join(
        f'<span class="legend-item"><i style="background:{OUTCOME_COLORS.get(name, FALLBACK_COLOR)}"></i>'
        f"{escape(name.replace('_', ' '))}</span>"
        for name in names
    )
    return (
        f'<figure class="chart"><figcaption>{escape(title)}</figcaption>{"".join(meters)}'
        f'<div class="legend">{legend}</div></figure>'
    )


def score_meter(label: str, score: float | None, color: str) -> str:
    """One meter on a fixed 0 to 100 scale. A score of None shows n/a with an empty rail."""
    shown = "n/a" if score is None else f"{score:.0f}"
    now = "" if score is None else f' aria-valuenow="{score:.0f}"'
    percent = 0.0 if score is None else score
    return (
        f'<div class="eu-progress eu-mtr" role="meter" aria-label="{escape(label)}" aria-valuemin="0" '
        f'aria-valuemax="100"{now} style="--mtr-c:{color}" title="{escape(label)}: {shown}">'
        f'<div class="eu-prog-head"><span class="eu-field-label">{escape(label)}</span>'
        f'<span class="eu-ctrl-val eu-mtr-val">{shown}</span></div>'
        f'<div class="eu-mtr-rail"><div class="eu-prog-track"><div class="eu-prog-fill eu-mtr-fill" '
        f'style="width:{percent:.2f}%"></div></div></div></div>'
    )
