"""Parse, extract, and latency count the same messages: a failure is not a message."""

import json
import subprocess
from pathlib import Path

import pytest
import zstandard

from ais_bench.adapters import load_adapter
from ais_bench.adapters.base import Adapter, ParseFailure
from ais_bench.generator.nmea import frame
from ais_bench.perf import _extract, _latency

ROOT = Path(__file__).parent.parent
IMPORTS = {"pyais": "pyais", "libais-py": "ais", "marlin-py": "marlin"}
HARNESSES = {
    "libais": ROOT / "native" / "libais" / "build" / "ais-bench-libais",
    "marlin": ROOT / "native" / "marlin" / "target" / "release" / "ais-bench-marlin",
}
GOOD = frame("AIVDM,1,1,,A,13u?etPv2;0n:dDPwUM1U1Cb069D,0").encode()
BAD_CHECKSUM = GOOD[:-2] + (b"00" if GOOD[-2:] != b"00" else b"01")
TRUNCATED = frame("AIVDM,1,1,,A,13u?etPv,0").encode()  # A type 1 message that is too short.


class FailingAdapter(Adapter):
    name = "failing"

    def __init__(self) -> None:
        super().__init__()
        self.records = 0

    def parse(self, lines):
        for number, line in enumerate(lines, start=1):
            yield number, ParseFailure(ValueError("bad")) if line == b"bad" else {}

    def convert(self, native):
        return native

    def record(self, line, native):
        self.records += 1
        return super().record(line, native)


def test_no_mode_counts_a_failure():
    adapter = FailingAdapter()
    lines = [b"good", b"bad", b"good"]
    assert adapter.parse_bulk(lines) == 2
    assert _extract(adapter)(lines) == 2
    assert adapter.records == 3  # The error record is still made inside the timed work.
    assert _latency(adapter, lines)["samples"] == 2


@pytest.mark.parametrize("name", sorted(IMPORTS))
def test_adapter_parse_and_extract_agree_on_bad_input(name):
    pytest.importorskip(IMPORTS[name])
    adapter = load_adapter(name)
    lines = [GOOD, BAD_CHECKSUM, TRUNCATED, GOOD]
    assert adapter.parse_bulk(lines) == _extract(adapter)(lines) == _latency(adapter, lines)["samples"]


@pytest.mark.parametrize("name", sorted(HARNESSES))
def test_native_parse_and_extract_agree_on_bad_input(name, tmp_path):
    if not HARNESSES[name].exists():
        pytest.skip(f"the {name} harness is not built")
    data = b"".join(line + b"\n" for line in [GOOD, TRUNCATED, GOOD])
    (tmp_path / "t.nmea.zst").write_bytes(zstandard.ZstdCompressor().compress(data))
    out = tmp_path / "timing.json"
    assemblers = ["harness", "crate"] if name == "marlin" else [None]
    for assembler in assemblers:
        extra = ["--assembler", assembler] if assembler else []
        subprocess.run(
            [HARNESSES[name], "--dataset", tmp_path / "t", "--timing", out, "--repeats", "1", *extra], check=True
        )
        timing = json.loads(out.read_text())
        assert timing["parse"][0]["messages"] == timing["extract"][0]["messages"] == 2, assembler
