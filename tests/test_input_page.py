import json
from pathlib import Path

from ais_bench import cli, input_page
from ais_bench.runs import AS_IS, DEFAULT, ENFORCE, IGNORE, STRIPPED, Configuration
from ais_bench.site import build_site
from ais_bench.tagblock import strip_tag_block, strip_tag_blocks

LIBRARY_FILES = {
    "reader": 'name = "reader"\ngroup = "Python"\ncolor = "#338ced"\ntags_supported = true\n'
    'checksum_options = ["default", "enforce"]\ndefault_checksum = "ignore"\n',
    "plain": 'name = "plain"\ngroup = "JavaScript"\ncolor = "#a86f00"\ntags_supported = false\n',
}
HANDLING = """
[input_handling]
tag_blocks = "parsed"
tag_blocks_note = "Reads a leading tag block."
checksum_default = "ignored"
checksum_configurable = true
checksum_option = "strict"
checksum_note = "The option is off by default."
invalid_data = "Bad lines are skipped. The parser gives no error."
repair = "option"
repair_note = "One switch."
sources = ["https://example.org/lib", "lib 1.0 source: file.py lines 1-9"]
"""


def _libraries(tmp_path: Path, with_handling: bool) -> Path:
    directory = tmp_path / "libraries"
    directory.mkdir()
    for name, text in LIBRARY_FILES.items():
        extra = HANDLING if with_handling and name == "reader" else ""
        (directory / f"{name}.toml").write_text(text + extra)
    return directory


def _perf(rate: float, messages: int, tags: str, checksum: str, dataset: str = "synthetic-v1") -> dict:
    return {
        "schema": 1,
        "kind": "performance",
        "tool": {},
        "machine": {},
        "adapter": "x",
        "library_version": "1.0",
        "dataset": {"id": dataset},
        "config": {"repeats": 1, "tags": tags, "checksum": checksum},
        "parse": {"messages": messages, "messages_per_second": {"median": rate}},
        "extract": {"messages_per_second": {"median": rate / 2}},
        "memory": {"peak_rss_after_parse_mb": 1.0},
    }


def _results(directory: Path) -> Path:
    directory.mkdir()
    files = {
        "reader.perf.synthetic-v1.json": _perf(1000, 10, AS_IS, DEFAULT),
        "reader.perf.synthetic-v1.stripped-default.json": _perf(1200, 10, STRIPPED, DEFAULT),
        "reader.perf.synthetic-v1.as-is-enforce.json": _perf(900, 10, AS_IS, ENFORCE),
        "plain.perf.synthetic-v1.json": _perf(800, 12, STRIPPED, DEFAULT),
        "plain.perf.synthetic-v1.as-is-default.json": _perf(400, 7, AS_IS, DEFAULT),
    }
    for name, report in files.items():
        (directory / name).write_text(json.dumps(report))
    robustness = {
        "mutations": {"bad_checksum": {"cases": 5, "expect": "reject", "outcomes": {"false_accept": 5}}},
        "totals": {"false_accept": 5},
    }
    (directory / "reader.robustness.json").write_text(json.dumps(robustness))
    (directory / "synthetic-v1.describe.json").write_text(json.dumps({"lines": 3, "messages": 1, "message_counts": {}}))
    return directory


def _page(tmp_path: Path, with_handling: bool) -> str:
    results = _results(tmp_path / "results")
    out = tmp_path / "site"
    build_site(results, _libraries(tmp_path, with_handling), out)
    return (out / "input.html").read_text()


def test_impact_columns_follow_the_run_matrix():
    reader = {"tags_supported": True, "checksum_options": ["default", "enforce"], "default_checksum": "ignore"}
    assert input_page.impact_configuration(reader, AS_IS, None) == Configuration(AS_IS, DEFAULT)
    assert input_page.impact_configuration(reader, STRIPPED, None) == Configuration(STRIPPED, DEFAULT)
    assert input_page.impact_configuration(reader, None, ENFORCE) == Configuration(AS_IS, ENFORCE)
    assert input_page.impact_configuration(reader, None, IGNORE) == Configuration(AS_IS, DEFAULT)
    plain = {"tags_supported": False}
    assert input_page.impact_configuration(plain, AS_IS, None) is None
    assert input_page.impact_configuration(plain, STRIPPED, None) == Configuration(STRIPPED, DEFAULT)
    assert input_page.impact_configuration(plain, None, ENFORCE) is None


def test_page_without_input_handling_tables_shows_n_a(tmp_path):
    page = _page(tmp_path, with_handling=False)
    assert "How each library handles input" in page
    assert 'class="note">n/a' in page
    assert "tags as-is" in page and "tags stripped by the harness" in page
    assert "Sources of the table" not in page


def test_page_renders_the_input_handling_table_with_popovers(tmp_path):
    page = _page(tmp_path, with_handling=True)
    assert "Reads a leading tag block." in page
    assert "The option is off by default." in page
    assert "Bad lines are skipped." in page
    assert 'data-popover-title="Tag blocks"' in page
    assert '<a href="https://example.org/lib" rel="noopener">' in page
    assert "lib 1.0 source: file.py lines 1-9" in page


def test_performance_table_has_omitted_cells_and_percent_changes(tmp_path):
    page = _page(tmp_path, with_handling=False)
    assert "1,200 <small" in page and "+20%" in page
    assert "900 <small" in page and "-10%" in page
    assert '<strong title="Headline run">1,000</strong>' in page
    assert page.count("&ndash;") == 6
    assert "Parse throughput by input configuration" in page


def test_decoded_counts_show_the_effect_of_stripping(tmp_path):
    page = _page(tmp_path, with_handling=False)
    assert "Messages decoded without and with stripping" in page
    assert "<td>7</td><td>12</td>" in page


def test_bad_checksum_results_link_to_the_robustness_page(tmp_path):
    page = _page(tmp_path, with_handling=False)
    assert "robustness.html#failures-by-mutation" in page
    assert "5 of 5" in page and "ignored by default" in page


def test_tag_block_stripping_rule():
    block = b"\\s:a,c:1*7F\\"
    assert strip_tag_block(block + b"!AIVDM") == b"!AIVDM"
    assert strip_tag_block(b"!AIVDM") == b"!AIVDM"
    assert strip_tag_block(block.rstrip(b"\\")) == block.rstrip(b"\\")
    assert strip_tag_block(b"") == b""
    assert strip_tag_blocks([block + b"x", b"y"]) == [b"x", b"y"]


def test_run_matrix_command_lists_the_extra_configurations(tmp_path, capsys):
    libraries = _libraries(tmp_path, False)
    cli.main(["run-matrix", "--library", "reader", "--libraries", str(libraries)])
    assert capsys.readouterr().out.split("\n")[:-1] == ["stripped default", "as-is enforce"]
    cli.main(["run-matrix", "--library", "plain", "--libraries", str(libraries), "--all"])
    assert capsys.readouterr().out.split("\n")[:-1] == ["stripped default"]


def test_validate_results_reports_missing_extra_files(tmp_path, capsys):
    results = _results(tmp_path / "results")
    libraries = _libraries(tmp_path, False)
    cli.main(["validate-results", "--results", str(results), "--libraries", str(libraries)])
    assert "ok" in capsys.readouterr().out
    (results / "reader.perf.synthetic-v1.as-is-enforce.json").unlink()
    try:
        cli.main(["validate-results", "--results", str(results), "--libraries", str(libraries)])
    except SystemExit as error:
        assert error.code == 1
    assert "reader.perf.synthetic-v1.as-is-enforce.json" in capsys.readouterr().out
