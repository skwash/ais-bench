import json
import re
from pathlib import Path

from ais_bench.site import build_site, type_support, validate_results

LIBRARIES = Path(__file__).parent.parent / "libraries"
ALLOWED_LINK_HOSTS = {"navcen.uscg.gov", "pypi.org", "crates.io", "www.npmjs.com", "www.ff.bio", "github.com"}


def assert_no_external_assets(page: str) -> None:
    """The site has no scripts, no external assets, and no remote fonts. External anchors go to known hosts only."""
    assert not re.search(r"<(script|iframe|img|object|embed)\b", page)
    assert not re.search(r"<link[^>]*(href|src)=[\"']?(https?:)?//", page)
    assert "url(http" not in page and "url(//" not in page
    assert "@import" not in page
    for url in re.findall(r'<a [^>]*href="(https?://[^"]+)"', page):
        host = url.split("/")[2]
        assert host in ALLOWED_LINK_HOSTS, url
    for tag in re.findall(r'<a [^>]*href="https://navcen[^>]*>', page):
        assert 'rel="noopener"' in tag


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
    assert {p.name for p in written} == {p.name for p in out.iterdir() if p.is_file()}
    capability = (out / "capability.html").read_text()
    assert "accepts some" in capability
    assert 'data-variant="emergency">none' in capability
    assert "&lt;10" in (out / "datasets.html").read_text() or "&lt;10" in (out / "datasets.html").read_text()
    assert "<script" not in capability
    assert (out / "fonts" / "geist.woff2").stat().st_size > 0
    assert (out / "fonts" / "OFL-geist.txt").exists()
    for page_path in out.glob("*.html"):
        assert_no_external_assets(page_path.read_text())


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


def test_crashes_are_reported(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    accuracy = json.loads((results / "pyais.accuracy.json").read_text())
    accuracy["crash_lines"] = [{"line": 7, "message_type": 8, "layout": "8_1_26"}]
    accuracy["types"]["1"]["crashes"] = 1
    accuracy["totals"]["crashes"] = 1
    (results / "pyais.accuracy.json").write_text(json.dumps(accuracy))
    build_site(results, LIBRARIES, out)
    for page in ("index.html", "accuracy.html"):
        assert "ended the whole process 1 time" in (out / page).read_text()
    assert "crashes: 1" in (out / "capability.html").read_text()


def test_original_theme_uses_its_own_fonts(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    build_site(results, LIBRARIES, out, theme="original")
    assert 'data-theme="amber"' in (out / "index.html").read_text()
    assert (out / "fonts" / "league-gothic.woff2").exists()
    assert not (out / "fonts" / "geist.woff2").exists()


def test_variants_are_marked_on_the_overview(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    build_site(results, LIBRARIES, out)
    index = (out / "index.html").read_text()
    assert "variant of aisparser)" in index
    assert "Harness variants" in index
    assert "The harness removes the tag block" in index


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
    assert "variants" in (out / "method.html").read_text() or "variant" in (out / "method.html").read_text()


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
        "adapter": "marlin-native",
        "library_version": "0.1.0",
        "dataset": {"id": "synthetic-v1"},
        "parse": {"messages": 10, "messages_per_second": {"median": 5.0}},
        "extract": {"messages_per_second": {"median": 4.0}},
        "memory": {"peak_rss_after_parse_mb": 1.0},
    }
    (results / "marlin-native.accuracy.json").write_text(accuracy)
    (results / "marlin-native.perf.synthetic-v1.json").write_text(json.dumps(perf))
    assert validate_results(results) == []
    build_site(results, LIBRARIES, out)
    assert "marlin-native 0.1.0" in (out / "performance.html").read_text()
    assert "marlin-native" in (out / "index.html").read_text()


def _perf_report(dataset: dict, repeats: int) -> dict:
    return {
        "schema": 1,
        "kind": "performance",
        "tool": {},
        "machine": {},
        "adapter": "marlin-native",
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
    (results / "marlin-native.accuracy.json").write_text((results / "pyais.accuracy.json").read_text())
    for name, dataset, repeats in (
        ("synthetic-v1", {"id": "synthetic-v1", "visibility": "synthetic"}, 5),
        ("vernon-2016", {"id": "vernon-2016", "visibility": "public"}, 5),
        ("private-a", {"id": "private-a", "visibility": "private"}, 3),
    ):
        (results / f"marlin-native.perf.{name}.json").write_text(json.dumps(_perf_report(dataset, repeats)))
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
    assert 'id="perf-private-a-table"' in performance and 'class="toc"' in performance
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


def test_runs_that_decode_nothing_show_none_decoded(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    dataset = {"id": "private-a", "visibility": "private"}
    for adapter, messages, speed in (("marlin", 10, 5.0), ("aisparser", 0, 0.0), ("aisparser-notags", 10, 7.0)):
        report = _perf_report(dataset, 3)
        report["adapter"] = adapter
        report["parse"] = {"messages": messages, "messages_per_second": {"median": speed}}
        report["extract"] = {"messages_per_second": {"median": speed}}
        (results / f"{adapter}.perf.private-a.json").write_text(json.dumps(report))
        (results / f"{adapter}.accuracy.json").write_text((results / "pyais.accuracy.json").read_text())
    (results / "private-a.describe.json").write_text(
        json.dumps({"lines": 3, "messages": 1, "message_counts": {"1": 12, "5": "<10"}})
    )
    build_site(results, LIBRARIES, out)
    performance = (out / "performance.html").read_text()
    assert performance.count("none decoded") == 3
    assert "None decoded: aisparser." in performance
    assert "do not read tag blocks" in performance and "(aisparser-notags)" in performance
    assert 'aria-label="aisparser"' not in performance
    assert 'aria-label="aisparser-notags"' in performance
    for anchor in (
        "perf-private-a",
        "perf-private-a-parse",
        "perf-private-a-extract",
        "perf-private-a-table",
        "perf-private-a-notes",
    ):
        assert f'id="{anchor}"' in performance
        assert f'href="#{anchor}"' in performance
    assert '<div class="chart-grid"><figure class="chart" id="perf-private-a-parse">' in performance
    assert "http://" not in performance.split("<main", 1)[1].replace("https://github.com", "")
    assert "<script" not in performance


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
    assert 'href="https://navcen.uscg.gov/ais-binary-broadcast-message8"' in page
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


def test_message_type_numbers_link_to_navcen(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    build_site(results, LIBRARIES, out)
    capability = (out / "capability.html").read_text()
    assert '<a href="https://navcen.uscg.gov/ais-class-a-reports" rel="noopener">1</a>' in capability
    assert '<a href="https://navcen.uscg.gov/ais-messages" rel="noopener">10</a>' in capability
    assert "navcen.uscg.gov" in (out / "method.html").read_text()


def test_overview_has_score_cards_and_no_overall_score(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    build_site(results, LIBRARIES, out)
    index = (out / "index.html").read_text()
    assert index.count('class="card"') >= 1
    assert 'aria-label="Accuracy"' in index and 'aria-label="Maintenance"' in index
    assert "n/a" in index
    assert "To raise it:" in index
    for page in out.glob("*.html"):
        if page.name != "method.html":
            assert "overall" not in page.read_text().lower()
    method = (out / "method.html").read_text()
    assert "Score version" in method and "internal overall score" in method


def test_libraries_are_ordered_by_score(tmp_path):
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    weak = _accuracy_fixture()
    weak["totals"].update({"field_correct": 1, "field_wrong": 9, "decoded": 1})
    weak["types"] = {"1": _stats(10, 1, wrong=9)}
    (results / "marlin.accuracy.json").write_text(json.dumps(weak))
    build_site(results, LIBRARIES, out)
    accuracy = (out / "accuracy.html").read_text()
    assert accuracy.index("pyais") < accuracy.index("marlin")
