import importlib.util
import json
import os
import sys
from pathlib import Path

from ais_bench.ingest import verify

SCRIPT = Path(__file__).parent.parent / "scripts" / "make-private-dataset.py"


def _load():
    spec = importlib.util.spec_from_file_location("make_private_dataset", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _line(stamp: str, data: str) -> bytes:
    return (json.dumps({"metadata": {"received_at": stamp, "source": "x"}, "data": data}) + "\n").encode()


SINGLE = "\\s:A-1,c:1*00\\!AIVDM,1,1,,A,23GR0u0P0006ktpL5qWP0?v00@08,0*40"
FIRST = "!AIVDM,2,1,3,B,abcdefgh,0*00"
SECOND = "!AIVDM,2,2,3,B,ijkl,0*00"


def test_windows_edges_and_orphans(tmp_path):
    module = _load()
    source = tmp_path / "source"
    source.mkdir()
    first = [
        _line("2026-01-01T03:59:59.999999Z", SINGLE),
        _line("2026-01-01T04:00:00.000000Z", SECOND),
        _line("2026-01-01T04:00:01.500000Z", SINGLE),
        _line("2026-01-01T04:59:59.999000Z", FIRST),
    ]
    second = [
        _line("2026-01-01T05:00:00.000000Z", SINGLE),
        _line("2026-01-01T16:00:00.250000Z", SINGLE),
        _line("2026-01-01T04:30:00.000000Z", "!AIVDM,1,1,,A,x,0*00"),
    ]
    (source / "m+0+100.json").write_bytes(b"".join(first))
    (source / "m+0+200.json").write_bytes(b"".join(second))
    os.utime(source / "m+0+100.json", (1767240000, 1767240000))  # 2026-01-01T04:00:00Z
    os.utime(source / "m+0+200.json", (1767243600 + 3600 * 12, 1767243600 + 3600 * 12))
    windows = [
        (module.parse_instant("2026-01-01T04:00:00Z"), module.parse_instant("2026-01-01T05:00:00Z")),
        (module.parse_instant("2026-01-01T16:00:00Z"), module.parse_instant("2026-01-01T17:00:00Z")),
    ]
    out = tmp_path / "out"
    sidecar = module.build(module.Source(str(source)), windows, "t", out, "Test windows")
    assert [w["lines"] for w in sidecar["windows"]] == [4, 1]
    first_window = sidecar["windows"][0]
    assert first_window["out_of_order_lines"] == 1
    assert first_window["orphan_later_fragments_first_seconds"] == 0
    assert sidecar["visibility"] == "private"
    assert sidecar["tag_block_sources"] == {
        "no_tag_block_lines": 3,
        "tag_block_without_source_lines": 0,
        "distinct_sources": 1,
        "ranked_line_counts": [2],
    }
    assert "A-1" not in json.dumps(sidecar)
    assert str(source) not in json.dumps(sidecar)
    assert verify(out / "t") == []
    recipe = json.loads((out / "t.recipe.json").read_text())
    assert recipe["sha256"] == sidecar["sha256"]
    assert [o["name"] for o in recipe["objects"]] == ["m+0+100.json", "m+0+200.json"]
