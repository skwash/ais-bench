"""The Input handling page: how each library reads tag blocks and checksums, and what the input costs in speed.

The page reads three kinds of data:

- the run matrix keys of `libraries/<library>.toml` (see `ais_bench/runs.py`),
- the optional `[input_handling]` table of the same file (documented behavior and sources), and
- the extra performance files of the run (`<library>.perf.<dataset>.<tags>-<checksum>.json`).

A table that is missing leaves an n/a cell. The page adds no number of its own.
"""

from __future__ import annotations

from html import escape

from ais_bench import runs, site, site_ui
from ais_bench.charts import FALLBACK_COLOR, ChartSet
from ais_bench.runs import Configuration

NOT_AVAILABLE = '<span class="note">n/a</span>'
OMITTED = '<span class="text-body-secondary" title="This configuration does not exist for the library.">&ndash;</span>'
CHECKSUM_MUTATIONS = ("bad_checksum", "missing_checksum", "lowercase_checksum", "tag_block_bad_checksum")
INVALID_DATA_CELL_LIMIT = 70

# Columns of the performance table. Each one names the tags value and the effective checksum behavior.
IMPACT_COLUMNS = (
    ("Tags as-is", runs.AS_IS, None),
    ("Tags stripped", runs.STRIPPED, None),
    ("Checksum enforced", None, runs.ENFORCE),
    ("Checksum ignored", None, runs.IGNORE),
)

INTRO = (
    "<p>Two input choices change what a library sees. <b>Tags</b>: the line keeps its NMEA tag block (as-is), or the "
    "harness removes the tag block first (stripped). <b>Checksum</b>: the library default, or a mode that the harness "
    "sets when the library has an option.</p>"
    "<p>Each library has one headline run. It gives the accuracy, completeness, and robustness results, and the "
    "performance charts. A library that reads tag blocks runs as-is. A library that does not read them runs "
    "stripped. Every headline run uses the checksum default of the library. The other configurations of a library "
    "give performance results only. They are in the tables below.</p>"
)

WHY_STRIPPING = (
    "<p>A tag block is a prefix of an AIS line, between two backslashes. It holds a source name or a time stamp.</p>"
    "<p>Some libraries do not read tag blocks. Such a library returns an error for each line that has a tag block. "
    "A feed in which many lines have tag blocks then makes the library look much worse than it is on clean "
    "lines.</p>"
    "<p>For these libraries, the harness removes the tag block before it calls the library. The harness does this "
    "once, before any timer starts, so the timing does not include the stripping. The rule is the same for all "
    "harnesses: a line that starts with a backslash loses everything up to the next backslash.</p>"
    "<p>A library that reads tag blocks runs on the line as it is. Its stripped run shows what the tag block "
    "costs.</p>"
    "<p>The headline results use the default checksum behavior of each library. A user who does not change "
    "the options gets this behavior. The checksum modes are separate performance results on this page.</p>"
)


def _meta(libraries: dict, adapter: str) -> dict:
    return libraries.get(adapter, {})


def _handling(libraries: dict, adapter: str) -> dict:
    return _meta(libraries, adapter).get("input_handling", {})


def _text(value: object) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)


def _popover_cell(label: str, title: str, parts: list[tuple[str, str]]) -> str:
    """A short label. The detail is a popover that also stays in the page as hidden text."""
    parts = [(heading, text) for heading, text in parts if text]
    if not parts:
        return escape(label)
    return (
        f'<button type="button" class="btn btn-link p-0 border-0 align-baseline tip text-start" data-popover '
        f'data-popover-title="{escape(title)}">{escape(label)}{site_ui.popover_source(parts)}</button>'
    )


def _value_cell(handling: dict, key: str, note_key: str, title: str, label: str = "") -> str:
    value = handling.get(key)
    if value in (None, ""):
        return NOT_AVAILABLE
    return _popover_cell(label or _text(value), title, [("", str(handling.get(note_key, "")))])


def _first_sentence(text: str) -> str:
    cut = text.find(". ")
    sentence = text if cut == -1 else text[: cut + 1]
    return sentence if len(sentence) <= INVALID_DATA_CELL_LIMIT else sentence[: INVALID_DATA_CELL_LIMIT - 1] + "…"


def headline_cell(meta: dict) -> str:
    configuration = runs.headline(meta)
    tags = "tags as-is" if configuration.tags == runs.AS_IS else "tags stripped by the harness"
    checksum = "checksum " + ("enforced" if runs.default_checksum(meta) == runs.ENFORCE else "ignored") + " by default"
    return f"{escape(tags)}<br>{escape(checksum)}"


def _checksum_option_cell(meta: dict, handling: dict) -> str:
    configurable = handling.get("checksum_configurable")
    if configurable is None:
        configurable = runs.checksum_configurable(meta)
    option = handling.get("checksum_option", "")
    label = "yes" if configurable else "no"
    detail = [("Option", str(option)), ("", str(handling.get("checksum_note", "")))]
    return _popover_cell(label, "Checksum option", detail) if (option or handling.get("checksum_note")) else label


def _matrix(libraries: dict, adapters: list[str], labels: dict[str, str]) -> str:
    def row(title: str, build) -> tuple[str, list[str]]:
        return escape(title), [build(a) for a in adapters]

    rows = [
        row("Headline run", lambda a: headline_cell(_meta(libraries, a))),
        row(
            "Tag blocks",
            lambda a: _value_cell(_handling(libraries, a), "tag_blocks", "tag_blocks_note", "Tag blocks"),
        ),
        row(
            "Checksum by default",
            lambda a: _value_cell(_handling(libraries, a), "checksum_default", "checksum_note", "Checksum by default"),
        ),
        row(
            "Checksum option",
            lambda a: _checksum_option_cell(_meta(libraries, a), _handling(libraries, a)),
        ),
        row("Invalid data", lambda a: _invalid_data_cell(_handling(libraries, a))),
        row(
            "Repair and tolerance",
            lambda a: _value_cell(_handling(libraries, a), "repair", "repair_note", "Repair and tolerance"),
        ),
    ]
    return site_ui.library_columns_table("Aspect", adapters, libraries, labels, rows)


def _invalid_data_cell(handling: dict) -> str:
    text = handling.get("invalid_data", "")
    if not text:
        return NOT_AVAILABLE
    return _popover_cell(_first_sentence(text), "Invalid data", [("", text)])


def _sources(libraries: dict, adapters: list[str]) -> str:
    items = []
    for adapter in adapters:
        sources = _handling(libraries, adapter).get("sources", [])
        if not sources:
            continue
        links = "".join(
            f'<li><a href="{escape(s)}" rel="noopener">{escape(s)}</a></li>'
            if s.startswith("https://")
            else f"<li>{escape(s)}</li>"
            for s in sources
        )
        items.append(f'<li data-lib="{escape(adapter)}"><b>{escape(adapter)}</b><ul>{links}</ul></li>')
    if not items:
        return ""
    return f'<details><summary>Sources of the table</summary><ul class="mt-2">{"".join(items)}</ul></details>'


def _report(results: dict, libraries: dict, dataset: str, adapter: str, configuration: Configuration) -> dict | None:
    meta = _meta(libraries, adapter)
    if configuration == runs.headline(meta):
        return results["perf"].get(dataset, {}).get(adapter)
    return results["perf_extra"].get(dataset, {}).get(adapter, {}).get(configuration)


def impact_configuration(meta: dict, tags: str | None, checksum: str | None) -> Configuration | None:
    """The run of a library for one column of the performance table, or None when the library has no such run."""
    headline = runs.headline(meta)
    if tags:
        if tags == runs.AS_IS and not runs.tags_supported(meta):
            return None
        return Configuration(tags, runs.DEFAULT)
    if not runs.checksum_configurable(meta):
        return None
    mode = runs.DEFAULT if runs.default_checksum(meta) == checksum else checksum
    return Configuration(headline.tags, mode)


def _rate(report: dict, mode: str) -> float:
    return report[mode]["messages_per_second"]["median"]


def _impact_cell(report: dict | None, base: dict | None, mode: str, is_headline: bool) -> str:
    if report is None:
        return OMITTED
    value = f"{_rate(report, mode):,.0f}"
    if is_headline:
        return f'<strong title="Headline run">{value}</strong>'
    if base and _rate(base, mode):
        change = (_rate(report, mode) / _rate(base, mode) - 1) * 100
        return f'{value} <small class="text-body-secondary">{change:+.0f}%</small>'
    return value


def _impact_table(results: dict, libraries: dict, dataset: str, adapters: list[str], table_id: str) -> str:
    head_top = '<th scope="col" rowspan="2">Library</th>' + "".join(
        f'<th scope="colgroup" colspan="2" class="text-center">{escape(name)}</th>' for name, _, _ in IMPACT_COLUMNS
    )
    head_bottom = "".join('<th scope="col">Parse</th><th scope="col">Extract</th>' for _ in IMPACT_COLUMNS)
    body = []
    for adapter in adapters:
        meta = _meta(libraries, adapter)
        base = results["perf"].get(dataset, {}).get(adapter)
        if base is None and not any(results["perf_extra"].get(dataset, {}).get(adapter, {})):
            continue
        cells = []
        for _, tags, checksum in IMPACT_COLUMNS:
            configuration = impact_configuration(meta, tags, checksum)
            report = _report(results, libraries, dataset, adapter, configuration) if configuration else None
            headline = configuration is not None and runs.is_headline(meta, configuration)
            for mode in ("parse", "extract"):
                cells.append(f"<td>{_impact_cell(report, base, mode, headline)}</td>")
        label = site._label(adapter, results)
        body.append(
            f'<tr data-lib="{escape(adapter)}"><th scope="row">{label}{site_ui.group_tag(meta)}</th>'
            + "".join(cells)
            + "</tr>"
        )
    if not body:
        return ""
    return (
        f'<div class="table-responsive" id="{table_id}"><table class="table table-sm table-hover align-middle '
        'table-num table-sticky-first table-impact">'
        f"<thead><tr>{head_top}</tr><tr>{head_bottom}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"
    )


def _impact_chart(
    results: dict, libraries: dict, dataset: str, adapters: list[str], charts: ChartSet, base: str, table_id: str
) -> str:
    rows = []
    for adapter in adapters:
        meta = _meta(libraries, adapter)
        seen: set[Configuration] = set()
        for _, tags, checksum in IMPACT_COLUMNS:
            configuration = impact_configuration(meta, tags, checksum)
            if configuration is None or configuration in seen:
                continue
            seen.add(configuration)
            report = _report(results, libraries, dataset, adapter, configuration)
            if report is None:
                continue
            name = f"{adapter} ({configuration.tags}, checksum {configuration.checksum})"
            value = _rate(report, "parse")
            rows.append((name, value, meta.get("color", FALLBACK_COLOR), f"{name}\nparse: {value:,.0f} messages/s"))
    if len(rows) < 2:
        return ""
    return charts.bar(f"{base}-chart", "Parse throughput by input configuration", "messages/s", rows, table_id)


def _performance_impact(results: dict, libraries: dict, adapters: list[str], charts: ChartSet) -> str:
    out = []
    for dataset in sorted(results["perf"]):
        base = f"input-{site._slug(dataset)}"
        table = _impact_table(results, libraries, dataset, adapters, f"{base}-table")
        if not table:
            continue
        chart = _impact_chart(results, libraries, dataset, adapters, charts, base, f"{base}-table")
        out.append(site._h3(dataset, base) + chart + table)
    if not out:
        return '<p class="note">Not in this run: no performance results.</p>'
    return (
        "<p>Throughput in messages per second (median), parse and extract, for each configuration of each library. "
        "A bold value is the headline run. The percent change next to another value compares it with the headline "
        "run of the same library. A dash means that the configuration does not exist for the library. The checksum "
        "columns use the tags of the headline run.</p>" + "".join(out)
    )


def _decoded_as_is(results: dict, libraries: dict, adapters: list[str]) -> str:
    """Decoded counts of the libraries that do not read tag blocks, on the line as it is and stripped."""
    rows = []
    for adapter in adapters:
        meta = _meta(libraries, adapter)
        if runs.tags_supported(meta):
            continue
        for dataset in sorted(results["perf"]):
            as_is = results["perf_extra"].get(dataset, {}).get(adapter, {}).get(Configuration(runs.AS_IS))
            stripped = results["perf"][dataset].get(adapter)
            if as_is and stripped:
                rows.append(
                    [
                        escape(adapter),
                        escape(dataset),
                        f"{as_is['parse']['messages']:,}",
                        f"{stripped['parse']['messages']:,}",
                    ]
                )
    if not rows:
        return ""
    return (
        site._h3("Messages decoded without and with stripping", "stripping-effect")
        + "<p>These libraries do not read tag blocks. The table shows how many messages each one decoded on the line "
        "as it is, and on the stripped line (the headline run).</p>"
        + site._table(["Library", "Dataset", "Decoded as-is", "Decoded stripped"], rows, numeric=True)
    )


def _checksum_robustness(results: dict, libraries: dict, adapters: list[str]) -> str:
    present = [a for a in adapters if a in results["robustness"]]
    if not present:
        return '<p class="note">Not in this run: no robustness results.</p>'
    names = [m for m in CHECKSUM_MUTATIONS if any(m in results["robustness"][a]["mutations"] for a in present)]
    rows, classes = [], []
    for adapter in present:
        mode = "enforced" if runs.default_checksum(_meta(libraries, adapter)) == runs.ENFORCE else "ignored"
        row, css = [site._label(adapter, results), f"{mode} by default"], ["", ""]
        for name in names:
            entry = results["robustness"][adapter]["mutations"].get(name)
            if entry is None:
                row.append("")
                css.append("")
                continue
            bad = sum(n for o, n in entry["outcomes"].items() if o in site.BAD_OUTCOMES)
            row.append(f"{bad} of {entry['cases']}")
            css.append("none" if bad else "full")
        rows.append(row)
        classes.append(css)
    return (
        "<p>Each case breaks the checksum of one valid message. The cells count the cases that the library handled "
        "wrongly, as in the failures table of the "
        '<a href="robustness.html#failures-by-mutation">Robustness page</a>. '
        "These results come from the headline run, so they show the checksum default of the library.</p>"
        + site._table(["Library", "Checksum", *[n.replace("_", " ") for n in names]], rows, classes)
    )


def render(results: dict, libraries: dict, adapters: list[str], charts: ChartSet) -> str:
    labels = {a: site._label(a, results) for a in adapters}
    return (
        INTRO
        + site_ui.tag_caveat(adapters, libraries)
        + site_ui.filter_bar(adapters, libraries)
        + site._h2("How each library handles input", "handling")
        + '<p class="note">The first row comes from the run matrix. The other rows come from the documented behavior '
        "of each library. Point at a value, or focus it, to read the note.</p>"
        + _matrix(libraries, adapters, labels)
        + _sources(libraries, adapters)
        + site._h2("Why the harness strips tag blocks", "why-stripping")
        + WHY_STRIPPING
        + _decoded_as_is(results, libraries, adapters)
        + site._h2("Performance impact", "performance-impact")
        + _performance_impact(results, libraries, adapters, charts)
        + site._h2("Bad checksum results", "bad-checksum")
        + _checksum_robustness(results, libraries, adapters)
    )
