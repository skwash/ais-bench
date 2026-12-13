import json
import re
from pathlib import Path

import pytest
from tests.test_site import LIBRARIES, _write_results, assert_no_external_requests

from ais_bench.dataset_io import read_lines
from ais_bench.generator.schema import MESSAGE_SCHEMAS
from ais_bench.message_types import TYPE_NUMBERS
from ais_bench.site import build_site, validate_results
from ais_bench.type_pages import type_pages
from ais_bench.type_samples import build_samples, fragment_lines, library_outcome, select_samples

DATASET = Path(__file__).parent.parent / "datasets" / "synthetic-v1" / "synthetic-v1"


@pytest.fixture(scope="module")
def samples():
    return build_samples(DATASET, {})


@pytest.fixture(scope="module")
def site(tmp_path_factory, samples):
    base = tmp_path_factory.mktemp("types")
    results, out = base / "results", base / "site"
    results.mkdir()
    _write_results(results)
    (results / "type-samples.json").write_text(json.dumps(samples))
    assert validate_results(results) == []
    build_site(results, LIBRARIES, out)
    return out


def test_a_page_exists_for_each_type(site):
    assert (site / "types.html").exists()
    for number in TYPE_NUMBERS:
        assert (site / f"type-{number}.html").exists()


def test_every_schema_field_appears(site):
    for number in TYPE_NUMBERS:
        page = (site / f"type-{number}.html").read_text()
        for layout in MESSAGE_SCHEMAS[number].layouts:
            for field in layout.fields:
                assert f"<code>{field.name}</code>" in page, (number, field.name)


def test_links_resolve_to_pages_of_the_build(site):
    for page_path in site.glob("*.html"):
        for href in re.findall(r'href="([^"#:]+\.html)(?:#[^"]*)?"', page_path.read_text()):
            assert (site / href).exists(), (page_path.name, href)


def test_pages_make_no_external_requests_and_need_no_scripts(site):
    for number in TYPE_NUMBERS:
        page = (site / f"type-{number}.html").read_text()
        assert_no_external_requests(page)
        assert "vendor/d3.min.js" not in page
        assert "page-data" not in page


def test_type_pages_link_to_the_references(site):
    page = (site / "type-5.html").read_text()
    assert "https://gpsd.gitlab.io/gpsd/AIVDM.html#_type_5_static_and_voyage_related_data" in page
    assert "https://www.itu.int/rec/R-REC-M.1371/en" in page
    assert "navcen.uscg.gov" in page
    assert "navcen.uscg.gov" not in (site / "type-4.html").read_text()


def test_samples_come_from_the_synthetic_dataset(samples):
    lines = read_lines(DATASET)
    assert samples["dataset"] == "synthetic-v1"
    assert set(samples["types"]) == {str(n) for n in TYPE_NUMBERS}
    for type_id, found in samples["types"].items():
        for sample in found:
            assert sample["raw"][-1] == lines[sample["line"] - 1].decode("ascii")
            assert sample["golden"]["message_type"] == int(type_id)


def test_type_5_has_a_multipart_sample(samples):
    assert any(len(sample["raw"]) == 2 for sample in samples["types"]["5"])
    assert any(sample["raw"][0].startswith("\\c:") for sample in samples["types"]["1"])


def test_selection_is_deterministic():
    lines = [b"!AIVDM,1,1,,A,x,0*00"] * 3
    golden = [{"line": n, "message_type": 1, "layout": "class_a"} for n in (1, 2, 3)]
    assert select_samples(lines, golden) == select_samples(lines, golden)
    assert [e["line"] for e in select_samples(lines, golden)[1]] == [1]


def test_fragments_can_be_interleaved():
    lines = [
        b"!AIVDM,2,1,3,A,a,0*00",
        b"!AIVDM,1,1,,A,b,0*00",
        b"!AIVDM,2,2,3,A,c,0*00",
    ]
    assert fragment_lines(lines, 3) == [1, 3]
    assert fragment_lines(lines, 2) == [2]


def test_library_outcomes():
    expected = {"message_type": 4, "layout": "base_station", "mmsi": 1}
    assert library_outcome(expected, None) == {"outcome": "missing"}
    assert library_outcome(expected, {"line": 1, "error": "Boom"})["outcome"] == "error"
    assert library_outcome(expected, {"line": 1, "message_type": 1})["outcome"] == "wrong_type"
    assert library_outcome(expected, {"line": 1, "message_type": 4, "unsupported": True})["outcome"] == "unsupported"
    decoded = library_outcome(expected, {"line": 1, "message_type": 4, "mmsi": 2})
    assert decoded["outcome"] == "decoded" and decoded["fields"] == {"mmsi": "wrong"}
    assert "line" not in decoded["record"]


def test_samples_refuse_a_private_dataset(tmp_path):
    (tmp_path / "private-x.json").write_text(json.dumps({"id": "private-x", "visibility": "private", "sha256": "0"}))
    with pytest.raises(SystemExit):
        build_samples(tmp_path / "private-x", {})


def test_pages_degrade_without_samples(tmp_path):
    pages = type_pages(None, [], {})
    assert len(pages) == 28
    assert "no samples" in pages["type-5.html"][1]
    results, out = tmp_path / "results", tmp_path / "site"
    results.mkdir()
    _write_results(results)
    build_site(results, LIBRARIES, out)
    assert "no samples" in (out / "type-21.html").read_text()


def test_library_outputs_show_not_decoded(tmp_path, samples):
    document = json.loads(json.dumps(samples))
    first = document["types"]["9"][0]
    first["libraries"] = {"pyais": {"outcome": "unsupported", "record": {"message_type": 9}}}
    page = type_pages(document, ["pyais"], {"pyais": "pyais 1"})["type-9.html"][1]
    assert "not decoded: unsupported" in page
