"""Build the static results site from the result files of one run.

Result files in the results directory:

- `<adapter>.accuracy.json`, `<adapter>.robustness.json`
- `<adapter>.perf.<dataset>.json` (headline run) and `<adapter>.perf.<dataset>.<tags>-<checksum>.json` (extra
  configuration, see `ais_bench/runs.py`)
- `<adapter>.completeness.<dataset>.json` (optional, for datasets with no golden file)
- `<dataset>.describe.json`
- `<dataset>.consensus.json` and `<run>.consensus-accuracy.<dataset>.json` (optional, see `site_consensus.py`)
- `maintenance.json` (optional)

Library metadata comes from `<libraries>/<adapter>.toml`. The pages use Bootstrap for layout and Observable Plot for
charts. `build_site` copies the vendored files to the output folder, so a page makes no request to another host.
Each page holds its chart data as inline JSON.
"""

from __future__ import annotations

import json
import re
import shutil
from html import escape
from pathlib import Path

from ais_bench import input_page, runs, site_ui
from ais_bench.charts import FALLBACK_COLOR, ChartSet
from ais_bench.describe import MIN_PUBLIC_COUNT
from ais_bench.generator.schema import MESSAGE_SCHEMAS
from ais_bench.groups import GROUP_EXPLANATIONS, GROUP_ORDER, GROUPS_SENTENCE, group_of
from ais_bench.message_types import message_type_link
from ais_bench.score import library_score
from ais_bench.score.completeness import (
    MIN_BITS,
    TYPE_24_PART_A_MIN_BITS,
    TYPE_24_PART_B_MIN_BITS,
    all_reference,
)
from ais_bench.site_consensus import consensus_section

OUTCOME_ORDER = [
    "ok",
    "false_accept",
    "lost",
    "wrong_content",
    "internal_error",
    "crash",
    "hang",
    "unsupported",
    "adapter_error",
]
BAD_OUTCOMES = set(OUTCOME_ORDER) - {"ok", "unsupported"}
PAGES = [
    ("index.html", "Overview"),
    ("capability.html", "Capability"),
    ("accuracy.html", "Accuracy"),
    ("binary.html", "Binary messages"),
    ("types.html", "Message types"),
    ("robustness.html", "Robustness"),
    ("performance.html", "Performance"),
    ("input.html", "Input handling"),
    ("datasets.html", "Datasets"),
    ("method.html", "Method"),
]
ASSETS_DIR = Path(__file__).parent / "site_assets"
VENDOR_DIR = ASSETS_DIR / "vendor"
OWN_ASSETS = ("site.css", "site.js")
# The one statement of the rule. Every page that shows completeness holds it.
COMPLETENESS_RULE = (
    "Completeness counts every reference message. A message of a type that a library does not decode counts as "
    "missed, on every dataset."
)
COVERAGE_NOTE = (
    "Coverage is the share of messages that the library decodes. Fields correct counts decoded messages only, so read "
    "the two together. Coverage is not part of the accuracy score."
)
IN_SCOPE_NOTE = (
    "The column Supported types only leaves out the types that the library decoded none of in the synthetic dataset. "
    "It is information only, and no score uses it."
)
REPOSITORY_URL = "https://github.com/skwash/ais-bench"
TOOLTIPS = {
    "Days since release": "Days from the latest release to the date of the release check.",
}


def load_results(results_dir: Path) -> dict:
    """Group the result files by kind. Missing files leave their entries out."""
    results: dict = {
        "accuracy": {},
        "robustness": {},
        "perf": {},
        "perf_extra": {},
        "describe": {},
        "maintenance": {},
        "completeness": {},
        "type_samples": None,
        "consensus": {},
        "consensus_accuracy": {},
    }
    for path in sorted(results_dir.glob("*.json")):
        stem = path.name[: -len(".json")]
        parts = stem.split(".")
        name = runs.parse_name(path.name)
        if len(parts) == 2 and parts[1] == "consensus":
            results["consensus"][parts[0]] = json.loads(path.read_text())
        elif len(parts) == 3 and parts[1] == "consensus-accuracy":
            results["consensus_accuracy"].setdefault(parts[2], {})[parts[0]] = json.loads(path.read_text())
        elif name and name.kind in ("accuracy", "robustness"):
            results[name.kind][name.library] = json.loads(path.read_text())
        elif name and name.kind == "perf" and name.configuration:
            by_library = results["perf_extra"].setdefault(name.dataset, {}).setdefault(name.library, {})
            by_library[name.configuration] = json.loads(path.read_text())
        elif name:
            results[name.kind].setdefault(name.dataset, {})[name.library] = json.loads(path.read_text())
        elif stem == "type-samples":
            results["type_samples"] = json.loads(path.read_text())
        elif stem == "maintenance":
            results["maintenance"] = json.loads(path.read_text())
        elif len(stem.split(".")) == 2 and stem.split(".")[1] == "describe":
            results["describe"][stem.split(".")[0]] = json.loads(path.read_text())
    return results


load_libraries = runs.load_libraries


def type_support(stats: dict) -> tuple[str, str]:
    """Return (class, label) for one message type of one library, from its accuracy statistics."""
    golden, decoded = stats["golden"], stats["decoded"]
    crashes = stats.get("crashes", 0)
    if not decoded:
        return "none", "none" + (f", crashes: {crashes}" if crashes else "")
    wrong = sorted(name for name, counts in stats["fields"].items() if counts.get("wrong"))
    absent = sorted(name for name, counts in stats["fields"].items() if counts.get("absent"))
    if decoded == golden and not wrong and not absent and not crashes:
        return "full", "full"
    parts = []
    if crashes:
        parts.append(f"crashes: {crashes}")
    if decoded < golden:
        share = decoded / golden
        parts.append(f"{golden - decoded:,} not decoded" if share >= 0.99 else f"{share * 100:.1f}% decoded")
    if wrong:
        parts.append("wrong: " + ", ".join(wrong))
    if absent:
        parts.append("absent: " + ", ".join(absent))
    return "partial", ", ".join(parts)


HEADING = re.compile(r'<(h2|h3) id="([^"]+)"[^>]*>(.*?)</\1>', re.S)


def _h2(title: str, anchor: str = "") -> str:
    return f'<h2 id="{anchor or _slug(title)}" class="h4 mt-5 mb-3">{escape(title)}</h2>'


def _h3(title: str, anchor: str = "") -> str:
    return f'<h3 id="{anchor or _slug(title)}" class="h5 mt-4 mb-2">{escape(title)}</h3>'


def _contents_nav(body: str) -> str:
    """List the headings of a page that have an anchor. A third-level heading goes under the last second-level one."""
    items: list[tuple[str, str, list[tuple[str, str]]]] = []
    for level, anchor, text in HEADING.findall(body):
        text = re.sub(r"<[^>]+>", "", text)
        if level == "h3" and items:
            items[-1][2].append((anchor, text))
        else:
            items.append((anchor, text, []))
    if len(items) + sum(len(subs) for _, _, subs in items) < 3:
        return ""
    entries = "".join(
        f'<li><a href="#{anchor}">{text}</a>'
        + (
            '<ul class="list-inline small mb-1 ms-3">'
            + "".join(f'<li class="list-inline-item"><a href="#{a}">{t}</a></li>' for a, t in subs)
            + "</ul>"
            if subs
            else ""
        )
        + "</li>"
        for anchor, text, subs in items
    )
    return (
        '<nav class="card card-body mb-4 toc" aria-label="Contents"><p class="fw-semibold mb-1">Contents</p>'
        f'<ul class="list-unstyled mb-0">{entries}</ul></nav>'
    )


def _page(title: str, body: str, current: str, generated_from: str, charts: ChartSet) -> str:
    nav = "".join(
        f'<li class="nav-item"><a class="nav-link{" active" if href == current else ""}" href="{href}"'
        f"{' aria-current="page"' if href == current else ''}>{escape(name)}</a></li>"
        for href, name in PAGES
    )
    scripts = '<script src="vendor/d3.min.js"></script><script src="vendor/plot.umd.min.js"></script>' if charts else ""
    data = f'<script type="application/json" id="page-data">{charts.json()}</script>' if charts else ""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        f"<title>{escape(title)} - AIS Bench</title>"
        f"<script>{site_ui.THEME_HEAD_SCRIPT}</script>"
        '<link rel="stylesheet" href="vendor/bootstrap.min.css"><link rel="stylesheet" href="site.css"></head>'
        '<body><nav class="navbar navbar-expand-lg sticky-top bg-body-tertiary border-bottom">'
        '<div class="container-xxl"><a class="navbar-brand fw-semibold" href="index.html">AIS Bench</a>'
        f"{site_ui.THEME_TOGGLE}"
        '<button class="navbar-toggler" type="button" data-bs-toggle="collapse" data-bs-target="#sections" '
        'aria-controls="sections" aria-expanded="false" aria-label="Show the sections">'
        '<span class="navbar-toggler-icon">'
        '</span></button><div class="collapse navbar-collapse" id="sections">'
        f'<ul class="navbar-nav me-auto">{nav}</ul>'
        f'<a class="nav-link" href="{REPOSITORY_URL}" rel="noopener">GitHub</a></div></div></nav>'
        f'<main class="container-xxl py-4"><h1 class="h2 mb-3">{escape(title)}</h1>{_contents_nav(body)}{body}'
        f'<p class="note mt-5">{escape(generated_from)}</p></main>'
        f'<script src="vendor/bootstrap.bundle.min.js"></script>{scripts}{data}<script src="site.js"></script>'
        "</body></html>"
    )


BADGE_VARIANTS = site_ui.BADGE_VARIANTS


def _table(
    header: list[str],
    rows: list[list[str]],
    classes: list[list[str]] | None = None,
    table_id: str = "",
    numeric: bool = False,
    row_libraries: list[str] | None = None,
    row_groups: list[str] | None = None,
) -> str:
    """`row_libraries` marks each row with its library for the filter. `row_groups` adds a heading row per group."""
    head = "".join(f'<th scope="col">{TOOLTIPS_HTML.get(h, escape(h))}</th>' for h in header)
    body = []
    previous_group = None
    for index, row in enumerate(rows):
        if row_groups and row_groups[index] != previous_group:
            previous_group = row_groups[index]
            if body:
                body.append("</tbody>")
            body.append(
                f"<tbody data-lib-section>"
                f'<tr class="group-row"><th scope="rowgroup" colspan="{len(header)}" data-span-visible>'
                f"{escape(previous_group)}</th></tr>"
            )
        cells = []
        for column, cell in enumerate(row):
            css = classes[index][column] if classes and classes[index][column] else ""
            if css:
                cell = f'<span class="badge text-bg-{BADGE_VARIANTS[css]} text-wrap text-end">{cell}</span>'
            cells.append(f"<td>{cell}</td>")
        marker = f' data-lib="{escape(row_libraries[index])}"' if row_libraries else ""
        body.append(f"<tr{marker}>" + "".join(cells) + "</tr>")
    if row_groups and body:
        body.append("</tbody>")
    anchor = f' id="{table_id}"' if table_id else ""
    classes_text = "table table-sm table-hover align-middle" + (" table-num" if numeric else "")
    content = "".join(body) if row_groups else f"<tbody>{''.join(body)}</tbody>"
    return (
        f'<div class="table-responsive"{anchor}><table class="{classes_text}">'
        f"<thead><tr>{head}</tr></thead>{content}</table></div>"
    )


TOOLTIPS_HTML = {
    name: f'<span data-bs-toggle="tooltip" data-bs-title="{escape(text)}" tabindex="0" class="tip">'
    f"{escape(name)}</span>"
    for name, text in TOOLTIPS.items()
}


def _version(adapter: str, results: dict) -> str:
    for reports in results["perf"].values():
        if adapter in reports:
            return reports[adapter]["library_version"]
    return ""


def _label(adapter: str, results: dict) -> str:
    version = _version(adapter, results)
    return escape(f"{adapter} {version}".strip())


def _adapters(results: dict, libraries: dict) -> list[str]:
    seen = set(libraries)
    for kind in ("accuracy", "robustness"):
        seen |= set(results[kind])
    for reports in results["perf"].values():
        seen |= set(reports)
    return sorted(seen)


def _readouts(adapters: list[str], results: dict, libraries: dict) -> str:
    """Four headline numbers for each library. A number that has no result is left out."""
    datasets = sorted(results["perf"], key=lambda name: (name != "synthetic-v1", name))
    rows, shown = [], []
    for adapter in adapters:
        perf = next((results["perf"][d][adapter] for d in datasets if adapter in results["perf"][d]), None)
        accuracy = results["accuracy"].get(adapter, {}).get("totals")
        robustness = results["robustness"].get(adapter, {}).get("totals")
        parse = fields = covered = crashes = failures = ""
        if perf:
            speed = perf["parse"]["messages_per_second"]["median"]
            parse = f"{speed / 1000:,.0f} k msg/s on {escape(str(perf['dataset']['id']))}"
        if accuracy:
            scored = accuracy["field_correct"] + accuracy["field_wrong"] + accuracy["field_absent"]
            fields = f"{accuracy['field_correct'] / scored:.1%}" if scored else ""
            covered = _coverage_cell(accuracy)
            count = accuracy.get("crashes", 0)
            crashes = f'<span class="badge text-bg-danger">{count}</span>' if count else "0"
        if robustness:
            total = sum(robustness.values())
            bad = sum(n for o, n in robustness.items() if o in BAD_OUTCOMES)
            failures = f"{bad} of {total:,}"
        if perf or accuracy or robustness:
            rows.append([_label(adapter, results), parse, fields, covered, crashes, failures])
            shown.append(adapter)
    if not rows:
        return ""
    groups = (
        [group_of(libraries.get(a, {})) for a in shown] if any(group_of(libraries.get(a, {})) for a in shown) else None
    )
    table = _table(
        ["Library", "Parse", "Fields correct", "Coverage", "Crashes", "Robustness failures"],
        rows,
        numeric=True,
        row_libraries=shown,
        row_groups=groups,
    )
    return table + f'<p class="note">{COVERAGE_NOTE}</p>'


def _coverage_cell(totals: dict) -> str:
    covered = library_score.coverage(totals)
    return "" if covered is None else f"{covered:.1%}"


def _by_group(adapters: list[str], libraries: dict) -> list[tuple[str, list[str]]]:
    """Split the ordered `adapters` into runs of one group each. The order inside a group does not change."""
    groups: list[tuple[str, list[str]]] = []
    for adapter in adapters:
        group = group_of(libraries.get(adapter, {}))
        if groups and groups[-1][0] == group:
            groups[-1][1].append(adapter)
        else:
            groups.append((group, [adapter]))
    return groups


def _group_heading(group: str, prefix: str) -> str:
    if not group:
        return ""
    note = GROUP_EXPLANATIONS.get(group)
    return _h3(group, f"{prefix}-{_slug(group)}") + (f'<p class="note">{escape(note)}</p>' if note else "")


def _release_cells(adapter: str, libraries: dict, results: dict) -> list[str]:
    """Latest release and its age."""
    entry = results["maintenance"].get("libraries", {}).get(adapter)
    if not entry or "error" in entry:
        return ["", ""]
    return [
        escape(f"{entry['latest_version']} ({entry['latest_release_date']})"),
        str(entry["days_since_latest_release"]),
    ]


def _maintenance_note(results: dict) -> str:
    as_of = results["maintenance"].get("as_of")
    return f'<p class="note">Release data from the package registries, as of {escape(as_of)}.</p>' if as_of else ""


def _score_cards(scores: dict, libraries: dict, results: dict, adapters: list[str]) -> str:
    sections = _by_group(adapters, libraries)
    cards = []
    matrix = []
    for group, members in sections:
        items = [
            (
                a,
                scores[a],
                libraries.get(a, {}),
                _label(a, results),
                site_ui.known_behavior(results["accuracy"].get(a)),
            )
            for a in members
        ]
        cards.append(
            "<div data-lib-section>"
            + _group_heading(group, "scores")
            + '<div class="row row-cols-1 row-cols-md-2 row-cols-xl-3 g-3 mb-3">'
            + "".join(site_ui.library_card(a, entry, meta, label, known) for a, entry, meta, label, known in items)
            + "</div></div>"
        )
        matrix.append((group, [(a, label, entry, meta) for a, entry, meta, label, _ in items]))
    return (
        _h2("Scores")
        + "<p>Each score runs from 0 to 100. Point at a category, or focus it, to see why the library has the score "
        "and what would raise it. The Method page gives the formula of each category. "
        f"Score version {library_score.SCORE_VERSION}. A category with no input in this run shows n/a. "
        "Each score comes from the headline run of the library (see Input handling).</p>"
        + site_ui.tag_caveat(adapters, libraries)
        + '<div data-view-panel="cards" hidden>'
        + "".join(cards)
        + "</div>"
        + site_ui.matrix_table(matrix)
    )


def _tag_blocks_cell(meta: dict) -> str:
    if "tags_supported" not in meta:
        return ""
    return "stripped by harness" if runs.harness_strips_tags(meta) else "read"


def _libraries_table(adapters: list[str], results: dict, libraries: dict) -> str:
    rows = []
    for adapter in adapters:
        meta = libraries.get(adapter, {})
        link = (
            f'<a href="{escape(meta["homepage"])}" rel="noopener">{escape(adapter)}</a>'
            if meta.get("homepage")
            else escape(adapter)
        )
        link += site_ui.group_tag(meta)
        rows.append(
            [
                link,
                escape(_version(adapter, results)),
                escape(meta.get("license", "")),
                escape(meta.get("language", "")),
                escape(meta.get("implementation", "")),
                _tag_blocks_cell(meta),
                *_release_cells(adapter, libraries, results),
            ]
        )
    header = [
        "Library",
        "Version",
        "License",
        "Language",
        "Implementation",
        "Tag blocks",
        "Latest release",
        "Days since release",
    ]
    return _table(header, rows, row_libraries=adapters)


def _overview(results: dict, libraries: dict, adapters: list[str], scores: dict | None = None) -> str:
    machine = tool = None
    for reports in results["perf"].values():
        for report in reports.values():
            machine, tool = report["machine"], report["tool"]
    run = ""
    if machine:
        run = (
            f"<p>Measured on {escape(str(machine['cpu_model']))}, {machine['logical_cpus']} logical CPUs, "
            f"{escape(str(machine['kernel']))}. Tool version {escape(tool['version'])}, commit "
            f"<code>{escape(str(tool['git_sha'])[:12])}</code>{' (dirty)' if tool['git_dirty'] else ''}.</p>"
        )
    return (
        "<p>This site compares AIS parsing libraries on performance, accuracy, robustness, and capability. "
        "It reports each metric separately. The scores below summarize each category, and no single score "
        "combines them.</p>"
        f"<p>{escape(GROUPS_SENTENCE)}</p>"
        + site_ui.filter_bar(adapters, libraries, categories=bool(scores))
        + (_score_cards(scores, libraries, results, adapters) if scores else "")
        + _h2("Headline numbers")
        + _readouts(adapters, results, libraries)
        + _h2("Libraries")
        + "".join(
            "<div data-lib-section>"
            + _group_heading(group, "libraries")
            + _libraries_table(members, results, libraries)
            + "</div>"
            for group, members in _by_group(adapters, libraries)
        )
        + site_ui.tag_caveat(adapters, libraries)
        + _maintenance_note(results)
        + run
    )


def type_cell(stats: dict | None) -> str:
    """A short tag for one message type of one library. The detail is in a popover."""
    if not stats:
        return '<span class="note">not measured</span>'
    css, detail = type_support(stats)
    return site_ui.tag_badge(css, css, "" if css == "full" else detail)


def _capability(results: dict, libraries: dict, adapters: list[str]) -> str:
    labels = {a: _label(a, results) for a in adapters}
    groups = [group_of(libraries.get(a, {})) for a in adapters]
    meta_rows = [[labels[a], escape(libraries.get(a, {}).get("api_style", ""))] for a in adapters]
    out = [
        site_ui.filter_bar(adapters, libraries),
        site_ui.tag_caveat(adapters, libraries),
        _h2("Interface"),
        _table(
            ["Library", "API style"],
            meta_rows,
            row_libraries=adapters,
            row_groups=groups if any(groups) else None,
        ),
    ]
    checks = []
    for adapter in adapters:
        cell = results["robustness"].get(adapter, {}).get("mutations", {}).get("bad_checksum")
        if cell is None:
            checks.append("")
        elif set(cell["outcomes"]) == {"ok"}:
            checks.append(site_ui.tag_badge("full", "rejects"))
        else:
            checks.append(site_ui.tag_badge("none", "accepts some"))
    out += [
        _h2("Checksum validation"),
        site_ui.library_columns_table("Check", adapters, libraries, labels, [("Rejects a bad checksum", checks)]),
    ]
    rows = [
        (
            message_type_link(type_id),
            [type_cell(results["accuracy"].get(a, {}).get("types", {}).get(str(type_id))) for a in adapters],
        )
        for type_id in sorted(MESSAGE_SCHEMAS)
    ]
    out += [
        _h2("Message types"),
        '<p class="note">From the synthetic dataset. "full" means every message decoded '
        "with every field present and correct. Point at another tag, or focus it, to see what is missing. Each "
        'type number links to the <a href="types.html">page of that type</a>.</p>',
        site_ui.library_columns_table("Type", adapters, libraries, labels, rows),
    ]
    return "".join(out)


def _accuracy(results: dict, adapters: list[str], charts: ChartSet, libraries: dict) -> str:
    rows = []
    for adapter in adapters:
        totals = results["accuracy"].get(adapter, {}).get("totals")
        if not totals:
            continue
        scored = totals["field_correct"] + totals["field_wrong"] + totals["field_absent"]
        rows.append(
            [
                _label(adapter, results),
                f"{totals['decoded']:,} of {totals['golden']:,}",
                f"{totals['unsupported']:,}",
                f"{totals['errors']:,}",
                f"{totals.get('crashes', 0):,}",
                _coverage_cell(totals),
                f"{totals['field_correct'] / scored:.2%}" if scored else "",
                f"{totals['field_wrong']:,}",
                f"{totals['field_absent']:,}",
            ]
        )
    present = [a for a in adapters if results["accuracy"].get(a, {}).get("totals")]
    chart = charts.stack(
        "accuracy-fields",
        "Scored fields by outcome",
        [
            (
                a,
                [
                    ("correct", results["accuracy"][a]["totals"].get("field_correct", 0)),
                    ("sentinel", results["accuracy"][a]["totals"].get("field_sentinel", 0)),
                    ("absent", results["accuracy"][a]["totals"].get("field_absent", 0)),
                    ("wrong", results["accuracy"][a]["totals"].get("field_wrong", 0)),
                ],
            )
            for a in present
        ],
    )
    return (
        site_ui.tag_caveat(adapters, libraries)
        + _h2("Scored fields")
        + chart
        + "<p>Each decoded field is compared with the exact value that the generator encoded. "
        "A value is correct within a quarter of the wire resolution. "
        'The "absent" column counts fields that the library does not return. '
        f"{COVERAGE_NOTE}</p>"
        + _table(
            [
                "Library",
                "Messages decoded",
                "Unsupported",
                "Errors",
                "Crashes",
                "Coverage",
                "Fields correct",
                "Wrong",
                "Absent",
            ],
            rows,
            numeric=True,
        )
        + _completeness(results, adapters)
        + consensus_section(results, adapters, lambda adapter: _label(adapter, results))
    )


def _completeness(results: dict, adapters: list[str]) -> str:
    out = []
    for dataset in sorted(results["completeness"]):
        reports = results["completeness"][dataset]
        rows = []
        for adapter in (a for a in adapters if a in reports):
            report = reports[a := adapter]
            counts = all_reference(report)
            rows.append(
                [
                    _label(a, results),
                    f"{counts['total']:,}",
                    f"{counts['decoded']:,}",
                    f"{counts['share']:.2%}",
                    f"{counts['missed']:,}",
                    f"{counts['unsupported']:,}",
                    f"{report['completeness']:.2%}",
                    f"{report['overdecode']['total']:,}",
                    f"{report['overdecode']['bad_checksum']:,}",
                    f"{report['records']:,}",
                ]
            )
        if rows:
            out.append(
                _h3(dataset, f"completeness-{_slug(dataset)}")
                + _table(
                    [
                        "Library",
                        "Reference",
                        "Decoded correctly",
                        "Completeness",
                        "Missed",
                        "of which unsupported types",
                        "Supported types only",
                        "Overdecode",
                        "of which bad checksum",
                        "Raw records",
                    ],
                    rows,
                    numeric=True,
                )
            )
    if not out:
        return ""
    return (
        _h2("Completeness")
        + "<p>These datasets have no golden file. A neutral reader finds the reference: the messages with a valid "
        "checksum and all fragments. A library decodes a message correctly when it returns a message at the line "
        "of the last fragment. Completeness is the decoded share of the reference. "
        f"{COMPLETENESS_RULE} "
        "Overdecode counts the messages that a library returns for lines that are not in the reference. "
        "The two values are separate. Overdecode does not raise or lower completeness.</p>"
        f"<p>{IN_SCOPE_NOTE} "
        "Raw records is the number of records that the library returned, errors and unsupported types included. "
        "It is not a quality measure. The site shows counts only.</p>" + "".join(out)
    )


def _robustness(results: dict, adapters: list[str], charts: ChartSet, libraries: dict) -> str:
    present = [a for a in adapters if a in results["robustness"]]
    outcomes = [
        o
        for o in OUTCOME_ORDER
        if any(o in e["outcomes"] for a in present for e in results["robustness"][a]["mutations"].values())
    ]
    summary = []
    for adapter in present:
        totals = results["robustness"][adapter]["totals"]
        summary.append([_label(adapter, results)] + [f"{totals.get(o, 0):,}" for o in outcomes])
    names = list(results["robustness"][present[0]]["mutations"]) if present else []
    rows, classes = [], []
    for name in names:
        expect = results["robustness"][present[0]]["mutations"][name]["expect"]
        row, css = [escape(name), expect], ["", ""]
        for adapter in present:
            entry = results["robustness"][adapter]["mutations"].get(name)
            if entry is None:
                row.append("")
                css.append("")
                continue
            bad = sum(n for o, n in entry["outcomes"].items() if o in BAD_OUTCOMES)
            lost = entry["outcomes"].get("unsupported", 0)
            row.append(f"{bad} of {entry['cases']}" + (f" (+{lost} unsupported)" if lost else ""))
            css.append("none" if bad else "full")
        rows.append(row)
        classes.append(css)
    chart = charts.stack(
        "robustness-outcomes",
        "Adversarial cases by outcome",
        [(a, [(o, results["robustness"][a]["totals"].get(o, 0)) for o in OUTCOME_ORDER]) for a in present],
    )
    return (
        site_ui.tag_caveat(adapters, libraries)
        + _h2("Outcomes")
        + chart
        + "<p>Each case breaks one valid message in one known way. A fresh parser handles each case. "
        "The result is compared with what the same library returns for the unbroken message. "
        "A crash means that the library ended the process. A hang means that it did not return in time.</p>"
        + _table(["Library"] + outcomes, summary, numeric=True)
        + _h2("Failures by mutation")
        + _table(["Mutation", "Expected"] + [_label(a, results) for a in present], rows, classes)
    )


BINARY_TYPES = (8, 6)
PAIR_OUTCOMES = ("decoded", "unsupported", "error", "dropped", "wrong_type", "crash")
SHORT_PAYLOAD_TYPES = (5, 20, 24)
ERROR_TEXT_LIMIT = 90


def _pairs(accuracy: dict, type_id: int) -> dict[str, dict]:
    return accuracy.get("binary_pairs", {}).get(str(type_id), {})


def _pair_class(counts: dict) -> str:
    total = sum(counts.values())
    decoded = counts.get("decoded", 0)
    return "full" if decoded == total else "none" if not decoded else "partial"


def _pair_cell(counts: dict) -> str:
    total = sum(counts.values())
    if counts.get("decoded", 0) == total:
        return "decoded"
    parts = [f"{name} {counts[name]:,}" for name in PAIR_OUTCOMES if counts.get(name)]
    return escape(parts[0].split()[0] if len(parts) == 1 else ", ".join(parts))


def _binary_pair_section(type_id: int, results: dict, present: list[str], charts: ChartSet) -> str:
    title = f"Type {type_id}"
    with_pairs = [a for a in present if _pairs(results["accuracy"][a], type_id)]
    if not with_pairs:
        return f'{_h3(title)}<p class="note">Not in this run: the accuracy results have no DAC and FI breakdown.</p>'
    pairs = {}
    for adapter in with_pairs:
        for key, counts in _pairs(results["accuracy"][adapter], type_id).items():
            pairs.setdefault(key, sum(counts.values()))
    order = sorted(pairs, key=lambda k: tuple(int(x) for x in k.split("/")))
    dacs = sorted({int(k.split("/")[0]) for k in order})
    fids = sorted({int(k.split("/")[1]) for k in order})
    summary_rows, summary_classes = [], []
    for dac in dacs:
        row, css = [f"DAC {dac}"], [""]
        for adapter in with_pairs:
            merged: dict[str, int] = {}
            for key, counts in _pairs(results["accuracy"][adapter], type_id).items():
                if key.startswith(f"{dac}/"):
                    for name, n in counts.items():
                        merged[name] = merged.get(name, 0) + n
            total = sum(merged.values())
            row.append(f"{merged.get('decoded', 0):,} of {total:,}")
            css.append(_pair_class(merged))
        summary_rows.append(row)
        summary_classes.append(css)
    chart = charts.stack(
        f"binary-{type_id}-outcomes",
        f"Type {type_id} messages by outcome",
        [
            (
                a,
                [
                    (o, sum(c.get(o, 0) for c in _pairs(results["accuracy"][a], type_id).values()))
                    for o in PAIR_OUTCOMES
                ],
            )
            for a in with_pairs
        ],
    )
    detail_rows, detail_classes = [], []
    for key in order:
        row, css = [key, f"{pairs[key]:,}"], ["", ""]
        for adapter in with_pairs:
            counts = _pairs(results["accuracy"][adapter], type_id).get(key)
            row.append(_pair_cell(counts) if counts else "")
            css.append(_pair_class(counts) if counts else "")
        detail_rows.append(row)
        detail_classes.append(css)
    header = [_label(a, results) for a in with_pairs]
    return (
        _h3(title)
        + f"<p>synthetic-v1 holds {len(order)} DAC and FI pairs of type {type_id}: DAC {_join_numbers(dacs)}, "
        f"FI {fids[0]} to {fids[-1]}.</p>"
        + chart
        + _table(["Pair"] + header, summary_rows, summary_classes)
        + f"<details><summary>Every DAC and FI pair of type {type_id}</summary>"
        + _table(["DAC/FI", "Messages"] + header, detail_rows, detail_classes)
        + "</details>"
    )


def _join_numbers(numbers: list[int]) -> str:
    text = [str(n) for n in numbers]
    return ", ".join(text[:-1]) + " and " + text[-1] if len(text) > 1 else "".join(text)


def _extension_status(accuracy: dict) -> tuple[str, str, dict]:
    """Return (class, label, counts) for the type 21 name extension of one run."""
    stats = accuracy["types"].get("21")
    if not stats or not stats["decoded"]:
        return "none", "type 21 not decoded", {}
    fields = stats["fields"]
    extension, name = fields.get("name_extension", {}), fields.get("name", {})
    decoded = stats["decoded"]
    block = accuracy.get("name_extension")
    counts = {
        "decoded": decoded,
        "extension_correct": extension.get("correct", 0),
        "extension_absent": extension.get("absent", 0),
        "extension_wrong": extension.get("wrong", 0),
        "name_wrong": name.get("wrong", 0),
        "block": block,
    }
    if extension.get("correct", 0) == decoded:
        return "full", "decoded separately", counts
    if extension.get("absent", 0) == decoded:
        return ("partial", "joined into the name", counts) if name.get("wrong", 0) else ("none", "absent", counts)
    return "partial", "mixed", counts


def _name_extension_section(results: dict, present: list[str]) -> str:
    rows, classes = [], []
    for adapter in present:
        accuracy = results["accuracy"][adapter]
        css, label, counts = _extension_status(accuracy)
        stats = accuracy["types"].get("21", {"golden": 0, "decoded": 0})
        block = counts.get("block") if counts else None
        rows.append(
            [
                _label(adapter, results),
                f"{stats['decoded']:,} of {stats['golden']:,}",
                label,
                f"{block['with_extension']:,}" if block else "not in this run",
                f"{block['separate']:,} / {block['joined']:,} / {block['absent']:,} / {block['wrong']:,}"
                if block
                else "not in this run",
                f"{counts.get('extension_wrong', 0):,}" if counts else "",
                f"{counts.get('name_wrong', 0):,}" if counts else "",
            ]
        )
        classes.append(["", "", css, "", "", "", ""])
    return (
        _h3("Type 21 name extension")
        + "<p>The extension holds the last characters of a long aid-to-navigation name. A library can decode it into "
        "its "
        "own field, join it to the name, or drop it. The table reads the per-field results of the accuracy files. "
        '"Decoded of golden" counts whole messages, so a library that rejects a message with an extension lowers '
        "it. With extension counts the decoded messages whose golden extension is not empty. The split column reads "
        "separate / joined / absent / wrong. A joined extension makes the name field wrong in the accuracy result.</p>"
        + _table(
            [
                "Library",
                "Decoded of golden",
                "Extension",
                "With extension",
                "Separate / joined / absent / wrong",
                "Wrong extension values",
                "Wrong names",
            ],
            rows,
            classes,
        )
    )


def _error_text(accuracy: dict, type_id: int) -> str:
    examples = accuracy["types"].get(str(type_id), {}).get("error_examples", {})
    text = next(iter(examples.values()), "")
    return escape(text if len(text) <= ERROR_TEXT_LIMIT else text[: ERROR_TEXT_LIMIT - 1] + "…")


def _short_payload_section(results: dict, present: list[str]) -> str:
    bits_rows = [
        [message_type_link(5, "type 5"), str(MIN_BITS[5])],
        [message_type_link(20, "type 20"), str(MIN_BITS[20])],
        [message_type_link(24, "type 24"), f"{TYPE_24_PART_A_MIN_BITS} (part A), {TYPE_24_PART_B_MIN_BITS} (part B)"],
    ]
    error_rows = []
    for adapter in present:
        for type_id in BINARY_TYPES:
            stats = results["accuracy"][adapter]["types"].get(str(type_id))
            if stats and (stats.get("errors", 0) or stats.get("missing", 0)):
                error_rows.append(
                    [
                        _label(adapter, results),
                        message_type_link(type_id, f"type {type_id}"),
                        f"{stats.get('errors', 0):,}",
                        f"{stats.get('missing', 0):,}",
                        _error_text(results["accuracy"][adapter], type_id),
                    ]
                )
    short_rows = []
    for adapter in present:
        for type_id in SHORT_PAYLOAD_TYPES:
            stats = results["accuracy"][adapter]["types"].get(str(type_id))
            if stats and (stats.get("errors", 0) or stats.get("missing", 0) or stats.get("unsupported", 0)):
                short_rows.append(
                    [
                        _label(adapter, results),
                        message_type_link(type_id, f"type {type_id}"),
                        f"{stats['decoded']:,} of {stats['golden']:,}",
                        f"{stats.get('errors', 0):,}",
                        f"{stats.get('missing', 0):,}",
                    ]
                )
    completeness_rows = []
    for dataset in sorted(results["completeness"]):
        for adapter in (a for a in present if a in results["completeness"][dataset]):
            report = results["completeness"][dataset][adapter]
            counts = all_reference(report)
            completeness_rows.append(
                [
                    _label(adapter, results),
                    escape(dataset),
                    f"{counts['share']:.2%}",
                    f"{counts['missed']:,}",
                    f"{report['completeness']:.2%}",
                    f"{report['overdecode']['other']:,}" if "other" in report["overdecode"] else "",
                ]
            )
    out = [
        _h3("Short payloads and bit counts"),
        "<p>A message type has an exact bit length in ITU-R M.1371-5. A strict decoder rejects a payload that "
        "is shorter "
        "or longer than that length. A tolerant decoder accepts a payload that lacks only trailing spare bits, "
        "and some "
        "accept less. The completeness method counts a payload as a reference message when it holds every "
        "field that is "
        "not a spare. These are the least bit counts of that rule for three types.</p>",
        _table(["Type", "Least bits"], bits_rows),
        "<p>Messages of types 6 and 8 in synthetic-v1 have payloads of every length, so they show a strict "
        "decoder directly. The table lists the errors that each run gave, and the messages with no record at all "
        "(the library dropped the line without an error).</p>",
    ]
    out.append(
        _table(["Library", "Type", "Errors", "Dropped", "First error"], error_rows)
        if error_rows
        else '<p class="note">No run had an error or a dropped line for these types.</p>'
    )
    if short_rows:
        out += [
            "<p>Types 5, 20, and 24 in the same results:</p>",
            _table(["Library", "Type", "Decoded of golden", "Errors", "Dropped"], short_rows),
        ]
    out.append(_h3("Completeness on datasets with no golden file"))
    if completeness_rows:
        out.append(
            f"<p>{COMPLETENESS_RULE} {IN_SCOPE_NOTE} Other overdecode counts "
            "the messages that the library returns for a line with a payload shorter than the rule allows.</p>"
            + _table(
                ["Library", "Dataset", "Completeness", "Missed", "Supported types only", "Overdecode (other)"],
                completeness_rows,
            )
        )
    else:
        out.append('<p class="note">Not in this run: no completeness result for the public or private datasets.</p>')
    return "".join(out)


def _binary(results: dict, adapters: list[str], charts: ChartSet) -> str:
    present = [a for a in adapters if results["accuracy"].get(a, {}).get("types")]
    if not present:
        return '<p class="note">Not in this run: no accuracy results.</p>'
    intro = (
        f"<p>Types {message_type_link(6)} and {message_type_link(8)} carry a data block that a DAC (designated "
        f"area code) and an FI (function identifier) "
        "describe. A library decodes a block only when it knows the pair. "
        "Each message in the golden file of synthetic-v1 has a DAC and an FI, and this page shows what each run "
        "did with each pair. The outcomes are decoded, unsupported (the library said it does not decode the "
        "message), error, dropped (no record, no error), and crash.</p>"
        '<p class="note">The pairs of synthetic-v1 are a grid, not real traffic. The page makes no statement about '
        "pairs that this dataset does not hold. The private dataset adds no DAC or FI table here.</p>"
    )
    return (
        intro
        + _h2("Binary messages by DAC and FI")
        + "".join(_binary_pair_section(t, results, present, charts) for t in BINARY_TYPES)
        + _h2("Name extension and payload length")
        + _name_extension_section(results, present)
        + _short_payload_section(results, present)
    )


PRIVATE_VISIBILITIES = ("private", "private-results")


def _visibility(results: dict, dataset: str) -> str:
    """Return the visibility that the perf reports of a dataset record, or an empty string."""
    for report in results["perf"].get(dataset, {}).values():
        return report["dataset"].get("visibility", "")
    return ""


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _performance(results: dict, libraries: dict, charts: ChartSet, order: list[str] | None = None) -> str:
    rank = {a: i for i, a in enumerate(order or [])}
    out = []
    for dataset, reports in sorted(results["perf"].items()):
        private = ""
        if _visibility(results, dataset) in PRIVATE_VISIBILITIES:
            repeats = sorted({r["config"]["repeats"] for r in reports.values() if "config" in r})
            private = (
                '<p class="note">Private dataset. It stays on the run machine, and the site publishes aggregate '
                "statistics only (see Datasets). Each timing uses "
                f"{' or '.join(str(n) for n in repeats) or 'the configured number of'} repeats.</p>"
            )
        adapters = sorted(reports, key=lambda a: (rank.get(a, len(rank)), a))
        rows = []
        for adapter in adapters:
            r = reports[adapter]
            rows.append(
                [
                    _label(adapter, {"perf": {dataset: reports}}) + site_ui.group_tag(libraries.get(adapter, {})),
                    f"{r['parse']['messages_per_second']['median']:,.0f}",
                    f"{r['extract']['messages_per_second']['median']:,.0f}",
                    f"{r['parse']['messages']:,}",
                    f"{r['latency']['p50_us']:.2f} / {r['latency']['p99_us']:.2f}"
                    if r.get("latency", {}).get("samples")
                    else "n/a",
                    f"{r['import']['seconds']['median'] * 1000:.0f}" if "import" in r else "n/a",
                    f"{r['memory']['peak_rss_after_parse_mb']:.0f}",
                ]
            )
        base = f"perf-{_slug(dataset)}"
        figures = []
        for mode, name in (("parse", "Parse"), ("extract", "Extract")):
            chart_rows = [
                (
                    a,
                    reports[a][mode]["messages_per_second"]["median"],
                    libraries.get(a, {}).get("color", FALLBACK_COLOR),
                    f"{a} {reports[a]['library_version']}\n{mode}: "
                    f"{reports[a][mode]['messages_per_second']['median']:,.0f} messages/s",
                )
                for a in adapters
            ]
            if chart_rows:
                figures.append(
                    charts.bar(f"{base}-{mode}", f"{name} throughput", "messages/s", chart_rows, f"{base}-table")
                )
        grid = (
            '<div class="row row-cols-1 row-cols-lg-2 g-4 mb-3">'
            + "".join(f'<div class="col">{figure}</div>' for figure in figures)
            + "</div>"
            if figures
            else ""
        )
        title = f"{dataset} (private dataset)" if private else dataset
        out.append(
            _h2(title, base)
            + private
            + grid
            + _h3("Results table", f"{base}-results")
            + _table(
                [
                    "Library",
                    "Parse (messages/s)",
                    "Extract (messages/s)",
                    "Messages decoded",
                    "Latency p50 / p99 (µs)",
                    "Import (ms)",
                    "Peak RSS (MB)",
                ],
                rows,
                table_id=f"{base}-table",
                numeric=True,
            )
        )
    note = (
        '<p class="note">Parse is each library\'s bulk path. Extract adds the conversion to common fields. '
        "marlin objects and aisparser results are lazy, and the other libraries decode all fields at once, "
        "so compare extract for equal work. "
        "Libraries can decode different numbers of messages from the same input. "
        "Every value here is the headline run of a library. "
        'The <a href="input.html#performance-impact">Input handling page</a> shows the other configurations: tag '
        "blocks stripped, and the checksum enforced or ignored.</p>"
    )
    return note + site_ui.tag_caveat(order or [], libraries) + "".join(out)


def _datasets(results: dict) -> str:
    keys = [
        "lines",
        "messages",
        "duration_seconds",
        "multipart_message_share",
        "tag_block_line_share",
        "duplicate_message_share",
        "malformed_line_share",
        "distinct_vessels",
        "distinct_sources",
    ]
    names = sorted(results["describe"])
    rows = [[key] + [escape(str(results["describe"][n].get(key, ""))) for n in names] for key in keys]
    types = sorted({t for n in names for t in results["describe"][n]["message_counts"]}, key=int)
    type_rows = [
        [message_type_link(int(t), f"type {t}")]
        + [escape(str(results["describe"][n]["message_counts"].get(t, 0))) for n in names]
        for t in types
    ]
    visibility = [escape(_visibility(results, n) or "n/a") for n in names]
    rows.insert(0, ["visibility"] + visibility)
    private = any(_visibility(results, n) in PRIVATE_VISIBILITIES for n in names)
    note = (
        " A private dataset stays on the run machine. The site shows its aggregate statistics and its "
        "performance results, and nothing else."
        if private
        else ""
    )
    header = ["Statistic", *names]
    return (
        f"<p>Aggregate statistics only. A count below 10 shows as &lt;10.{note}</p>"
        + _h2("Statistics")
        + _table(header, rows, numeric=True)
        + _h2("Message counts by type")
        + "<details><summary>Show the counts of every message type</summary>"
        + _table(["Message type"] + header[1:], type_rows, numeric=True)
        + "</details>"
    )


def _method() -> str:
    scoring = library_score
    return (
        _h2("How the benchmark runs")
        + _METHOD_INTRO
        + _h2("Scores")
        + f"<p>Score version {scoring.SCORE_VERSION}. Each library gets six scores from 0 to 100. A category with "
        f"no input in "
        "the run shows n/a, and its why line says what is missing. A change to a formula or a constant raises the "
        "score version.</p><ul>"
        "<li><b>Accuracy</b>: correct fields divided by the scored fields (correct, wrong, and absent) of the "
        "synthetic "
        "dataset, times 100. A field of a message that the library did not decode is not scored here. Each accuracy "
        "number is shown with coverage, the share of messages that the library decodes. Coverage is not part of the "
        "score.</li>"
        f"<li><b>Completeness</b>: the mean over datasets. {COMPLETENESS_RULE} For the synthetic dataset: "
        "decoded messages divided by golden "
        "messages. For each dataset with no golden file: completeness minus the overdecode penalty, where the "
        "penalty is "
        f"the overdecode count divided by the reference count, at most {scoring.OVERDECODE_PENALTY_CAP:.0%}.</li>"
        "<li><b>Robustness</b>: adversarial cases with the outcome ok, divided by scored cases. Cases with the "
        "outcome unsupported are not scored, because the capability score covers them. False accepts, lost, "
        "wrong content, internal errors, crashes, and hangs count against the library.</li>"
        f"<li><b>Capability</b>: message types with at least {scoring.CAPABILITY_MIN_DECODED} decoded golden "
        f"message, divided "
        f"by {scoring.MESSAGE_TYPE_COUNT}.</li>"
        "<li><b>Performance</b>: for each dataset and each of parse and extract, "
        f"100 times the clamp to 0 to 1 of 1 + log10(rate / fastest rate) / {scoring.PERFORMANCE_DECADES}. The "
        f"fastest rate "
        "is the best run on the same dataset, compiled runs included. A run at 1/"
        f"{10**scoring.PERFORMANCE_DECADES:,} of the fastest rate or slower gets 0. "
        "The score is the mean over the modes and datasets.</li>"
        f"<li><b>Maintenance</b>: 100 when the latest release is {scoring.MAINTENANCE_FRESH_DAYS} days old or "
        f"newer, falling in a "
        f"straight line to 0 at {scoring.MAINTENANCE_STALE_DAYS} days. Each release behind the benchmarked "
        f"version takes "
        f"{scoring.MAINTENANCE_POINTS_PER_RELEASE_BEHIND} points off.</li></ul>"
        "<p>The why line of a category states the numbers behind its score. The line that says what would "
        "raise a score "
        f"names the {scoring.LISTED_CONTRIBUTORS} largest losses. Every score comes from the headline run of the "
        "library: the run on the line as it is for a library that reads tag blocks, and on the stripped line for a "
        "library that does not. The headline run uses the checksum default of the library.</p>"
        + _h2("Groups")
        + f"<p>Each library belongs to one group: {', '.join(GROUP_ORDER)}. {escape(GROUPS_SENTENCE)} "
        "The groups come first in the order of the pages. Inside a group, the order follows the internal overall "
        "score.</p>"
        + _h2("Order and links")
        + "<p>The site also computes an internal overall score for each run: the mean of the available category "
        "scores, "
        "with equal weights. The site never shows it. It only sets the order of the libraries inside a group, highest "
        "first, with ties in alphabetical order. The color of a library does not depend on that order.</p>"
        "<p>Message type numbers link to the page of that type on this site. Each type page links to the matching "
        "section of the gpsd AIVDM page, to the ITU-R M.1371 page, and, for a few types, to the USCG Navigation "
        "Center.</p>" + _h2("Disclosure") + _METHOD_DISCLOSURE + _h2("Software on this site") + _METHOD_SOFTWARE
    )


_METHOD_DISCLOSURE = (
    "<p>The maintainer of this benchmark (GitHub user skwash) also contributes to two of the libraries that it "
    "measures. As of 2026-12-23, the maintainer has open pull requests to marlin (jkr78/marlin) and to libais "
    "(schwehr/libais), and keeps a fork of marlin with merged changes of their own. None of the pull requests is "
    "merged upstream. The benchmark measures released packages from PyPI, crates.io, and npm, so no result includes "
    "this work.</p>"
)

_METHOD_INTRO = (
    "<p>The benchmark runs by hand on one machine each quarter, with the latest version of each library. "
    "Each Python library runs in its own environment through a small adapter that uses its Python bindings. "
    "Each Node library runs through a Node harness that follows the same contract: it reads the same dataset and "
    "writes the same records. The compiled runs use a small C++ or Rust harness that calls the library directly.</p>"
    "<ul><li><b>Performance</b>: a fresh process pinned to one CPU. Parse uses the bulk path. Extract adds conversion. "
    "Latency is per line.</li>"
    "<li><b>Accuracy</b>: decoded fields against the exact values of a synthetic dataset.</li>"
    "<li><b>Completeness</b>: on datasets with no golden file, the share of the messages of a neutral reader that a "
    "library decodes, with the messages that it returns for invalid input counted separately. A message of a type "
    "that the library does not decode counts as missed.</li>"
    "<li><b>Robustness</b>: adversarial cases, each in a fresh parser, compared with the library's own result "
    "for the unbroken message.</li>"
    "<li><b>Capability</b>: derived from the accuracy and robustness results, plus library metadata.</li></ul>"
    "<p>An adapter converts a value only where the library documents its unit. It does not fix wrong output.</p>"
    "<p>Two input choices are measured apart. <b>Tags</b>: the line keeps its NMEA tag block (as-is), or the harness "
    "removes the tag block first (stripped). <b>Checksum</b>: the default of the library, or enforce or ignore when "
    "the library has the option. The harness strips tag blocks for libraries that do not read them, so the headline "
    "run of such a library uses the stripped line. Every headline run uses the checksum default. The scores, the "
    "capability tables, and the performance charts come from the headline runs. Performance for the other "
    'configurations is on the <a href="input.html">Input handling page</a>.</p>'
    "<p>Maintenance: the overview shows the latest stable release of each library and the days since that release. "
    "The data comes from the package registries (PyPI, crates.io, npm) at the run date. It ignores yanked and "
    "pre-releases. A release date reflects release practice as well as activity, so a library with no recent release "
    "can still be maintained.</p>"
)
_METHOD_SOFTWARE = (
    "<p>The pages use Bootstrap 5.3.9 (MIT License) for layout and Observable Plot 0.6.19 with D3 7.9.2 (ISC License) "
    "for charts. The site carries these files itself. A page loads no file from another host. "
    "The license texts are in the vendor folder.</p>"
)


def _copy_assets(out_dir: Path) -> None:
    vendor_out = out_dir / "vendor"
    vendor_out.mkdir(exist_ok=True)
    for source in VENDOR_DIR.iterdir():
        shutil.copyfile(source, vendor_out / source.name)
    for name in OWN_ASSETS:
        shutil.copyfile(ASSETS_DIR / name, out_dir / name)


def build_site(results_dir: Path, libraries_dir: Path, out_dir: Path) -> list[Path]:
    """Write the pages and their assets to `out_dir`. Return the pages written."""
    results = load_results(results_dir)
    libraries = load_libraries(libraries_dir)
    scores = library_score.score_all(results, _adapters(results, libraries))
    adapters = library_score.order_adapters(scores, libraries)
    charts = {href: ChartSet() for href, _ in PAGES}
    bodies = {
        "index.html": _overview(results, libraries, adapters, scores),
        "capability.html": _capability(results, libraries, adapters),
        "accuracy.html": _accuracy(results, adapters, charts["accuracy.html"], libraries),
        "robustness.html": _robustness(results, adapters, charts["robustness.html"], libraries),
        "binary.html": _binary(results, adapters, charts["binary.html"]),
        "performance.html": _performance(results, libraries, charts["performance.html"], adapters),
        "input.html": input_page.render(results, libraries, adapters, charts["input.html"]),
        "datasets.html": _datasets(results),
        "method.html": _method(),
    }
    from ais_bench.type_pages import INDEX_PAGE, type_pages

    labels = {adapter: _label(adapter, results) for adapter in adapters}
    type_bodies = type_pages(results["type_samples"], adapters, labels)
    bodies[INDEX_PAGE] = type_bodies[INDEX_PAGE][1]
    out_dir.mkdir(parents=True, exist_ok=True)
    _copy_assets(out_dir)
    written = []
    for href, title in PAGES:
        path = out_dir / href
        path.write_text(_page(title, bodies[href], href, f"Built from {results_dir.name}", charts[href]))
        written.append(path)
    for href, (title, body) in type_bodies.items():
        if href != INDEX_PAGE:
            path = out_dir / href
            path.write_text(_page(title, body, INDEX_PAGE, f"Built from {results_dir.name}", ChartSet()))
            written.append(path)
    return written


REQUIRED_KEYS = {
    "accuracy": {"types", "totals"},
    "robustness": {"mutations", "totals"},
    "perf": {
        "schema",
        "kind",
        "tool",
        "machine",
        "adapter",
        "library_version",
        "dataset",
        "parse",
        "extract",
    },
    "describe": {"lines", "messages", "message_counts"},
    "consensus": {"schema", "dataset", "visibility", "method", "messages", "field_values", "types"},
    "consensus-accuracy": {"schema", "run", "family", "dataset", "types", "totals", "by_tier"},
    "completeness": {
        "schema",
        "adapter",
        "dataset",
        "reference_count",
        "correct_decoded",
        "completeness",
        "missed",
        "overdecode",
        "records",
    },
}
MAINTENANCE_KEYS = {"package", "registry", "retrieved_at"}
MAINTENANCE_RELEASE_KEYS = {
    "benchmarked_version",
    "benchmarked_release_date",
    "latest_version",
    "latest_release_date",
    "releases_behind",
    "days_since_latest_release",
    "days_since_benchmarked_release",
}


def _validate_maintenance(path: Path) -> list[str]:
    from ais_bench.maintenance import SCHEMA_VERSION

    try:
        report = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        return [f"{path.name}: {error}"]
    if (
        report.get("schema") != SCHEMA_VERSION
        or not report.get("as_of")
        or not isinstance(report.get("libraries"), dict)
    ):
        return [f"{path.name}: needs schema {SCHEMA_VERSION}, as_of, and libraries"]
    problems = []
    for name, entry in report["libraries"].items():
        missing = MAINTENANCE_KEYS - set(entry)
        if "error" not in entry:
            missing |= MAINTENANCE_RELEASE_KEYS - set(entry)
        if missing:
            problems.append(f"{path.name}: {name} is missing keys {sorted(missing)}")
    return problems


DESCRIBE_KEYS = {
    "lines",
    "bytes",
    "messages",
    "duration_seconds",
    "messages_per_second",
    "message_counts",
    "multipart_message_share",
    "tag_block_line_share",
    "duplicate_message_share",
    "malformed_line_share",
    "non_ais_line_share",
    "orphan_fragment_share",
    "channel_share",
    "payload_chars",
    "distinct_vessels",
    "distinct_sources",
}


def _describe_leaks(name: str, report: dict) -> list[str]:
    """Flag a describe file that holds more than public aggregates: unknown keys or an unhidden small count."""
    problems = []
    extra = set(report) - DESCRIBE_KEYS
    if extra:
        problems.append(f"{name}: unexpected keys {sorted(extra)}")
    cells = [*report.get("message_counts", {}).values(), report.get("distinct_vessels"), report.get("distinct_sources")]
    if any(isinstance(cell, int) and not isinstance(cell, bool) and cell < MIN_PUBLIC_COUNT for cell in cells):
        problems.append(f"{name}: a count below {MIN_PUBLIC_COUNT} is not hidden")
    return problems


def _consensus_leaks(name: str, report: dict) -> list[str]:
    """A consensus result of a private dataset may hold counts only. Check it as the describe report is checked."""
    from ais_bench.score.consensus import OPEN_VISIBILITIES, allowed_words, check_no_values

    if report.get("visibility") in OPEN_VISIBILITIES:
        return []

    words = allowed_words(report)
    return [f"{name}: {problem}" for problem in check_no_values(report, words)]


def _validate_binary_pairs(name: str, report: dict) -> list[str]:
    """Check the optional `binary_pairs` and `name_extension` keys of an accuracy result."""
    problems = []
    pairs = report.get("binary_pairs")
    if pairs is not None:
        valid = isinstance(pairs, dict) and all(
            isinstance(by_pair, dict)
            and all(isinstance(counts, dict) and set(counts) <= set(PAIR_OUTCOMES) for counts in by_pair.values())
            for by_pair in pairs.values()
        )
        if not valid:
            problems.append(f"{name}: binary_pairs must map a type to DAC/FI pairs with outcome counts")
    extension = report.get("name_extension")
    if extension is not None and not (isinstance(extension, dict) and "with_extension" in extension):
        problems.append(f"{name}: name_extension needs with_extension")
    return problems


def _validate_extra_perf(filename: str, configuration: runs.Configuration, report: dict) -> list[str]:
    """An extra performance file must record the configuration that its name gives."""
    config = report.get("config", {})
    problems = []
    for key, value in (("tags", configuration.tags), ("checksum", configuration.checksum)):
        if config.get(key) != value:
            problems.append(f"{filename}: config.{key} is {config.get(key)!r}, and the name says {value!r}")
    return problems


def _validate_type_samples(path: Path) -> list[str]:
    try:
        document = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        return [f"{path.name}: {error}"]
    if not isinstance(document, dict) or {"schema", "dataset", "types"} - set(document):
        return [f"{path.name}: missing keys"]
    if document["dataset"] != "synthetic-v1":
        return [f"{path.name}: samples must come from the synthetic dataset"]
    return []


def validate_results(results_dir: Path) -> list[str]:
    """Return the problems in a results directory. An empty list means the site can build from it."""
    from ais_bench.perf import SCHEMA_VERSION

    problems = []
    paths = sorted(results_dir.glob("*.json"))
    if not paths:
        return [f"{results_dir}: no result files"]
    for path in paths:
        if path.name == "maintenance.json":
            problems += _validate_maintenance(path)
            continue
        if path.name == "type-samples.json":
            problems += _validate_type_samples(path)
            continue
        name = runs.parse_name(path.name)
        parts = path.name[: -len(".json")].split(".")
        if len(parts) == 2 and parts[1] == "consensus":
            key = "consensus"
        elif len(parts) == 3 and parts[1] == "consensus-accuracy":
            key = "consensus-accuracy"
        elif name:
            key = name.kind
        elif len(parts) == 2 and parts[1] == "describe":
            key = "describe"
        else:
            problems.append(f"{path.name}: unknown file name")
            continue
        try:
            report = json.loads(path.read_text())
        except json.JSONDecodeError as error:
            problems.append(f"{path.name}: {error}")
            continue
        missing = REQUIRED_KEYS[key] - set(report)
        if key == "describe":
            problems += _describe_leaks(path.name, report)
        if key in ("consensus", "consensus-accuracy") and not missing:
            problems += _consensus_leaks(path.name, report)
        if key == "accuracy" and not missing:
            problems += _validate_binary_pairs(path.name, report)
        if missing:
            problems.append(f"{path.name}: missing keys {sorted(missing)}")
        elif key == "perf" and (report["schema"] != SCHEMA_VERSION or report["kind"] != "performance"):
            problems.append(f"{path.name}: schema {report['schema']} or kind {report['kind']} is not supported")
        elif key == "perf" and name.configuration:
            problems += _validate_extra_perf(path.name, name.configuration, report)
    return problems
