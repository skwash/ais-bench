"""Build the static results site from the result files of one run.

Result files in the results directory:

- `<adapter>.accuracy.json`, `<adapter>.robustness.json`
- `<adapter>.perf.<dataset>.json`
- `<dataset>.describe.json`

Library metadata comes from `<libraries>/<adapter>.toml`. The site has no scripts and no external files.
"""

from __future__ import annotations

import json
import tomllib
from html import escape
from pathlib import Path

from ais_bench.generator.schema import MESSAGE_SCHEMAS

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
    ("robustness.html", "Robustness"),
    ("performance.html", "Performance"),
    ("datasets.html", "Datasets"),
    ("method.html", "Method"),
]
STYLE = """
:root{--bg:#060405;--surface:#0b0607;--surface-2:#12090a;--accent:#f08724;--border:rgba(240,135,36,.5);
--border-soft:rgba(240,135,36,.24);--ink:#f4e8dc;--muted:rgba(244,232,220,.62);--mint:#5ee39b;--alert:#e31c18;
--glow:0 0 12px rgba(240,135,36,.42);
--mono:ui-monospace,"Share Tech Mono","SFMono-Regular",Menlo,Consolas,monospace;
--label:"Barlow Condensed","Arial Narrow",Arial,sans-serif;
--serif:Newsreader,Georgia,serif}
body{font:15px/1.65 var(--serif);max-width:78rem;margin:0 auto;padding:1rem 1.5rem;
background:var(--bg);color:var(--ink)}
h1{font:400 2.75rem/1.1 Impact,"League Gothic","Arial Narrow",sans-serif;letter-spacing:.06em;text-transform:uppercase;
color:var(--accent);text-shadow:var(--glow);margin:1.5rem 0 .5rem}
h2{font:700 .9rem var(--label);letter-spacing:.08em;text-transform:uppercase;color:var(--accent);
border-bottom:1px solid var(--border-soft);padding-bottom:.25rem;margin-top:2rem}
a{color:var(--accent)}code{font-family:var(--mono)}
nav{border-bottom:1px solid var(--border);padding-bottom:.5rem}
nav a{margin-right:1.25rem;font:700 .8rem var(--label);letter-spacing:.08em;text-transform:uppercase;
text-decoration:none}
nav a:hover{text-shadow:var(--glow)}
table{border-collapse:collapse;margin:1rem 0;background:var(--surface);font-family:var(--mono);
font-size:.85rem}
th,td{border:1px solid var(--border-soft);padding:.3rem .7rem;text-align:right;
font-variant-numeric:tabular-nums}
th{background:var(--surface-2);color:var(--accent);font:700 .75rem var(--label);
letter-spacing:.08em;text-transform:uppercase}
th:first-child,td:first-child{text-align:left}
.full{background:rgba(94,227,155,.12);color:var(--mint)}
.partial{background:rgba(240,135,36,.14);color:var(--accent)}
.none{background:rgba(227,28,24,.16);color:#ff6b66}
div.none{border:1px solid var(--alert);padding:.25rem 1rem;box-shadow:0 0 14px rgba(227,28,24,.35);color:var(--ink)}
.bar{background:var(--accent);box-shadow:var(--glow);height:.5rem;display:inline-block;vertical-align:middle;margin-left:.4rem}
.note{color:var(--muted);font-size:.9em}
"""


def load_results(results_dir: Path) -> dict:
    """Group the result files by kind. Missing files leave their entries out."""
    results: dict = {"accuracy": {}, "robustness": {}, "perf": {}, "describe": {}}
    for path in sorted(results_dir.glob("*.json")):
        stem = path.name[: -len(".json")]
        parts = stem.split(".")
        if len(parts) == 2 and parts[1] in ("accuracy", "robustness"):
            results[parts[1]][parts[0]] = json.loads(path.read_text())
        elif len(parts) == 3 and parts[1] == "perf":
            results["perf"].setdefault(parts[2], {})[parts[0]] = json.loads(path.read_text())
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
        parts.append(f"{decoded / golden:.0%} decoded")
    if wrong:
        parts.append("wrong: " + ", ".join(wrong))
    if absent:
        parts.append("absent: " + ", ".join(absent))
    return "partial", ", ".join(parts)


def _page(title: str, body: str, current: str, generated_from: str) -> str:
    nav = " ".join(f'<a href="{href}">{escape(name)}</a>' for href, name in PAGES)
    return (
        f"<!doctype html><html lang=en><meta charset=utf-8><title>{escape(title)} - AIS parser benchmark</title>"
        f"<style>{STYLE}</style><nav>{nav}</nav><h1>{escape(title)}</h1>{body}"
        f'<p class="note">{escape(generated_from)}</p></html>'
    )


def _table(header: list[str], rows: list[list[str]], classes: list[list[str]] | None = None) -> str:
    head = "".join(f"<th>{escape(h)}</th>" for h in header)
    body = []
    for index, row in enumerate(rows):
        cells = []
        for column, cell in enumerate(row):
            css = classes[index][column] if classes and classes[index][column] else ""
            cells.append(f'<td class="{css}">{cell}</td>' if css else f"<td>{cell}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f"<table><tr>{head}</tr>{''.join(body)}</table>"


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
        '<div class="none"><p><b>Process crashes.</b> A crash in a library takes down the application that uses it. '
        "No exception can catch it.</p><ul>" + "".join(items) + "</ul></div>"
    )


def _overview(results: dict, libraries: dict, adapters: list[str]) -> str:
    rows = []
    for adapter in adapters:
        meta = libraries.get(adapter, {})
        link = (
            f'<a href="{escape(meta["homepage"])}">{escape(adapter)}</a>' if meta.get("homepage") else escape(adapter)
        )
        rows.append(
            [
                link,
                escape(_version(adapter, results)),
                escape(meta.get("license", "")),
                escape(meta.get("implementation", "")),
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
        "It reports each metric separately and gives no combined score.</p>"
        + _crash_notes(results, adapters)
        + _table(["Library", "Version", "License", "Implementation"], rows)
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
        row, css = [str(type_id)], [""]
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
    return (
        _crash_notes(results, adapters)
        + "<p>Each decoded field is compared with the exact value that the generator encoded. "
        "A value is correct within a quarter of the wire resolution. "
        'The "absent" column counts fields that the library does not return.</p>'
        + _table(
            ["Library", "Messages decoded", "Unsupported", "Errors", "Crashes", "Fields correct", "Wrong", "Absent"],
            rows,
        )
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
    return (
        "<p>Each case breaks one valid message in one known way. A fresh parser handles each case. "
        "The result is compared with what the same library returns for the unbroken message. "
        "A crash means that the library ended the process. A hang means that it did not return in time.</p>"
        + _table(["Library"] + outcomes, summary)
        + "<h2>Failures by mutation</h2>"
        + _table(["Mutation", "Expected"] + [_label(a, results) for a in present], rows, classes)
    )


def _performance(results: dict) -> str:
    out = []
    for dataset, reports in sorted(results["perf"].items()):
        adapters = sorted(reports)
        top = max(r["parse"]["messages_per_second"]["median"] for r in reports.values())
        rows = []
        for adapter in adapters:
            r = reports[adapter]
            parse = r["parse"]["messages_per_second"]["median"]
            rows.append(
                [
                    _label(adapter, {"perf": {dataset: reports}}),
                    f'{parse:,.0f} <span class="bar" style="width:{parse / top * 10:.1f}rem"></span>',
                    f"{r['extract']['messages_per_second']['median']:,.0f}",
                    f"{r['parse']['messages']:,}",
                    f"{r['latency']['p50_us']:.2f} / {r['latency']['p99_us']:.2f}",
                    f"{r['import']['seconds']['median'] * 1000:.0f}",
                    f"{r['memory']['peak_rss_after_parse_mb']:.0f}",
                ]
            )
        out.append(
            f"<h2>{escape(dataset)}</h2>"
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
            )
        )
    note = (
        '<p class="note">Parse is each library\'s bulk path. Extract adds the conversion to common fields. '
        "marlin objects are lazy and the other libraries decode all fields at once, so compare extract for equal work. "
        "Libraries can decode different numbers of messages from the same input.</p>"
    )
    return note + "".join(out)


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
        [f"type {t}"] + [escape(str(results["describe"][n]["message_counts"].get(t, 0))) for n in names] for t in types
    ]
    return "<p>Aggregate statistics only. A count below 10 shows as &lt;10.</p>" + _table(
        ["Statistic"] + [escape(n) for n in names], rows
    )


METHOD = (
    "<p>The benchmark runs by hand on one machine each quarter, with the latest version of each library. "
    "Every library runs in its own environment through a small adapter that uses its Python bindings.</p>"
    "<ul><li><b>Performance</b>: a fresh process pinned to one CPU. Parse uses the bulk path. Extract adds conversion. "
    "Latency is per line.</li>"
    "<li><b>Accuracy</b>: decoded fields against the exact values of a synthetic dataset.</li>"
    "<li><b>Robustness</b>: adversarial cases, each in a fresh parser, compared with the library's own result "
    "for the unbroken message.</li>"
    "<li><b>Capability</b>: derived from the accuracy and robustness results, plus library metadata.</li></ul>"
    "<p>An adapter converts a value only where the library documents its unit. It does not fix wrong output.</p>"
    '<p class="note">The visual style adapts the Original theme of '
    '<a href="https://www.ff.bio/ui/evangelion">Evangelion UI</a> (MIT license).</p>'
)


def build_site(results_dir: Path, libraries_dir: Path, out_dir: Path) -> list[Path]:
    """Write the pages to `out_dir`. Return the files written."""
    results = load_results(results_dir)
    libraries = load_libraries(libraries_dir)
    adapters = _adapters(results, libraries)
    bodies = {
        "index.html": _overview(results, libraries, adapters),
        "capability.html": _capability(results, libraries, adapters),
        "accuracy.html": _accuracy(results, adapters),
        "robustness.html": _robustness(results, adapters),
        "performance.html": _performance(results),
        "datasets.html": _datasets(results),
        "method.html": METHOD,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for href, title in PAGES:
        path = out_dir / href
        path.write_text(_page(title, bodies[href], href, f"Built from {results_dir.name}"))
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
        "latency",
    },
    "describe": {"lines", "messages", "message_counts"},
}


def validate_results(results_dir: Path) -> list[str]:
    """Return the problems in a results directory. An empty list means the site can build from it."""
    from ais_bench.perf import SCHEMA_VERSION

    problems = []
    paths = sorted(results_dir.glob("*.json"))
    if not paths:
        return [f"{results_dir}: no result files"]
    for path in paths:
        parts = path.name[: -len(".json")].split(".")
        kind = parts[1] if len(parts) >= 2 else ""
        if kind == "perf" and len(parts) == 3:
            key = "perf"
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
        if missing:
            problems.append(f"{path.name}: missing keys {sorted(missing)}")
        elif key == "perf" and (report["schema"] != SCHEMA_VERSION or report["kind"] != "performance"):
            problems.append(f"{path.name}: schema {report['schema']} or kind {report['kind']} is not supported")
    return problems
