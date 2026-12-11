import importlib.util
from pathlib import Path

from ais_bench.ingest import verify, write_dataset

RECIPE_DIR = Path(__file__).parent.parent / "datasets" / "vernon-2016"


def test_write_then_verify(tmp_path):
    lines = [(1000, b"!AIVDM,1,1,,A,23GR0u0P0006ktpL5qWP0?v00@08,0*40"), (2000, b"junk")]
    sidecar = write_dataset(lines, tmp_path, "x", "public", "MIT", "test")
    assert sidecar["lines"] == 2
    assert sidecar["message_counts"] == {"2": 1}
    assert verify(tmp_path / "x", sidecar["sha256"]) == []
    assert verify(tmp_path / "x", "0" * 64)


def test_verify_detects_changed_data(tmp_path):
    write_dataset([(1, b"a")], tmp_path, "x", "public", "MIT", "test")
    sidecar_path = tmp_path / "x.json"
    sidecar_path.write_text(
        sidecar_path.read_text().replace('"lines": 1', '"bytes": 99, "lines": 1').replace('"bytes": 4,', "")
    )
    assert verify(tmp_path / "x")


def test_vernon_conversion():
    spec = importlib.util.spec_from_file_location("vernon_convert", RECIPE_DIR / "convert.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    raw = (
        b"2016-03-29 00:00:00, !AIVDM,1,1,,A,23GR0u0P0006ktpL5qWP0?v00@08,0*40\r\n\r\n"
        b"2016-03-29 00:00:02, !AIVDM,1,1,,B,x,0*00\r\n"
    )
    assert module.convert(raw) == [
        (1459202400000, b"!AIVDM,1,1,,A,23GR0u0P0006ktpL5qWP0?v00@08,0*40"),
        (1459202402000, b"!AIVDM,1,1,,B,x,0*00"),
    ]
