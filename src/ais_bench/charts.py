"""Chart data for the site. Observable Plot draws the charts in the browser (`site_assets/site.js`).

Python writes the chart markup and a JSON spec for each chart. The page embeds the specs as inline JSON.
Colors that name a library come from `libraries/<adapter>.toml`. Colors that name an outcome are fixed here.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from html import escape

FALLBACK_COLOR = "#767680"
NEUTRAL_COLOR = {"light": "#6b6b72", "dark": "#6b6b72"}

# The categorical palette of the dataviz skill, in its validated order (adjacent slots pass the color checks).
CATEGORICAL = {
    "light": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"],
    "dark": ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef"],
}
OUTCOME_SLOTS = {
    "ok": 0,
    "correct": 0,
    "decoded": 0,
    "false_accept": 1,
    "sentinel": 1,
    "error": 1,
    "lost": 2,
    "absent": 2,
    "dropped": 2,
    "wrong_content": 3,
    "wrong": 3,
    "wrong_type": 3,
    "internal_error": 4,
    "adapter_error": 4,
    "crash": 5,
    "hang": 6,
}


def outcome_color(name: str, mode: str) -> str:
    """The color of an outcome in `light` or `dark` mode. An outcome with no slot, such as unsupported, is gray."""
    slot = OUTCOME_SLOTS.get(name)
    return NEUTRAL_COLOR[mode] if slot is None else CATEGORICAL[mode][slot]


def _label(name: str) -> str:
    return name.replace("_", " ")


class ChartSet:
    """The charts of one page. `json()` returns the specs for the inline JSON block of the page."""

    def __init__(self) -> None:
        self.specs: dict[str, dict] = {}

    def __bool__(self) -> bool:
        return bool(self.specs)

    def json(self) -> str:
        # `<` is escaped so that no text in the data can close the script element.
        return json.dumps({"charts": self.specs}, separators=(",", ":")).replace("<", "\\u003c")

    def bar(
        self,
        chart_id: str,
        title: str,
        unit: str,
        rows: Sequence[tuple[str, float, str, str]],
        table_id: str,
    ) -> str:
        """Horizontal bars on a linear axis from zero. A row is (label, value, color, tip text)."""
        self.specs[chart_id] = {
            "kind": "bar",
            "unit": unit,
            "rows": [{"label": label, "value": value, "color": color, "tip": tip} for label, value, color, tip in rows],
        }
        values = "; ".join(f"{label} {value:,.0f}" for label, value, _, _ in rows)
        summary = f"{title} ({unit}), one bar for each library. {values}."
        return (
            f'<figure class="chart-figure"><h3 id="{chart_id}" class="h6">'
            f"{escape(title)} ({escape(unit)})</h3>"
            f'<div class="chart" data-chart="{chart_id}" role="img" aria-label="{escape(summary)}"></div>'
            f'<p class="note mb-0">The <a href="#{table_id}">results table</a> lists these values.</p></figure>'
        )

    def stack(self, chart_id: str, title: str, rows: Sequence[tuple[str, Sequence[tuple[str, float]]]]) -> str:
        """Bars of equal length that split into outcomes. A row is (label, [(outcome, count)])."""
        names = [
            n
            for n in dict.fromkeys(name for _, parts in rows for name, _ in parts)
            if any(count for _, parts in rows for name, count in parts if name == n)
        ]
        self.specs[chart_id] = {
            "kind": "stack",
            "names": [{"name": n, "text": _label(n)} for n in names],
            "colors": {mode: {n: outcome_color(n, mode) for n in names} for mode in ("light", "dark")},
            "rows": [
                {"label": label, "parts": [{"name": n, "count": count} for n, count in parts if count]}
                for label, parts in rows
            ],
        }
        counts = {label: {n: count for n, count in parts} for label, parts in rows}
        head = "".join(f'<th scope="col">{escape(_label(n))}</th>' for n in names)
        body = "".join(
            f'<tr><th scope="row">{escape(label)}</th>'
            + "".join(f"<td>{counts[label].get(n, 0):,}</td>" for n in names)
            + "</tr>"
            for label, _ in rows
        )
        summary = f"{title}, one bar for each library, split by outcome. The table view has the counts."
        return (
            f'<figure class="chart-figure"><h3 id="{chart_id}" class="h6">{escape(title)}</h3>'
            f'<div class="chart-legend" data-legend="{chart_id}"></div>'
            f'<div class="chart" data-chart="{chart_id}" role="img" aria-label="{escape(summary)}"></div>'
            f'<details class="mt-2"><summary>Table view</summary><div class="table-responsive">'
            f'<table class="table table-sm table-hover align-middle table-num">'
            f'<thead><tr><th scope="col">Library</th>{head}'
            f"</tr></thead><tbody>{body}</tbody></table></div></details></figure>"
        )
