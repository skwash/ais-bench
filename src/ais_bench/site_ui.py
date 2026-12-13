"""Markup for the interactive parts of the site: score cards, popovers, filters, and grouped table headers.

The functions return HTML strings. `site_assets/site.js` adds the behavior (popovers, filters, theme). The text of a
popover is always in the page as visually hidden text, so a reader with no pointer and a reader with no script get it.
"""

from __future__ import annotations

from collections import Counter
from html import escape

from ais_bench import runs
from ais_bench.charts import FALLBACK_COLOR
from ais_bench.groups import GROUP_ORDER, group_of
from ais_bench.score import library_score

PAIR_TYPES = ("6", "8")


def known_behavior(accuracy: dict | None) -> str:
    """One sentence about the process crashes in an accuracy result. Empty when the result shows no crash."""
    if not accuracy:
        return ""
    lines = accuracy.get("crash_lines") or []
    pairs = {
        type_id: {pair: counts["crash"] for pair, counts in found.items() if counts.get("crash")}
        for type_id, found in (accuracy.get("binary_pairs") or {}).items()
    }
    pairs = {type_id: found for type_id, found in pairs.items() if found}
    by_type: Counter = Counter(str(line["message_type"]) for line in lines)
    if not lines:
        by_type = Counter({t: s["crashes"] for t, s in accuracy.get("types", {}).items() if s.get("crashes")})
    total = len(lines) or sum(by_type.values())
    if not total:
        return ""
    causes = []
    for type_id in sorted(pairs, key=int):
        for pair in sorted(pairs[type_id]):
            dac, fid = pair.split("/")
            causes.append(f"type {type_id}, DAC {dac}, FI {fid}")
    causes += [f"type {type_id}" for type_id in sorted(by_type, key=int) if type_id not in pairs]
    plural = "es" if total != 1 else ""
    text = f"{total} process crash{plural} during decode on {library_score.SYNTHETIC_DATASET}"
    if causes:
        text += ": " + "; ".join(causes)
    return text + ". A multipart message in progress at a crash is lost."


def tag_caveat(adapters: list[str], libraries: dict) -> str:
    """The one caveat line for the libraries whose input has the tag block stripped. Empty when none applies."""
    stripped = [a for a in adapters if runs.harness_strips_tags(libraries.get(a, {}))]
    if not stripped:
        return ""
    names = ", ".join(escape(a) for a in stripped)
    return (
        f'<p class="note tag-caveat">{escape(runs.TAG_CAVEAT)} Stripped: {names}. '
        '<a href="input.html">Input handling</a> has the details.</p>'
    )


def popover_source(parts: list[tuple[str, str]]) -> str:
    """Visually hidden text that holds the content of a popover. A part is (heading, text); the heading may be empty."""
    blocks = "".join(
        '<span class="d-block">'
        + (f"<strong>{escape(heading)}:</strong> " if heading else "")
        + f"{escape(text)}</span>"
        for heading, text in parts
        if text
    )
    return f'<span class="visually-hidden" data-popover-source>{blocks}</span>'


def score_popover_source(result: dict) -> str:
    parts = [("Why", result["why"])]
    if result["raise"]:
        parts.append(("To raise it", result["raise"]))
    return popover_source(parts)


def _score_text(score: float | None) -> str:
    return "n/a" if score is None else f"{score:.0f}"


def meter(score: float | None, color: str) -> str:
    return (
        f'<span class="meter" aria-hidden="true"><span style="width:{score or 0:.2f}%;background-color:{color}"></span>'
        "</span>"
    )


def category_row(category: str, result: dict, color: str) -> str:
    """One category of a card: label, meter, and number. The whole row is the popover trigger."""
    label = library_score.CATEGORY_LABELS[category]
    shown = _score_text(result["score"])
    return (
        f'<button type="button" class="cat-row" data-cat="{category}" data-popover '
        f'data-popover-title="{escape(label)}: {shown}"><span class="cat-label">{escape(label)}</span>'
        f'{meter(result["score"], color)}<span class="cat-score">{shown}</span>{score_popover_source(result)}</button>'
    )


def group_tag(meta: dict) -> str:
    group = group_of(meta)
    return f' <span class="badge border text-body-secondary fw-normal">{escape(group)}</span>' if group else ""


def library_card(adapter: str, entry: dict, meta: dict, label_html: str, known: str) -> str:
    color = meta.get("color", FALLBACK_COLOR)
    notes = []
    if runs.harness_strips_tags(meta):
        notes.append(("input-note", "Input", "the harness strips tag blocks, because the library does not read them."))
    if known:
        notes.append(("known-behavior", "Known behavior", known))
    behavior = "".join(
        f'<p class="small mb-2 card-note {css}"><strong>{head}:</strong> {escape(text)}</p>'
        for css, head, text in notes
    )
    rows = "".join(category_row(c, entry["categories"][c], color) for c in library_score.CATEGORIES)
    return (
        f'<div class="col" data-lib="{escape(adapter)}"><div class="card h-100">'
        '<div class="card-header d-flex align-items-center gap-2 flex-wrap">'
        f'<span class="swatch" style="background:{color}"></span><h4 class="h6 mb-0">{label_html}</h4>'
        f"{group_tag(meta)}</div>"
        f'<div class="card-body p-2">{behavior}{rows}</div></div></div>'
    )


def matrix_table(
    sections: list[tuple[str, list[tuple[str, str, dict, dict]]]],
) -> str:
    """Rows are libraries and columns are categories. A section is (group, [(adapter, label html, entry, meta)])."""
    head = "".join(
        f'<th scope="col" data-cat="{c}">{library_score.CATEGORY_LABELS[c]}</th>' for c in library_score.CATEGORIES
    )
    bodies = []
    for group, members in sections:
        rows = []
        for adapter, label_html, entry, meta in members:
            color = meta.get("color", FALLBACK_COLOR)
            cells = ""
            for category in library_score.CATEGORIES:
                result = entry["categories"][category]
                label = library_score.CATEGORY_LABELS[category]
                shown = _score_text(result["score"])
                cells += (
                    f'<td data-cat="{category}"><button type="button" class="cat-row matrix-cell" data-popover '
                    f'data-popover-title="{escape(label)}: {shown}"><span class="cat-score">{shown}</span>'
                    f"{meter(result['score'], color)}{score_popover_source(result)}</button></td>"
                )
            rows.append(
                f'<tr data-lib="{escape(adapter)}"><th scope="row">'
                f'<span class="swatch" style="background:{color}"></span> {label_html}</th>{cells}</tr>'
            )
        heading = (
            f'<tr class="group-row"><th scope="rowgroup" colspan="{len(library_score.CATEGORIES) + 1}" '
            f"data-span-visible>{escape(group)}</th></tr>"
            if group
            else ""
        )
        bodies.append(f"<tbody data-lib-section>{heading}{''.join(rows)}</tbody>")
    return (
        '<div class="table-responsive" data-view-panel="matrix">'
        '<table class="table table-sm align-middle matrix table-sticky-first">'
        f'<thead><tr><th scope="col">Library</th>{head}</tr></thead>{"".join(bodies)}</table></div>'
    )


def _toggle(attribute: str, value: str, text: str, extra: str = "") -> str:
    return (
        f'<button type="button" class="btn btn-sm btn-outline-secondary" {attribute}="{escape(value)}" '
        f'aria-pressed="false"{extra}>{text}</button>'
    )


def library_filter_row(adapters: list[str], libraries: dict) -> str:
    groups = [g for g in GROUP_ORDER if any(group_of(libraries.get(a, {})) == g for a in adapters)]
    quick = "".join(_toggle("data-filter-group", g, escape(g)) for g in groups)
    toggles = "".join(
        _toggle(
            "data-filter-lib",
            a,
            f'<span class="swatch" style="background:{libraries.get(a, {}).get("color", FALLBACK_COLOR)}"></span> '
            f"{escape(a)}",
            f' data-group="{escape(group_of(libraries.get(a, {})))}"',
        )
        for a in adapters
    )
    return (
        '<div class="filter-row filter-row-scroll" role="group" aria-label="Libraries">'
        '<span class="filter-title">Libraries</span>'
        f'{_toggle("data-filter-all", "libs", "All")}{quick}<span class="vr"></span>{toggles}</div>'
    )


def category_filter_row(trailing: str = "") -> str:
    toggles = "".join(
        _toggle("data-filter-cat", c, escape(library_score.CATEGORY_LABELS[c])) for c in library_score.CATEGORIES
    )
    return (
        '<div class="filter-row" role="group" aria-label="Score categories">'
        '<span class="filter-title">Categories</span>'
        f'{_toggle("data-filter-all", "cats", "All")}<span class="vr"></span>{toggles}{trailing}</div>'
    )


def view_group() -> str:
    return (
        '<span class="filter-view" role="group" aria-label="View"><span class="filter-title">View</span>'
        f"{_toggle('data-view-choice', 'cards', 'Cards')}{_toggle('data-view-choice', 'matrix', 'Matrix')}</span>"
    )


def filter_bar(adapters: list[str], libraries: dict, categories: bool = False) -> str:
    """The filter bar. The Overview adds category and view controls. The state lives in the URL hash."""
    status = '<span class="filter-status small" role="status" aria-live="polite" data-filter-status></span>'
    if categories:
        extra = category_filter_row(view_group() + status)
        status = ""
    else:
        extra = ""
    return (
        '<div class="filter-bar" data-filter-bar role="region" aria-label="Filters">'
        f"{library_filter_row(adapters, libraries)}{extra}{status}</div>"
    )


def group_header_row(adapters: list[str], libraries: dict, lead_columns: int = 1) -> str:
    """A header row with one cell for each group, spanning the library columns of that group. Empty without groups."""
    groups = [group_of(libraries.get(a, {})) for a in adapters]
    if not any(groups):
        return ""
    cells = []
    for group in dict.fromkeys(groups):
        count = groups.count(group)
        cells.append(
            f'<th scope="colgroup" colspan="{count}" class="group-head" data-group-head="{escape(group)}">'
            f"{escape(group)}</th>"
        )
    return "<tr>" + '<td class="group-head-lead"></td>' * lead_columns + "".join(cells) + "</tr>"


def library_columns_table(
    lead_header: str,
    adapters: list[str],
    libraries: dict,
    labels: dict[str, str],
    rows: list[tuple[str, list[str]]],
    table_id: str = "",
) -> str:
    """A table with one column for each library under group headings. A row is (first cell html, cells by library)."""
    head = "".join(f'<th scope="col" data-lib="{escape(a)}">{labels[a]}</th>' for a in adapters)
    body = "".join(
        f'<tr><th scope="row">{lead}</th>'
        + "".join(f'<td data-lib="{escape(a)}">{cell}</td>' for a, cell in zip(adapters, cells, strict=True))
        + "</tr>"
        for lead, cells in rows
    )
    anchor = f' id="{table_id}"' if table_id else ""
    return (
        f'<div class="table-responsive"{anchor}><table class="table table-sm table-hover align-middle '
        'table-sticky-first table-library-columns">'
        f'<thead>{group_header_row(adapters, libraries)}<tr><th scope="col">{escape(lead_header)}</th>{head}</tr>'
        f"</thead><tbody>{body}</tbody></table></div>"
    )


BADGE_VARIANTS = {"full": "success", "partial": "warning", "none": "danger"}


def tag_badge(css: str, text: str, detail: str = "") -> str:
    """A badge with a short tag. A detail moves to a popover and stays in the page as hidden text."""
    classes = f"badge text-bg-{BADGE_VARIANTS[css]}"
    if not detail:
        return f'<span class="{classes}">{escape(text)}</span>'
    return (
        f'<button type="button" class="{classes} border-0 cat-tag" data-popover '
        f'data-popover-title="{escape(text)}">{escape(text)}{popover_source([("", detail)])}</button>'
    )


THEME_STORAGE_KEY = "ais-bench-theme"
THEME_CHOICES = (("light", "Light"), ("dark", "Dark"), ("system", "System"))
# Runs in the head, before the first paint. A blocked storage (a file:// page in some browsers) means System.
THEME_HEAD_SCRIPT = (
    "(function(){var c='system';"
    f"try{{c=localStorage.getItem('{THEME_STORAGE_KEY}')||'system'}}catch(e){{}}"
    "if(c!=='light'&&c!=='dark')c='system';"
    "var d=document.documentElement;d.dataset.themeChoice=c;"
    "d.dataset.bsTheme=c==='system'?(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'):c})()"
)

_ICON_ATTRIBUTES = (
    'width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"'
)
THEME_ICONS = {
    "light": (
        f'<svg {_ICON_ATTRIBUTES}><circle cx="8" cy="8" r="3"/>'
        '<path d="M8 1v2M8 13v2M1 8h2M13 8h2M3 3l1.4 1.4M11.6 11.6L13 13M3 13l1.4-1.4M11.6 4.4L13 3"/></svg>'
    ),
    "dark": f'<svg {_ICON_ATTRIBUTES}><path d="M13.5 9.5A6 6 0 0 1 6.5 2.5a6 6 0 1 0 7 7z"/></svg>',
    "system": (
        f'<svg {_ICON_ATTRIBUTES}><circle cx="8" cy="8" r="6.5"/>'
        '<path d="M8 1.5a6.5 6.5 0 0 0 0 13z" fill="currentColor"/></svg>'
    ),
}


def _theme_item(choice: str, label: str) -> str:
    return (
        f'<li><button type="button" class="dropdown-item d-flex align-items-center gap-2" data-theme-choice="{choice}" '
        f'aria-pressed="false">{THEME_ICONS[choice]}<span>{label}</span></button></li>'
    )


THEME_TOGGLE = (
    '<div class="dropdown ms-auto ms-lg-2 me-2 me-lg-0 order-lg-last" data-theme-toggle>'
    '<button type="button" class="btn btn-sm btn-outline-secondary dropdown-toggle d-flex align-items-center gap-2" '
    'data-bs-toggle="dropdown" aria-expanded="false" aria-label="Color theme: System" data-theme-button>'
    + "".join(f'<span data-theme-icon="{choice}" hidden>{THEME_ICONS[choice]}</span>' for choice, _ in THEME_CHOICES)
    + '<span class="d-none d-sm-inline" data-theme-label>System</span></button>'
    '<ul class="dropdown-menu dropdown-menu-end">'
    + "".join(_theme_item(choice, label) for choice, label in THEME_CHOICES)
    + "</ul></div>"
)
