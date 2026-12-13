"""Markup tests for the interactive parts of the site: known behavior, popovers, filters, theme toggle."""

import re
from pathlib import Path

from tests.test_site import LIBRARIES, _stats, _write_results

from ais_bench import site_ui
from ais_bench.site import build_site, type_cell

SITE_ASSETS = Path(__file__).parent.parent / "src" / "ais_bench" / "site_assets"


def _crashed_accuracy(pairs=None, lines=None):
    return {
        "types": {"8": {"golden": 5, "decoded": 3, "fields": {}, "crashes": 2}},
        "crash_lines": lines
        if lines is not None
        else [{"line": 1, "message_type": 8, "layout": "broadcast_binary"}] * 2,
        "binary_pairs": pairs if pairs is not None else {"6": {}, "8": {"1/26": {"decoded": 3, "crash": 2}}},
        "totals": {"crashes": 2},
    }


def test_known_behavior_names_the_binary_pair():
    text = site_ui.known_behavior(_crashed_accuracy())
    assert text == (
        "2 process crashes during decode on synthetic-v1: type 8, DAC 1, FI 26. "
        "A multipart message in progress at a crash is lost."
    )


def test_known_behavior_falls_back_to_the_type():
    accuracy = _crashed_accuracy(pairs={}, lines=[{"line": 4, "message_type": 5, "layout": None}])
    assert site_ui.known_behavior(accuracy).startswith("1 process crash during decode on synthetic-v1: type 5.")


def test_known_behavior_reads_type_counts_when_lines_are_missing():
    accuracy = _crashed_accuracy(pairs={}, lines=[])
    assert site_ui.known_behavior(accuracy).startswith("2 process crashes during decode on synthetic-v1: type 8.")


def test_known_behavior_is_empty_without_crashes():
    assert site_ui.known_behavior(None) == ""
    assert site_ui.known_behavior({"types": {"1": _stats(10, 10)}, "crash_lines": []}) == ""


def test_popover_source_holds_escaped_parts():
    markup = site_ui.popover_source([("Why", "a < b"), ("To raise it", ""), ("", "detail")])
    assert 'class="visually-hidden" data-popover-source' in markup
    assert "<strong>Why:</strong> a &lt; b" in markup
    assert "To raise it" not in markup
    assert '<span class="d-block">detail</span>' in markup


def test_score_popover_has_why_and_raise_parts():
    markup = site_ui.score_popover_source({"score": 50.0, "why": "Because.", "raise": "Do more."})
    assert "<strong>Why:</strong> Because." in markup and "<strong>To raise it:</strong> Do more." in markup


def test_category_row_is_a_button_with_a_text_alternative():
    row = site_ui.category_row("accuracy", {"score": 91.6, "why": "w", "raise": "r"}, "#257de0")
    assert row.startswith('<button type="button" class="cat-row" data-cat="accuracy" data-popover')
    assert 'data-popover-title="Accuracy: 92"' in row and '<span class="cat-score">92</span>' in row
    assert 'aria-hidden="true"' in row and "data-popover-source" in row
    missing = site_ui.category_row("capability", {"score": None, "why": "w", "raise": ""}, "#257de0")
    assert '<span class="cat-score">n/a</span>' in missing


def test_type_cell_uses_a_short_tag_and_a_popover_for_the_detail():
    full = type_cell(_stats(10, 10))
    assert "data-popover" not in full and ">full<" in full
    partial = type_cell(_stats(10, 5, wrong=2))
    assert 'class="badge text-bg-warning border-0 cat-tag"' in partial
    assert ">partial<span" in partial and "50.0% decoded, wrong: a" in partial
    assert "not measured" in type_cell(None)


def _build(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    (results / "marlin.accuracy.json").write_text((results / "pyais.accuracy.json").read_text())
    build_site(results, LIBRARIES, out)
    return out


def test_pages_have_the_theme_toggle_and_head_script(tmp_path):
    out = _build(tmp_path)
    for page in out.glob("*.html"):
        text = page.read_text()
        head = text.split("</head>")[0]
        assert "localStorage.getItem('ais-bench-theme')" in head and "dataset.bsTheme" in head
        assert "data-theme-button" in text and 'aria-label="Color theme: System"' in text
        for choice in ("light", "dark", "system"):
            assert f'data-theme-choice="{choice}"' in text
        assert text.index("data-theme-toggle") < text.index('class="navbar-toggler"')
    script = (SITE_ASSETS / "site.js").read_text()
    assert 'dataset.bsTheme === "dark"' in script and "charts.forEach(draw)" in script
    assert "catch" in script and "THEME_KEY" in script


def test_overview_has_filters_popovers_and_a_matrix(tmp_path):
    index = (_build(tmp_path) / "index.html").read_text()
    assert index.count("data-filter-bar") == 1
    for group in ("Python", "JavaScript", "Compiled"):
        assert f'data-filter-group="{group}"' in index
    for category in ("accuracy", "completeness", "robustness", "capability", "performance", "maintenance"):
        assert f'data-filter-cat="{category}"' in index
    assert 'data-filter-all="libs"' in index and 'data-filter-all="cats"' in index
    assert 'data-view-choice="matrix"' in index and 'data-view-panel="matrix" hidden' in index
    assert re.search(r'<div class="col" data-lib="pyais">', index)
    assert '<tr data-lib="pyais">' in index
    assert index.count("data-popover-source") >= 12
    # No long prose is visible by default: the why text is only in visually hidden text.
    assert not re.search(r'<p class="note[^"]*">[^<]*scored fields correct', index)
    assert "overall" not in index.lower()


def test_library_tables_have_group_sections_and_markers(tmp_path):
    out = _build(tmp_path)
    index = (out / "index.html").read_text()
    assert index.count("<tbody data-lib-section>") >= 1  # the headline numbers table
    assert '<div data-lib-section><h3 id="libraries-python"' in index
    capability = (out / "capability.html").read_text()
    assert "data-filter-bar" in capability and "data-filter-cat" not in capability
    assert 'scope="colgroup"' in capability and 'data-group-head="Python"' in capability
    assert 'data-lib="pyais"' in capability
    assert "table-sticky-first" in capability


def test_group_header_spans_the_libraries_of_each_group():
    libraries = {"a": {"group": "Python"}, "b": {"group": "Python"}, "c": {"group": "Compiled"}}
    row = site_ui.group_header_row(["a", "b", "c"], libraries)
    assert 'colspan="2" class="group-head" data-group-head="Python"' in row
    assert 'colspan="1" class="group-head" data-group-head="Compiled"' in row
    assert site_ui.group_header_row(["a"], {"a": {}}) == ""


def test_site_assets_hold_the_new_sections():
    script = (SITE_ASSETS / "site.js").read_text()
    for marker in ("// ---- Theme", "// ---- Tooltips and popovers", "// ---- Filters"):
        assert marker in script
    assert "Escape" in script and "replaceState" in script
    style = (SITE_ASSETS / "site.css").read_text()
    assert "position: sticky" in style and ".table-sticky-first" in style
