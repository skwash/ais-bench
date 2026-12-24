import hashlib
import json
import re
import tomllib
from pathlib import Path

from ais_bench.site import VENDOR_DIR, build_site, type_support, validate_results

LIBRARIES = Path(__file__).parent.parent / "libraries"
ALLOWED_LINK_HOSTS = {
    "navcen.uscg.gov",
    "gpsd.gitlab.io",
    "www.itu.int",
    "pypi.org",
    "crates.io",
    "www.npmjs.com",
    "github.com",
}
VENDOR_FILES = ("bootstrap.min.css", "bootstrap.bundle.min.js", "d3.min.js", "plot.umd.min.js")


def assert_no_external_requests(page: str) -> None:
    """A page loads only files of its own site. External anchors go to the allowed hosts and carry rel=noopener."""
    assert not re.search(r"<(iframe|img|object|embed|video|audio|source)\b", page)
    for tag in re.findall(r"<(?:script|link)\b[^>]*>", page):
        for url in re.findall(r"""(?:href|src)=["']?([^"'\s>]+)""", tag):
            assert not re.match(r"(https?:)?//", url), tag
    assert not re.search(r"(fetch|XMLHttpRequest|sendBeacon)\(", page)
    assert "url(http" not in page and "url(//" not in page and "@import" not in page
    for tag in re.findall(r"<a [^>]*href=\"https?://[^>]*>", page):
        url = re.search(r'href="([^"]+)"', tag).group(1)
        assert url.split("/")[2] in ALLOWED_LINK_HOSTS, url
        assert 'rel="noopener"' in tag, tag


def _page_data(page: str) -> dict:
    match = re.search(r'<script type="application/json" id="page-data">(.*?)</script>', page, re.S)
    assert match, "the page has no inline data"
    return json.loads(match.group(1))


def assert_every_chart_has_an_alternative(page: str) -> None:
    """Each chart is an image role with a label. It has a table view, or a link to a results table on the page."""
    specs = _page_data(page)["charts"]
    drawn = re.findall(r'<div class="chart" data-chart="([^"]+)" role="img" aria-label="([^"]+)"', page)
    assert {chart_id for chart_id, _ in drawn} == set(specs)
    for chart_id, label in drawn:
        assert label.strip()
        figure = page.split(f'id="{chart_id}"', 1)[1].split("</figure>", 1)[0]
        linked = re.search(r'href="#([^"]+)"', figure)
        assert "<summary>Table view</summary>" in figure or (linked and f'id="{linked.group(1)}"' in page), chart_id


def _stats(golden, decoded, wrong=0, absent=0):
    return {
        "golden": golden,
        "decoded": decoded,
        "fields": {"a": {"correct": decoded, "wrong": wrong}, "b": {"absent": absent}},
    }


def test_type_support():
    assert type_support(_stats(10, 10)) == ("full", "full")
    assert type_support(_stats(10, 0)) == ("none", "none")
    assert type_support(_stats(10, 5, wrong=2)) == ("partial", "50.0% decoded, wrong: a")
    assert type_support(_stats(10, 10, absent=3)) == ("partial", "absent: b")


def _write_results(directory: Path) -> None:
    accuracy = {
        "types": {"1": _stats(10, 10), "5": _stats(4, 0)},
        "totals": {
            "golden": 14,
            "decoded": 10,
            "unsupported": 4,
            "errors": 0,
            "field_correct": 10,
            "field_wrong": 0,
            "field_absent": 0,
        },
    }
    robustness = {
        "mutations": {"bad_checksum": {"cases": 2, "expect": "reject", "outcomes": {"false_accept": 2}}},
        "totals": {"false_accept": 2},
    }
    (directory / "pyais.accuracy.json").write_text(json.dumps(accuracy))
    (directory / "pyais.robustness.json").write_text(json.dumps(robustness))
    (directory / "demo.describe.json").write_text(
        json.dumps({"lines": 3, "messages": 1, "message_counts": {"1": "<10"}})
    )


def test_build_site(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    written = build_site(results, LIBRARIES, out)
    assert {p.name for p in written} == {p.name for p in out.iterdir() if p.suffix == ".html"}
    assert len(written) == 10 + 27
    capability = (out / "capability.html").read_text()
    assert "accepts some" in capability
    assert "badge text-bg-danger" in capability
    assert "&lt;10" in (out / "datasets.html").read_text()
    for name in (*VENDOR_FILES, "NOTICE.txt", "LICENSE-bootstrap.txt"):
        assert (out / "vendor" / name).stat().st_size > 0
    assert (out / "site.css").exists() and (out / "site.js").exists()
    for page_path in out.glob("*.html"):
        assert_no_external_requests(page_path.read_text())
    assert 'data-bs-title="Days from the latest release' in (out / "index.html").read_text()


def test_site_scripts_make_no_requests():
    script = (VENDOR_DIR.parent / "site.js").read_text() + (VENDOR_DIR.parent / "site.css").read_text()
    assert not re.search(r"(fetch|XMLHttpRequest|sendBeacon|WebSocket)\b|https?://|@import", script)


def test_vendored_files_match_the_manifest():
    manifest = json.loads((VENDOR_DIR / "MANIFEST.json").read_text())
    assert set(manifest) == set(VENDOR_FILES)
    for name, entry in manifest.items():
        assert hashlib.sha256((VENDOR_DIR / name).read_bytes()).hexdigest() == entry["sha256"], name
        assert entry["version"] and entry["license"]
    for name in ("NOTICE.txt", "LICENSE-bootstrap.txt", "LICENSE-popper.txt", "LICENSE-d3.txt", "LICENSE-plot.txt"):
        assert (VENDOR_DIR / name).exists()


def test_library_colors_are_stable_and_readable():
    def luminance(color: str) -> float:
        channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    libraries = {p.stem: tomllib.loads(p.read_text()) for p in LIBRARIES.glob("*.toml")}
    for name, meta in libraries.items():
        assert "variant_of" not in meta, name
        assert 1.05 / (luminance(meta["color"]) + 0.05) >= 3, f"{name} has less than 3:1 on white"
        assert (luminance(meta["color"]) + 0.05) / (luminance("#191919") + 0.05) >= 3, f"{name} on the dark surface"


def test_validate_results(tmp_path):
    from ais_bench.site import validate_results

    assert validate_results(tmp_path)
    _write_results(tmp_path)
    assert validate_results(tmp_path) == []
    (tmp_path / "pyais.accuracy.json").write_text("{}")
    (tmp_path / "notes.json").write_text("{}")
    problems = validate_results(tmp_path)
    assert any("missing keys" in p for p in problems)
    assert any("unknown file name" in p for p in problems)


def test_crashes_are_reported_as_known_behavior(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    accuracy = json.loads((results / "pyais.accuracy.json").read_text())
    accuracy["crash_lines"] = [{"line": 7, "message_type": 8, "layout": "8_1_26"}]
    accuracy["types"]["1"]["crashes"] = 1
    accuracy["totals"]["crashes"] = 1
    (results / "pyais.accuracy.json").write_text(json.dumps(accuracy))
    build_site(results, LIBRARIES, out)
    index = (out / "index.html").read_text()
    assert "Known behavior:" in index and "1 process crash during decode on synthetic-v1: type 8." in index
    for page in out.glob("*.html"):
        assert "Process crashes" not in page.read_text()
        assert "ended the whole process" not in page.read_text()
    assert "crashes: 1" in (out / "capability.html").read_text()


def test_overview_marks_stripped_tag_blocks_once_per_place(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    build_site(results, LIBRARIES, out)
    index = (out / "index.html").read_text()
    assert "Harness variants" not in index and "variant of" not in index
    assert "The harness strips tag blocks for libraries that do not read them." in index
    assert "stripped by harness" in index and "Tag blocks" in index
    assert index.count("<td>read</td>") == 5
    for page in ("accuracy", "robustness", "capability", "performance", "input"):
        assert "strips tag blocks for libraries that do not read them" in (out / f"{page}.html").read_text()


def _maintenance_report():
    entry = {
        "package": "pyais",
        "registry": "pypi",
        "benchmarked_version": "2.0.0",
        "benchmarked_release_date": "2025-01-01",
        "latest_version": "2.1.0",
        "latest_release_date": "2025-06-01",
        "releases_behind": 1,
        "days_since_latest_release": 123,
        "days_since_benchmarked_release": 200,
        "retrieved_at": "2025-10-04T00:00:00+00:00",
    }
    return {"schema": 1, "as_of": "2025-10-04", "libraries": {"pyais": entry}}


def test_maintenance_is_optional_and_validated(tmp_path):
    from ais_bench.site import validate_results

    _write_results(tmp_path)
    assert validate_results(tmp_path) == []
    (tmp_path / "maintenance.json").write_text(json.dumps(_maintenance_report()))
    assert validate_results(tmp_path) == []
    broken = _maintenance_report()
    del broken["libraries"]["pyais"]["latest_version"]
    (tmp_path / "maintenance.json").write_text(json.dumps(broken))
    assert any("latest_version" in p for p in validate_results(tmp_path))
    (tmp_path / "maintenance.json").write_text("{}")
    assert any("maintenance.json" in p for p in validate_results(tmp_path))


def test_overview_shows_release_columns(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    build_site(results, LIBRARIES, out)
    assert "Days since release" in (out / "index.html").read_text()
    (results / "maintenance.json").write_text(json.dumps(_maintenance_report()))
    build_site(results, LIBRARIES, out)
    index = (out / "index.html").read_text()
    assert "2.1.0 (2025-06-01)" in index
    assert "<td>123</td>" in index
    assert "as of 2025-10-04" in index
    method = (out / "method.html").read_text()
    assert "Disclosure" in method and "open pull requests to marlin" in method
    assert "Input handling page" in method and "variant" not in method


def test_native_harness_results_appear_on_the_site(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    accuracy = (results / "pyais.accuracy.json").read_text()
    perf = {
        "schema": 1,
        "kind": "performance",
        "tool": {},
        "machine": {},
        "adapter": "marlin",
        "library_version": "0.1.0",
        "dataset": {"id": "synthetic-v1"},
        "parse": {"messages": 10, "messages_per_second": {"median": 5.0}},
        "extract": {"messages_per_second": {"median": 4.0}},
        "memory": {"peak_rss_after_parse_mb": 1.0},
    }
    (results / "marlin.accuracy.json").write_text(accuracy)
    (results / "marlin.perf.synthetic-v1.json").write_text(json.dumps(perf))
    assert validate_results(results) == []
    build_site(results, LIBRARIES, out)
    assert "marlin 0.1.0" in (out / "performance.html").read_text()
    assert "marlin" in (out / "index.html").read_text()


def _perf_report(dataset: dict, repeats: int) -> dict:
    return {
        "schema": 1,
        "kind": "performance",
        "tool": {},
        "machine": {},
        "adapter": "marlin",
        "library_version": "0.1.0",
        "dataset": dataset,
        "config": {"repeats": repeats},
        "parse": {"messages": 10, "messages_per_second": {"median": 5.0}},
        "extract": {"messages_per_second": {"median": 4.0}},
        "memory": {"peak_rss_after_parse_mb": 1.0},
    }


def test_private_dataset_is_shown_with_aggregates_only(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    (results / "marlin.accuracy.json").write_text((results / "pyais.accuracy.json").read_text())
    for name, dataset, repeats in (
        ("synthetic-v1", {"id": "synthetic-v1", "visibility": "synthetic"}, 5),
        ("vernon-2016", {"id": "vernon-2016", "visibility": "public"}, 5),
        ("private-a", {"id": "private-a", "visibility": "private"}, 3),
    ):
        (results / f"marlin.perf.{name}.json").write_text(json.dumps(_perf_report(dataset, repeats)))
        (results / f"{name}.describe.json").write_text(
            json.dumps({"lines": 3, "messages": 1, "message_counts": {"1": 12, "5": "<10"}})
        )
    empty = _perf_report({"id": "private-a", "visibility": "private"}, 3)
    empty["adapter"] = "no-tag-reader"
    empty["latency"] = {"samples": 0}
    (results / "no-tag-reader.perf.private-a.json").write_text(json.dumps(empty))
    (results / "no-tag-reader.accuracy.json").write_text((results / "pyais.accuracy.json").read_text())
    assert validate_results(results) == []
    build_site(results, LIBRARIES, out)
    performance = (out / "performance.html").read_text()
    assert "private-a (private dataset)" in performance
    assert "vernon-2016 (private dataset)" not in performance
    assert "3 repeats" in performance
    assert 'href="#perf-private-a">private-a (private dataset)</a>' in performance
    assert 'id="perf-private-a-table"' in performance and 'class="card card-body mb-4 toc"' in performance
    assert "<h2 id=" in performance and "no-tag-reader" in performance
    datasets = (out / "datasets.html").read_text()
    assert "private-a" in datasets and "stays on the run machine" in datasets


def test_validate_results_rejects_an_unhidden_small_count(tmp_path):
    _write_results(tmp_path)
    (tmp_path / "private-a.describe.json").write_text(
        json.dumps({"lines": 3, "messages": 1, "message_counts": {"1": 4}})
    )
    (tmp_path / "other.describe.json").write_text(
        json.dumps({"lines": 3, "messages": 1, "message_counts": {}, "source": "x"})
    )
    problems = validate_results(tmp_path)
    assert any("private-a.describe.json" in p and "not hidden" in p for p in problems)
    assert any("other.describe.json" in p and "unexpected keys" in p for p in problems)


def test_performance_page_shows_headline_runs_only(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    dataset = {"id": "private-a", "visibility": "private"}
    for name, speed in (("marlin.perf.private-a.json", 5.0), ("aisparser.perf.private-a.json", 7.0)):
        report = _perf_report(dataset, 3)
        report["adapter"] = name.split(".")[0]
        report["parse"] = {"messages": 10, "messages_per_second": {"median": speed}}
        report["extract"] = {"messages_per_second": {"median": speed}}
        (results / name).write_text(json.dumps(report))
    extra = _perf_report(dataset, 3)
    extra["adapter"] = "aisparser"
    extra["config"].update({"tags": "stripped", "checksum": "enforce"})
    extra["parse"] = {"messages": 10, "messages_per_second": {"median": 3.0}}
    extra["extract"] = {"messages_per_second": {"median": 3.0}}
    (results / "aisparser.perf.private-a.stripped-enforce.json").write_text(json.dumps(extra))
    (results / "private-a.describe.json").write_text(
        json.dumps({"lines": 3, "messages": 1, "message_counts": {"1": 12, "5": "<10"}})
    )
    assert validate_results(results) == []
    build_site(results, LIBRARIES, out)
    performance = (out / "performance.html").read_text()
    assert "none decoded" not in performance and "input.html#performance-impact" in performance
    rows = _page_data(performance)["charts"]["perf-private-a-parse"]["rows"]
    assert sorted(row["label"] for row in rows) == ["aisparser", "marlin"]
    assert [row["value"] for row in rows if row["label"] == "aisparser"] == [7.0]
    for anchor in ("perf-private-a", "perf-private-a-parse", "perf-private-a-extract", "perf-private-a-table"):
        assert f'id="{anchor}"' in performance
        assert f'href="#{anchor}"' in performance
    assert 'class="row row-cols-1 row-cols-lg-2' in performance
    assert "http://" not in performance.split("<main", 1)[1].replace("https://github.com", "")
    assert_every_chart_has_an_alternative(performance)


def test_validate_results_checks_extra_perf_names_against_their_config(tmp_path):
    _write_results(tmp_path)
    report = _perf_report({"id": "d"}, 3)
    report["config"].update({"tags": "as-is", "checksum": "default"})
    (tmp_path / "pyais.perf.d.stripped-default.json").write_text(json.dumps(report))
    assert any("config.tags" in p for p in validate_results(tmp_path))
    (tmp_path / "pyais.perf.d.stripped-default.json").unlink()
    (tmp_path / "pyais.perf.d.plain-default.json").write_text(json.dumps(report))
    assert any("unknown file name" in p for p in validate_results(tmp_path))


def _accuracy_with_binary():
    accuracy = json.loads(json.dumps(_accuracy_fixture()))
    accuracy["types"]["8"] = {
        "golden": 4,
        "decoded": 1,
        "unsupported": 1,
        "errors": 1,
        "missing": 1,
        "fields": {},
        "error_examples": {"DecodeError": "DecodeError: AIS_ERR_BAD_BIT_COUNT"},
    }
    accuracy["types"]["21"] = {
        "golden": 3,
        "decoded": 3,
        "fields": {"name": {"correct": 1, "wrong": 2}, "name_extension": {"absent": 3}},
    }
    accuracy["binary_pairs"] = {
        "8": {"1/0": {"decoded": 1, "error": 1}, "200/55": {"unsupported": 1, "dropped": 1}},
        "6": {},
    }
    accuracy["name_extension"] = {"with_extension": 2, "separate": 0, "joined": 2, "absent": 0, "wrong": 0}
    return accuracy


def _accuracy_fixture():
    return {
        "types": {"1": _stats(10, 10)},
        "totals": {
            "golden": 10,
            "decoded": 10,
            "unsupported": 0,
            "errors": 0,
            "field_correct": 10,
            "field_wrong": 0,
            "field_absent": 0,
        },
    }


def test_binary_page_shows_pairs_and_name_extension(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    (results / "pyais.accuracy.json").write_text(json.dumps(_accuracy_with_binary()))
    assert validate_results(results) == []
    build_site(results, LIBRARIES, out)
    page = (out / "binary.html").read_text()
    assert "200/55" in page and "AIS_ERR_BAD_BIT_COUNT" in page
    assert "joined into the name" in page
    assert "Not in this run: no completeness result" in page
    assert 'href="type-8.html"' in page
    assert "Binary messages" in (out / "index.html").read_text()


def test_binary_page_without_pair_data_says_so(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    build_site(results, LIBRARIES, out)
    assert "Not in this run: the accuracy results have no DAC and FI breakdown" in (out / "binary.html").read_text()


def test_validate_results_checks_binary_pairs(tmp_path):
    _write_results(tmp_path)
    accuracy = _accuracy_with_binary()
    accuracy["binary_pairs"]["8"]["1/0"] = {"bogus": 1}
    (tmp_path / "pyais.accuracy.json").write_text(json.dumps(accuracy))
    assert any("binary_pairs" in p for p in validate_results(tmp_path))


def test_message_type_numbers_link_to_type_pages(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    build_site(results, LIBRARIES, out)
    capability = (out / "capability.html").read_text()
    assert '<a href="type-1.html">1</a>' in capability
    assert '<a href="type-10.html">10</a>' in capability
    assert "navcen.uscg.gov" not in capability
    assert "gpsd" in (out / "method.html").read_text()


def test_overview_has_score_cards_and_no_overall_score(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    build_site(results, LIBRARIES, out)
    index = (out / "index.html").read_text()
    assert index.count('class="card h-100"') >= 1
    assert index.count('class="cat-row"') % 6 == 0
    assert 'data-popover-title="Accuracy: ' in index and 'data-popover-title="Maintenance: ' in index
    assert "n/a" in index
    assert "To raise it:" in index
    for page in out.glob("*.html"):
        assert "overall" not in page.read_text().lower()
    method = (out / "method.html").read_text()
    assert "Score version" in method and "libraries are in alphabetical order" in method


def test_libraries_are_ordered_by_name_whatever_the_scores(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    weak = _accuracy_fixture()
    weak["totals"].update({"field_correct": 1, "field_wrong": 9, "decoded": 1})
    weak["types"] = {"1": _stats(10, 1, wrong=9)}
    (results / "marlin-py.accuracy.json").write_text(json.dumps(weak))
    build_site(results, LIBRARIES, out)
    index = (out / "index.html").read_text()
    assert re.findall(r'data-filter-lib="([^"]+)"', index) == [
        "libais-py",
        "marlin-py",
        "pyais",
        "ais-nmea-decoder",
        "aisparser",
        "nmea_plus",
        "libais",
        "marlin",
    ]


def test_charts_have_inline_data_and_alternatives(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    build_site(results, LIBRARIES, out)
    robustness = (out / "robustness.html").read_text()
    spec = _page_data(robustness)["charts"]["robustness-outcomes"]
    assert spec["kind"] == "stack" and spec["rows"][0]["parts"] == [{"name": "false_accept", "count": 2}]
    assert set(spec["colors"]) == {"light", "dark"}
    assert_every_chart_has_an_alternative(robustness)
    assert 'src="vendor/plot.umd.min.js"' in robustness
    index = (out / "index.html").read_text()
    assert "page-data" not in index and "plot.umd" not in index
    assert 'id="sections"' in index and ">AIS Bench</a>" in index


def test_private_aggregates_do_not_reach_the_chart_data(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    (results / "marlin.accuracy.json").write_text((results / "pyais.accuracy.json").read_text())
    (results / "marlin.perf.private-a.json").write_text(
        json.dumps(_perf_report({"id": "private-a", "visibility": "private", "source": "SECRET-SOURCE"}, 3))
    )
    build_site(results, LIBRARIES, out)
    for page in out.glob("*.html"):
        assert "SECRET-SOURCE" not in page.read_text()


def test_overview_groups_libraries_in_order(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    (results / "marlin.accuracy.json").write_text((results / "pyais.accuracy.json").read_text())
    build_site(results, LIBRARIES, out)
    index = (out / "index.html").read_text()
    assert (
        index.index('id="libraries-python"')
        < index.index('id="libraries-javascript"')
        < index.index('id="libraries-compiled"')
    )
    assert "same kind of API surface" in (out / "method.html").read_text()
