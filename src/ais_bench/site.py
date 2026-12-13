"""Build the static results site from the result files of one run.

Result files in the results directory:

- `<adapter>.accuracy.json`, `<adapter>.robustness.json`
- `<adapter>.perf.<dataset>.json`
- `<adapter>.completeness.<dataset>.json` (optional, for datasets with no golden file)
- `<dataset>.describe.json`
- `maintenance.json` (optional)

Library metadata comes from `<libraries>/<adapter>.toml`. The site has no scripts and makes no external requests.
It carries its own fonts.
"""

from __future__ import annotations

import json
import re
import tomllib
from html import escape
from pathlib import Path

from ais_bench.charts import FALLBACK_COLOR, bar_chart, score_meter, stacked_chart
from ais_bench.describe import MIN_PUBLIC_COUNT
from ais_bench.generator.schema import MESSAGE_SCHEMAS
from ais_bench.message_types import message_type_link
from ais_bench.score import library_score
from ais_bench.score.completeness import MIN_BITS, TYPE_24_PART_A_MIN_BITS, TYPE_24_PART_B_MIN_BITS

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
    ("robustness.html", "Robustness"),
    ("performance.html", "Performance"),
    ("datasets.html", "Datasets"),
    ("method.html", "Method"),
]
FONTS_DIR = Path(__file__).parent / "site_fonts"
EVA_DIR = Path(__file__).parent / "site_assets" / "eva"
EVA_STYLESHEETS = (
    "evangelion",
    "evangelion-themes",
    "evangelion-charts",
    "evangelion-sync",
    "evangelion-meter",
    "evangelion-topbar",
)
REPOSITORY_URL = "https://github.com/skwash/ais-bench"
THEMES = {
    "original": {
        "attributes": 'data-theme="amber"',
        "faces": (
            ("Barlow Condensed", "barlow-condensed-700.woff2", "700"),
            ("League Gothic", "league-gothic.woff2", "400"),
            ("Newsreader", "newsreader.woff2", "200 800"),
            ("Share Tech Mono", "share-tech-mono.woff2", "400"),
        ),
        "licenses": ("OFL-barlowcondensed.txt", "OFL-leaguegothic.txt", "OFL-newsreader.txt", "OFL-sharetechmono.txt"),
        "variables": (
            '--eva-telop:"Barlow Condensed","Arial Narrow",sans-serif;'
            '--eva-display:"League Gothic",Impact,sans-serif;--eva-serif:Newsreader,Georgia,serif;'
            '--eva-mono:"Share Tech Mono",ui-monospace,monospace;--eva-mincho:Newsreader,Georgia,serif'
        ),
        "extra": (
            ".eu-shell h1{font:400 3rem/1.1 var(--eva-display);letter-spacing:.06em;text-transform:uppercase;"
            "color:var(--eu-accent);text-shadow:var(--eu-glow)}"
        ),
    },
    "modern": {
        "attributes": 'data-theme="modern" data-fui=""',
        "faces": (("Geist", "geist.woff2", "400 700"), ("Geist Mono", "geist-mono.woff2", "400 700")),
        "licenses": ("OFL-geist.txt", "OFL-geistmono.txt"),
        "variables": (
            '--eva-geist:Geist,ui-sans-serif,system-ui,sans-serif;--eva-geist-mono:"Geist Mono",ui-monospace,monospace'
        ),
        "extra": ".eu-shell h1{font:600 2.25rem/1.2 var(--eva-geist);letter-spacing:-.02em;color:var(--eu-ink)}",
    },
}
DEFAULT_THEME = "modern"


def _font_css(theme: str) -> str:
    return "".join(
        f'@font-face{{font-family:"{family}";src:url(fonts/{name}) format("woff2");font-weight:{weight};'
        "font-display:swap}\n"
        for family, name, weight in THEMES[theme]["faces"]
    )


BASE_STYLE = """
body{margin:0}
.eu-shell,.eu-shell *{box-sizing:border-box}
.eu-shell{--eu-header-h:52px}
.page{width:100%;max-width:78rem;margin:0 auto;padding:1rem 1.5rem 3rem}
.eu-shell h2{font:700 .95rem var(--eva-telop);letter-spacing:.08em;text-transform:uppercase;color:var(--eu-accent);
border-bottom:1px solid var(--eu-border-soft);padding-bottom:.25rem;margin-top:2rem}
.eu-shell h1{margin:1.5rem 0 .5rem}
.eu-shell p,.eu-shell li{font-family:var(--eva-serif);line-height:1.65}
.eu-shell a{color:var(--eu-accent)}
@media (max-width:1023px){.eu-shell .eu-top-nav{display:inline-flex;flex-wrap:wrap}
.eu-shell .eu-topbar-inner{flex-wrap:wrap;padding:6px 14px}}
.eu-table-wrap{margin:1rem 0}
.eu-table th:not(:first-child),.eu-table td:not(:first-child){text-align:right}
.eu-table td{font-variant-numeric:tabular-nums}
.eu-table .eu-badge{white-space:normal;text-align:right}
.tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));border:1.5px solid var(--eu-border);margin:1rem 0}
.tiles h3{grid-column:1/-1;margin:0;padding:.4rem .75rem;font:700 .8rem var(--eva-telop);letter-spacing:.08em;
text-transform:uppercase;border-bottom:1px solid var(--eu-border-soft)}
.alert-box{border:1.5px solid var(--eu-alert);box-shadow:var(--eu-alert-glow);padding:.5rem 1rem;margin:1rem 0}
.chart{margin:1rem 0;max-width:46rem}
.chart figcaption{font:700 .8rem var(--eva-telop);letter-spacing:.08em;text-transform:uppercase;color:var(--eu-accent);
margin-bottom:.5rem}
.chart .eu-mtr{margin-bottom:.6rem}
.chart .eu-prog-head{gap:.75rem}
.chart .eu-field-label{min-width:0;overflow-wrap:anywhere}
.chart .eu-mtr-val{flex:none}
.chart-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,30rem),1fr));gap:0 1.5rem}
.chart-grid .chart{max-width:none;min-width:0}
.eu-shell [id]{scroll-margin-top:calc(var(--eu-header-h) + 5rem)}
.toc{border:1.5px solid var(--eu-border);padding:.5rem 1rem;margin:1rem 0}
.toc-title{margin:0;font:700 .8rem var(--eva-telop);letter-spacing:.08em;text-transform:uppercase}
.toc ul{list-style:none;margin:.3rem 0 0;padding:0}
.toc .toc-sub{display:flex;flex-wrap:wrap;gap:0 1.25rem;padding-left:1rem;margin:0 0 .4rem}
.toc li{margin:0;line-height:1.5}
.stack{display:flex;gap:2px;background:transparent}
.stack-segment{display:block;height:100%}
.legend{display:flex;flex-wrap:wrap;gap:1rem;font:400 .8rem var(--eva-mono)}
.legend-item i{display:inline-block;width:.7rem;height:.7rem;margin-right:.4rem;vertical-align:-1px}
.note{color:var(--eu-muted);font-size:.9em}
.eu-table-wrap{overflow-x:auto}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,26rem),1fr));gap:1rem;margin:1rem 0}
.card{border:1.5px solid var(--eu-border);padding:.5rem 1rem 1rem;min-width:0;overflow-wrap:anywhere}
.card h3{margin:.5rem 0;font:700 .9rem var(--eva-telop);letter-spacing:.08em;text-transform:uppercase}
.card .eu-mtr{margin-top:.8rem}
.card p{margin:.2rem 0;font-size:.9rem;line-height:1.45}
.card .raise{color:var(--eu-muted)}
details{margin:1rem 0}
summary{cursor:pointer;font:700 .8rem var(--eva-telop);letter-spacing:.08em;text-transform:uppercase}
"""


def _style(theme: str) -> str:
    spec = THEMES[theme]
    return f".eva-root{{{spec['variables']}}}\n" + _font_css(theme) + BASE_STYLE + spec["extra"]


def load_results(results_dir: Path) -> dict:
    """Group the result files by kind. Missing files leave their entries out."""
    results: dict = {
        "accuracy": {},
        "robustness": {},
        "perf": {},
        "describe": {},
        "maintenance": {},
        "completeness": {},
    }
    for path in sorted(results_dir.glob("*.json")):
        stem = path.name[: -len(".json")]
        parts = stem.split(".")
        if len(parts) == 2 and parts[1] in ("accuracy", "robustness"):
            results[parts[1]][parts[0]] = json.loads(path.read_text())
        elif len(parts) == 3 and parts[1] in ("perf", "completeness"):
            results[parts[1]].setdefault(parts[2], {})[parts[0]] = json.loads(path.read_text())
        elif stem == "maintenance":
            results["maintenance"] = json.loads(path.read_text())
        elif len(parts) == 2 and parts[1] == "describe":
            results["describe"][parts[0]] = json.loads(path.read_text())
    return results


def load_libraries(libraries_dir: Path) -> dict[str, dict]:
    return {path.stem: tomllib.loads(path.read_text()) for path in sorted(libraries_dir.glob("*.toml"))}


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


def _page(title: str, body: str, current: str, generated_from: str, theme: str) -> str:
    nav = "".join(
        f'<a class="eu-top-nav-btn"{" data-active=true aria-current=page" if href == current else ""} href="{href}">'
        f"{escape(name)}</a>"
        for href, name in PAGES
    )
    sheets = "".join(f'<link rel="stylesheet" href="eva/{name}.css">' for name in EVA_STYLESHEETS)
    return (
        "<!doctype html><html lang=en><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>{escape(title)} - AIS Bench</title>{sheets}<style>{_style(theme)}</style>"
        f'<div class="eva-root"><div class="eu-shell" {THEMES[theme]["attributes"]} data-halation="on">'
        '<header class="eu-topbar"><div class="eu-topbar-inner">'
        '<a class="eu-brand" aria-label="AIS Bench home" href="index.html">'
        '<span class="eu-brand-name">AIS BENCH</span></a>'
        f'<nav class="eu-top-nav" aria-label="Sections">{nav}</nav>'
        f'<div class="eu-top-right"><a class="eu-top-nav-btn" href="{REPOSITORY_URL}">GitHub</a></div>'
        f'</div></header><main class="page"><h1>{escape(title)}</h1>{body}'
        f'<p class="note">{escape(generated_from)}</p></main></div></div></html>'
    )


BADGE_VARIANTS = {"full": "mint", "partial": "amber", "none": "emergency"}


def _table(header: list[str], rows: list[list[str]], classes: list[list[str]] | None = None, table_id: str = "") -> str:
    head = "".join(f"<th>{escape(h)}</th>" for h in header)
    body = []
    for index, row in enumerate(rows):
        cells = []
        for column, cell in enumerate(row):
            css = classes[index][column] if classes and classes[index][column] else ""
            if css:
                cell = f'<span class="eu-badge" data-variant="{BADGE_VARIANTS[css]}">{cell}</span>'
            cells.append(f"<td>{cell}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    anchor = f' id="{table_id}"' if table_id else ""
    return f'<div class="eu-table-wrap"{anchor}><table class="eu-table"><tr>{head}</tr>{"".join(body)}</table></div>'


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


def _crash_notes(results: dict, adapters: list[str]) -> str:
    """Name each library that ended the process, with the message types that caused it."""
    items = []
    for adapter in adapters:
        crashes = results["accuracy"].get(adapter, {}).get("crash_lines", [])
        if not crashes:
            continue
        kinds: dict[str, int] = {}
        for crash in crashes:
            name = crash.get("layout") or f"type {crash['message_type']}"
            kinds[name] = kinds.get(name, 0) + 1
        causes = ", ".join(f"{name} ({count})" for name, count in sorted(kinds.items()))
        items.append(
            f"<li><b>{_label(adapter, results)}</b> ended the whole process {len(crashes)} "
            f"time{'s' if len(crashes) != 1 else ''} while it decoded the synthetic dataset. "
            f"Messages: {escape(causes)}. "
            "The benchmark restarts the library after the next line. A multipart message in progress at that point is "
            "reported as missing.</li>"
        )
    if not items:
        return ""
    return (
        '<div class="alert-box"><div class="eu-sync-plate eu-sync-part" data-tone="alert" role="status">'
        "PROCESS CRASHES</div><p>A crash in a library takes down the application that uses it. "
        "No exception can catch it.</p><ul>" + "".join(items) + "</ul></div>"
    )


def _tile(label: str, value: str, unit: str = "", caption: str = "", tone: str = "default") -> str:
    return (
        f'<div class="eu-sync-ro eu-sync-part" data-tone="{tone}"><span class="eu-sync-ro-k">{escape(label)}</span>'
        f'<span class="eu-sync-ro-v" data-bloom="text"><b>{escape(value)}</b><small>{escape(unit)}</small></span>'
        f'<span class="eu-sync-ro-sub">{escape(caption)}</span></div>'
    )


def _readouts(adapter: str, results: dict) -> str:
    """Four headline numbers for one library. A number that has no result is left out."""
    datasets = sorted(results["perf"], key=lambda name: (name != "synthetic-v1", name))
    perf = next((results["perf"][d][adapter] for d in datasets if adapter in results["perf"][d]), None)
    accuracy = results["accuracy"].get(adapter, {}).get("totals")
    robustness = results["robustness"].get(adapter, {}).get("totals")
    tiles = []
    if perf:
        speed = perf["parse"]["messages_per_second"]["median"]
        tiles.append(_tile("Parse", f"{speed / 1000:,.0f}", "k msg/s", perf["dataset"]["id"]))
    if accuracy:
        scored = accuracy["field_correct"] + accuracy["field_wrong"] + accuracy["field_absent"]
        tiles.append(_tile("Fields correct", f"{accuracy['field_correct'] / scored:.1%}", "", "of scored fields"))
        crashes = accuracy.get("crashes", 0)
        tiles.append(_tile("Crashes", f"{crashes}", "", "process ended", "alert" if crashes else "ok"))
    if robustness:
        total = sum(robustness.values())
        bad = sum(n for o, n in robustness.items() if o in BAD_OUTCOMES)
        tiles.append(
            _tile("Robustness failures", f"{bad}", f"of {total:,}", "adversarial cases", "warn" if bad else "ok")
        )
    return f'<div class="tiles"><h3>{_label(adapter, results)}</h3>{"".join(tiles)}</div>' if tiles else ""


def _variant_notes(libraries: dict, adapters: list[str]) -> str:
    items = [
        f"<li><b>{escape(a)}</b>: {escape(libraries[a]['note'])}</li>"
        for a in adapters
        if libraries.get(a, {}).get("variant_of") and libraries[a].get("note")
    ]
    return f'<p>Harness variants:</p><ul class="note">{"".join(items)}</ul>' if items else ""


def _release_cells(adapter: str, libraries: dict, results: dict) -> list[str]:
    """Latest release and its age. A variant shows the entry of its base library."""
    entries = results["maintenance"].get("libraries", {})
    entry = entries.get(libraries.get(adapter, {}).get("variant_of", adapter))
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
    cards = []
    for adapter in adapters:
        entry = scores[adapter]
        color = libraries.get(adapter, {}).get("color", FALLBACK_COLOR)
        label = _label(adapter, results)
        if entry["variant"]:
            label += f' <span class="note">({escape(entry["variant"])})</span>'
        blocks = []
        for category in library_score.CATEGORIES:
            result = entry["categories"][category]
            text = f'<p class="why">{escape(result["why"])}</p>'
            if result["raise"]:
                text += f'<p class="raise">To raise it: {escape(result["raise"])}</p>'
            blocks.append(score_meter(library_score.CATEGORY_LABELS[category], result["score"], color) + text)
        cards.append(f'<section class="card"><h3>{label}</h3>{"".join(blocks)}</section>')
    return (
        "<h2>Scores</h2>"
        "<p>Each score runs from 0 to 100. The Method page gives the formula of each category. "
        f"Score version {library_score.SCORE_VERSION}. A category with no input in this run shows n/a. "
        "Variants and native harness runs have their own cards. The as-is library runs are the headline results.</p>"
        f'<div class="cards">{"".join(cards)}</div>'
    )


def _overview(results: dict, libraries: dict, adapters: list[str], scores: dict | None = None) -> str:
    rows = []
    for adapter in adapters:
        meta = libraries.get(adapter, {})
        link = (
            f'<a href="{escape(meta["homepage"])}">{escape(adapter)}</a>' if meta.get("homepage") else escape(adapter)
        )
        if meta.get("variant_of"):
            link += f' <span class="note">(variant of {escape(meta["variant_of"])})</span>'
        rows.append(
            [
                link,
                escape(_version(adapter, results)),
                escape(meta.get("license", "")),
                escape(meta.get("language", "")),
                escape(meta.get("implementation", "")),
                *_release_cells(adapter, libraries, results),
            ]
        )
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
        + _crash_notes(results, adapters)
        + (_score_cards(scores, libraries, results, adapters) if scores else "")
        + "".join(_readouts(a, results) for a in adapters)
        + _table(
            ["Library", "Version", "License", "Language", "Implementation", "Latest release", "Days since release"],
            rows,
        )
        + _maintenance_note(results)
        + _variant_notes(libraries, adapters)
        + run
    )


def _capability(results: dict, libraries: dict, adapters: list[str]) -> str:
    meta_rows = [[_label(a, results), escape(libraries.get(a, {}).get("api_style", ""))] for a in adapters]
    out = ["<h2>Interface</h2>", _table(["Library", "API style"], meta_rows)]
    checks = []
    for adapter in adapters:
        cell = results["robustness"].get(adapter, {}).get("mutations", {}).get("bad_checksum")
        if cell is None:
            checks.append(("", ""))
        elif set(cell["outcomes"]) == {"ok"}:
            checks.append(("full", "rejects"))
        else:
            checks.append(("none", "accepts some"))
    out += [
        "<h2>Checksum validation</h2>",
        _table(
            ["Check"] + [_label(a, results) for a in adapters],
            [["Rejects a bad checksum"] + [c[1] for c in checks]],
            [[""] + [c[0] for c in checks]],
        ),
    ]
    types = sorted(MESSAGE_SCHEMAS)
    rows, classes = [], []
    for type_id in types:
        row, css = [message_type_link(type_id)], [""]
        for adapter in adapters:
            stats = results["accuracy"].get(adapter, {}).get("types", {}).get(str(type_id))
            cls, label = type_support(stats) if stats else ("", "not measured")
            row.append(escape(label))
            css.append(cls)
        rows.append(row)
        classes.append(css)
    out += [
        "<h2>Message types</h2>",
        '<p class="note">From the synthetic dataset. "full" means every message decoded '
        "with every field present and correct. Other cells show what is missing.</p>",
        _table(["Type"] + [_label(a, results) for a in adapters], rows, classes),
    ]
    return "".join(out)


def _accuracy(results: dict, adapters: list[str]) -> str:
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
                f"{totals['field_correct'] / scored:.2%}" if scored else "",
                f"{totals['field_wrong']:,}",
                f"{totals['field_absent']:,}",
            ]
        )
    present = [a for a in adapters if results["accuracy"].get(a, {}).get("totals")]
    chart = stacked_chart(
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
        _crash_notes(results, adapters)
        + chart
        + "<p>Each decoded field is compared with the exact value that the generator encoded. "
        "A value is correct within a quarter of the wire resolution. "
        'The "absent" column counts fields that the library does not return.</p>'
        + _table(
            ["Library", "Messages decoded", "Unsupported", "Errors", "Crashes", "Fields correct", "Wrong", "Absent"],
            rows,
        )
        + _completeness(results, adapters)
    )


def _completeness(results: dict, adapters: list[str]) -> str:
    out = []
    for dataset in sorted(results["completeness"]):
        reports = results["completeness"][dataset]
        rows = []
        for adapter in (a for a in adapters if a in reports):
            report = reports[a := adapter]
            skipped = report["out_of_scope_count"]
            rows.append(
                [
                    _label(a, results),
                    f"{report['reference_count']:,}",
                    f"{report['correct_decoded']:,}",
                    f"{report['completeness']:.2%}",
                    f"{report['missed']:,}",
                    f"{report['overdecode']['total']:,}",
                    f"{report['overdecode']['bad_checksum']:,}",
                    f"{skipped:,}",
                    f"{report['records']:,}",
                ]
            )
        if rows:
            out.append(
                f"<h3>{escape(dataset)}</h3>"
                + _table(
                    [
                        "Library",
                        "Reference",
                        "Decoded correctly",
                        "Completeness",
                        "Missed",
                        "Overdecode",
                        "of which bad checksum",
                        "Out of scope",
                        "Raw records",
                    ],
                    rows,
                )
            )
    if not out:
        return ""
    return (
        "<h2>Completeness</h2>"
        "<p>These datasets have no golden file. A neutral reader finds the reference: the messages with a valid "
        "checksum and all fragments. A library decodes a message correctly when it returns a message at the line "
        "of the last fragment. Completeness is the decoded share of the reference. "
        "Overdecode counts the messages that a library returns for lines that are not in the reference. "
        "The two values are separate. Overdecode does not raise or lower completeness.</p>"
        "<p>A message type is out of scope for a library when the library decoded none of that type in the "
        "synthetic dataset. The reference column does not count these messages. "
        "Raw records is the number of records that the library returned, errors and unsupported types included. "
        "It is not a quality measure. The site shows counts only.</p>" + "".join(out)
    )


def _robustness(results: dict, adapters: list[str]) -> str:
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
    chart = stacked_chart(
        "Adversarial cases by outcome",
        [(a, [(o, results["robustness"][a]["totals"].get(o, 0)) for o in OUTCOME_ORDER]) for a in present],
    )
    return (
        chart + "<p>Each case breaks one valid message in one known way. A fresh parser handles each case. "
        "The result is compared with what the same library returns for the unbroken message. "
        "A crash means that the library ended the process. A hang means that it did not return in time.</p>"
        + _table(["Library"] + outcomes, summary)
        + "<h2>Failures by mutation</h2>"
        + _table(["Mutation", "Expected"] + [_label(a, results) for a in present], rows, classes)
    )


BINARY_TYPES = (8, 6)
PAIR_OUTCOMES = ("decoded", "unsupported", "error", "dropped", "crash", "wrong_type")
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


def _binary_pair_section(type_id: int, results: dict, present: list[str]) -> str:
    title = f"Type {type_id}"
    with_pairs = [a for a in present if _pairs(results["accuracy"][a], type_id)]
    if not with_pairs:
        return (
            f'<h3>{title}</h3><p class="note">Not in this run: the accuracy results have no DAC and FI breakdown.</p>'
        )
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
    chart = stacked_chart(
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
        f"<h3>{title}</h3>"
        f"<p>synthetic-v1 holds {len(order)} DAC and FI pairs of type {type_id}: DAC {_join_numbers(dacs)}, "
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
        "<h3>Type 21 name extension</h3>"
        "<p>The extension holds the last characters of a long aid-to-navigation name. A library can decode it into its "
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
            completeness_rows.append(
                [
                    _label(adapter, results),
                    escape(dataset),
                    f"{report['completeness']:.2%}",
                    f"{report['missed']:,}",
                    f"{report['overdecode']['other']:,}" if "other" in report["overdecode"] else "",
                ]
            )
    out = [
        "<h3>Short payloads and bit counts</h3>",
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
    out.append("<h3>Completeness on datasets with no golden file</h3>")
    if completeness_rows:
        out.append(
            "<p>Completeness is the share of reference messages that the library decodes. Other overdecode counts "
            "the messages that the library returns for a line with a payload shorter than the rule allows.</p>"
            + _table(["Library", "Dataset", "Completeness", "Missed", "Overdecode (other)"], completeness_rows)
        )
    else:
        out.append('<p class="note">Not in this run: no completeness result for the public or private datasets.</p>')
    return "".join(out)


def _binary(results: dict, adapters: list[str]) -> str:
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
        + "<h2>Binary messages by DAC and FI</h2>"
        + "".join(_binary_pair_section(t, results, present) for t in BINARY_TYPES)
        + "<h2>Name extension and payload length</h2>"
        + _name_extension_section(results, present)
        + _short_payload_section(results, present)
    )


PRIVATE_VISIBILITIES = ("private", "private-results")


def _visibility(results: dict, dataset: str) -> str:
    """Return the visibility that the perf reports of a dataset record, or an empty string."""
    for report in results["perf"].get(dataset, {}).values():
        return report["dataset"].get("visibility", "")
    return ""


def _decoded_nothing(report: dict) -> bool:
    return report["parse"]["messages"] == 0


def _stripped_sibling(adapter: str, reports: dict, libraries: dict) -> str | None:
    """Return the variant of a library that has a perf report in `reports`, or None."""
    for other in sorted(reports):
        if libraries.get(other, {}).get("variant_of") == adapter:
            return other
    return None


def _none_decoded_note(dataset: str, zero: list[str], reports: dict, libraries: dict) -> str:
    """Explain the runs that decoded nothing, when a variant of the library shows the result on stripped input."""
    explained = [a for a in zero if _stripped_sibling(a, reports, libraries)]
    if not explained:
        return ""
    names = ", ".join(escape(a) for a in explained)
    variants = ", ".join(escape(_stripped_sibling(a, reports, libraries) or "") for a in explained)
    return (
        f'<p class="note">None decoded: {names}. These libraries do not read tag blocks. '
        f"Every line in {escape(dataset)} has a tag block. "
        f"The run of each variant ({variants}) shows the result on input without tag blocks.</p>"
    )


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _contents(entries: list[tuple[str, str, list[tuple[str, str]]]]) -> str:
    """List each section with anchors to its subsections. An entry is (id, title, [(id, label)])."""
    items = "".join(
        f'<li><a href="#{section_id}">{escape(title)}</a><ul class="toc-sub">'
        + "".join(f'<li><a href="#{sub_id}">{escape(label)}</a></li>' for sub_id, label in subsections)
        + "</ul></li>"
        for section_id, title, subsections in entries
    )
    return f'<nav class="toc" aria-label="Contents"><p class="toc-title">Contents</p><ul>{items}</ul></nav>'


def _performance(results: dict, libraries: dict, order: list[str] | None = None) -> str:
    rank = {a: i for i, a in enumerate(order or [])}
    out = []
    entries = []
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
        zero = [a for a in adapters if _decoded_nothing(reports[a])]
        top = max(r["parse"]["messages_per_second"]["median"] for r in reports.values()) or 1.0
        rows = []
        for adapter in adapters:
            r = reports[adapter]
            parse = r["parse"]["messages_per_second"]["median"]
            nothing = adapter in zero
            rows.append(
                [
                    _label(adapter, {"perf": {dataset: reports}}),
                    "none decoded"
                    if nothing
                    else f'{parse:,.0f} <span class="bar" style="width:{parse / top * 10:.1f}rem"></span>',
                    "none decoded" if nothing else f"{r['extract']['messages_per_second']['median']:,.0f}",
                    "none decoded" if nothing else f"{r['parse']['messages']:,}",
                    f"{r['latency']['p50_us']:.2f} / {r['latency']['p99_us']:.2f}"
                    if r.get("latency", {}).get("samples")
                    else "n/a",
                    f"{r['import']['seconds']['median'] * 1000:.0f}" if "import" in r else "n/a",
                    f"{r['memory']['peak_rss_after_parse_mb']:.0f}",
                ]
            )
        colors = {a: libraries.get(a, {}).get("color", FALLBACK_COLOR) for a in adapters}
        charts = ""
        base = f"perf-{_slug(dataset)}"
        subsections = []
        for mode, name in (("parse", "Parse"), ("extract", "Extract")):
            chart_rows = [
                (
                    a,
                    reports[a][mode]["messages_per_second"]["median"],
                    colors[a],
                    f"{reports[a][mode]['messages_per_second']['median']:,.0f}",
                )
                for a in adapters
                if a not in zero
            ]
            if chart_rows:
                charts += bar_chart(f"{name} throughput", "messages/s", chart_rows, f"{base}-{mode}")
                subsections.append((f"{base}-{mode}", f"{name} throughput"))
        if charts:
            charts = f'<div class="chart-grid">{charts}</div>'
        subsections.append((f"{base}-table", "Results table"))
        notes = _none_decoded_note(dataset, zero, reports, libraries)
        if notes:
            notes = notes.replace("<p ", f'<p id="{base}-notes" ', 1)
            subsections.append((f"{base}-notes", "None decoded"))
        title = f"{dataset} (private dataset)" if private else dataset
        entries.append((base, title, subsections))
        out.append(
            f'<h2 id="{base}">{escape(title)}</h2>'
            + private
            + charts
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
            )
            + notes
        )
    note = (
        '<p class="note">Parse is each library\'s bulk path. Extract adds the conversion to common fields. '
        "marlin objects and aisparser results are lazy, and the other libraries decode all fields at once, "
        "so compare extract for equal work. "
        "Libraries can decode different numbers of messages from the same input.</p>"
    )
    return note + (_contents(entries) if entries else "") + "".join(out)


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
    rows += [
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
    return f"<p>Aggregate statistics only. A count below 10 shows as &lt;10.{note}</p>" + _table(
        ["Statistic"] + [escape(n) for n in names], rows
    )


def _method() -> str:
    scoring = library_score
    return (
        _METHOD_INTRO + "<h2>Scores</h2>"
        f"<p>Score version {scoring.SCORE_VERSION}. Each library gets six scores from 0 to 100. A category with "
        f"no input in "
        "the run shows n/a, and its why line says what is missing. A change to a formula or a constant raises the "
        "score version.</p><ul>"
        "<li><b>Accuracy</b>: correct fields divided by the scored fields (correct, wrong, and absent) of the "
        "synthetic "
        "dataset, times 100. A field of a message that the library did not decode is not scored here.</li>"
        "<li><b>Completeness</b>: the mean over datasets. For the synthetic dataset: decoded messages divided "
        "by golden "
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
        "is the best run on the same dataset, native harnesses included. A run at 1/"
        f"{10**scoring.PERFORMANCE_DECADES:,} of the fastest rate or slower gets 0, and so does a run that "
        f"decoded nothing. "
        "The score is the mean over the modes and datasets.</li>"
        f"<li><b>Maintenance</b>: 100 when the latest release is {scoring.MAINTENANCE_FRESH_DAYS} days old or "
        f"newer, falling in a "
        f"straight line to 0 at {scoring.MAINTENANCE_STALE_DAYS} days. Each release behind the benchmarked "
        f"version takes "
        f"{scoring.MAINTENANCE_POINTS_PER_RELEASE_BEHIND} points off.</li></ul>"
        "<p>The why line of a category states the numbers behind its score. The line that says what would "
        "raise a score "
        f"names the {scoring.LISTED_CONTRIBUTORS} largest losses. Variants and native harness runs have their "
        f"own scores and "
        "are marked. The as-is library runs are the headline results.</p>"
        "<p>The site also computes an internal overall score for each run: the mean of the available category scores, "
        "with equal weights. The site never shows it. It only sets the order of the libraries on every page, highest "
        "first, with ties in alphabetical order. The color of a library does not depend on that order.</p>"
        "<p>Message type numbers link to the USCG Navigation Center (navcen.uscg.gov). The Navigation Center has one "
        "page for each of a few message groups, so several types share a link. The other types link to its list of "
        "all AIS messages.</p>" + _METHOD_STYLE
    )


_METHOD_INTRO = (
    "<p>The benchmark runs by hand on one machine each quarter, with the latest version of each library. "
    "Each Python library runs in its own environment through a small adapter that uses its Python bindings. "
    "Each Node library runs through a Node harness that follows the same contract: it reads the same dataset and "
    "writes the same records.</p>"
    "<ul><li><b>Performance</b>: a fresh process pinned to one CPU. Parse uses the bulk path. Extract adds conversion. "
    "Latency is per line.</li>"
    "<li><b>Accuracy</b>: decoded fields against the exact values of a synthetic dataset.</li>"
    "<li><b>Completeness</b>: on datasets with no golden file, the share of the messages of a neutral reader that a "
    "library decodes, with the messages that it returns for invalid input counted separately.</li>"
    "<li><b>Robustness</b>: adversarial cases, each in a fresh parser, compared with the library's own result "
    "for the unbroken message.</li>"
    "<li><b>Capability</b>: derived from the accuracy and robustness results, plus library metadata.</li></ul>"
    "<p>An adapter converts a value only where the library documents its unit. It does not fix wrong output.</p>"
    "<p>Maintenance: the overview shows the latest stable release of each library and the days since that release. "
    "The data comes from the package registries (PyPI, crates.io, npm) at the run date. It ignores yanked and "
    "pre-releases. A release date reflects release practice as well as activity, so a library with no recent release "
    "can still be maintained. A variant uses the entry of its base library.</p>"
)
_METHOD_STYLE = (
    '<p class="note">The visual style uses the Original theme and the stylesheets of '
    '<a href="https://www.ff.bio/ui/evangelion">Evangelion UI</a> (MIT license). '
    "Fonts: Barlow Condensed, League Gothic, Newsreader, and Share Tech Mono, under the SIL Open Font License. "
    "The license texts are in the fonts folder.</p>"
)


def build_site(results_dir: Path, libraries_dir: Path, out_dir: Path, theme: str = DEFAULT_THEME) -> list[Path]:
    """Write the pages to `out_dir`. Return the files written."""
    results = load_results(results_dir)
    libraries = load_libraries(libraries_dir)
    scores = library_score.score_all(results, libraries, _adapters(results, libraries))
    adapters = library_score.order_adapters(scores)
    bodies = {
        "index.html": _overview(results, libraries, adapters, scores),
        "capability.html": _capability(results, libraries, adapters),
        "accuracy.html": _accuracy(results, adapters),
        "robustness.html": _robustness(results, adapters),
        "binary.html": _binary(results, adapters),
        "performance.html": _performance(results, libraries, adapters),
        "datasets.html": _datasets(results),
        "method.html": _method(),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    fonts_out = out_dir / "fonts"
    fonts_out.mkdir(exist_ok=True)
    eva_out = out_dir / "eva"
    eva_out.mkdir(exist_ok=True)
    for sheet in EVA_DIR.iterdir():
        (eva_out / sheet.name).write_bytes(sheet.read_bytes())
    spec = THEMES[theme]
    for name in [face[1] for face in spec["faces"]] + list(spec["licenses"]):
        (fonts_out / name).write_bytes((FONTS_DIR / name).read_bytes())
    written = []
    for href, title in PAGES:
        path = out_dir / href
        path.write_text(_page(title, bodies[href], href, f"Built from {results_dir.name}", theme))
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
        parts = path.name[: -len(".json")].split(".")
        kind = parts[1] if len(parts) >= 2 else ""
        if kind in ("perf", "completeness") and len(parts) == 3:
            key = kind
        elif kind in ("accuracy", "robustness", "describe") and len(parts) == 2:
            key = kind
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
        if key == "accuracy" and not missing:
            problems += _validate_binary_pairs(path.name, report)
        if missing:
            problems.append(f"{path.name}: missing keys {sorted(missing)}")
        elif key == "perf" and (report["schema"] != SCHEMA_VERSION or report["kind"] != "performance"):
            problems.append(f"{path.name}: schema {report['schema']} or kind {report['kind']} is not supported")
    return problems
