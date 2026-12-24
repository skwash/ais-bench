"""The libais runs join the communication state parts into `radio`.

The adapter test skips when libais is not installed, and the harness test skips when
`scripts/make-native.sh libais` has not run.
"""

import json
import subprocess
from pathlib import Path

import pytest
import zstandard

from ais_bench.adapters import load_adapter
from ais_bench.generator.encode import encode
from ais_bench.generator.nmea import sentences
from ais_bench.generator.schema import MESSAGE_SCHEMAS, Kind

HARNESS = Path(__file__).parent.parent / "native" / "libais" / "build" / "ais-bench-libais"
CS_FILL = 0b1100000000000000110  # M.1371, Message 18 of a carrier sense unit


def _sotdma(sync: int, slot_timeout: int) -> int:
    return sync << 17 | slot_timeout << 14 | 0b10_1101_0110_1001  # A sub message with mixed bits.


def _itdma(sync: int, keep: int) -> int:
    return sync << 17 | 0b1_0110_1001_1011 << 4 | 5 << 1 | keep


def _cases() -> list[tuple[str, int, str, dict, bool]]:
    """(name, type, layout, raw fields, whether the Python binding returns every bit)."""
    sotdma = [(t, _sotdma(t % 4, t)) for t in range(8)]
    itdma = [(keep, _itdma(2, keep)) for keep in (0, 1)]
    cases = []
    for type_id, layout in ((1, "class_a"), (2, "class_a"), (4, "base_station"), (11, "base_station")):
        cases += [(f"{type_id}-sotdma-{t}", type_id, layout, {"radio": radio}, True) for t, radio in sotdma]
    cases += [(f"3-itdma-{k}", 3, "class_a", {"radio": radio}, True) for k, radio in itdma]
    for type_id, layout, extra in (
        (9, "sar_aircraft", {}),
        (18, "class_b", {"cs_unit": 0}),
        (26, "broadcast_plain", {"data": "1" * 40}),
    ):
        for t, radio in sotdma:
            exact = type_id == 9 or (type_id == 26 and t < 2)
            cases.append((f"{type_id}-sotdma-{t}", type_id, layout, {**extra, "radio": radio}, exact))
        for k, radio in itdma:
            cases.append((f"{type_id}-itdma-{k}", type_id, layout, {**extra, "radio": 1 << 19 | radio}, type_id != 18))
    cases.append(("18-cs", 18, "class_b", {"cs_unit": 1, "radio": 1 << 19 | CS_FILL}, True))
    return cases


CASES = _cases()


def _line(type_id: int, layout_name: str, values: dict) -> bytes:
    layout = MESSAGE_SCHEMAS[type_id].layout(layout_name)
    raw = {f.name: "" if f.kind in (Kind.TEXT, Kind.RAW) else 0 for f in layout.fields}
    raw.update(layout.fixed)
    raw.update(mmsi=123456789, **values)
    (sentence,) = sentences(encode(type_id, layout_name, raw))
    return sentence.encode()


LINES = [_line(type_id, layout, values) for _, type_id, layout, values, _ in CASES]


def test_adapter_joins_radio_only_when_the_binding_returns_every_bit():
    pytest.importorskip("ais")
    adapter = load_adapter("libais-py")
    records = {number: adapter.record(number, native) for number, native in adapter.parse(LINES)}
    assert len(records) == len(CASES)
    got = {name: records[n].get("radio") for n, (name, *_) in enumerate(CASES, start=1)}
    assert got == {name: values["radio"] if exact else None for name, _, _, values, exact in CASES}


def test_native_harness_joins_every_radio_status(tmp_path):
    if not HARNESS.exists():
        pytest.skip("the libais harness is not built")
    data = b"".join(line + b"\n" for line in LINES)
    (tmp_path / "t.nmea.zst").write_bytes(zstandard.ZstdCompressor().compress(data))
    out = tmp_path / "records.jsonl"
    subprocess.run([HARNESS, "--dataset", tmp_path / "t", "--records", out], check=True)
    records = {r["line"]: r for r in map(json.loads, out.read_text().splitlines())}
    got = {name: records[n].get("radio") for n, (name, *_) in enumerate(CASES, start=1)}
    assert got == {name: values["radio"] for name, _, _, values, _ in CASES}
