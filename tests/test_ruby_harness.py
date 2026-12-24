"""Run the Ruby harness over a small input. A test skips when Ruby or the pinned library is not installed.

Install the library with `scripts/make-ruby.sh`.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import zstandard

from ais_bench.dataset_io import read_cases, read_golden
from ais_bench.generator.dataset import generate
from ais_bench.generator.profile import load_profile
from ais_bench.score.accuracy import score

ROOT = Path(__file__).parent.parent
PROFILE = ROOT / "profiles" / "realistic-v1.toml"
HARNESS = ROOT / "harnesses/ruby/harness.rb"
ADVERSARIAL = ROOT / "datasets/adversarial-v1/adversarial-v1"
RUBY = os.environ.get("RUBY") or shutil.which("ruby")
pytestmark = pytest.mark.skipif(
    RUBY is None or not (ROOT / "harnesses/ruby/vendor/bundle").is_dir(), reason="Ruby harness library not installed"
)
BODY = "AIVDM,1,1,,B,15MqhT0026:Otl8EoR4<H?vL0<1h,0"


def sentence(body: str) -> str:
    checksum = 0
    for character in body:
        checksum ^= ord(character)
    return f"!{body}*{checksum:02X}"


def run_harness(mode: str, *args: str) -> str:
    command = [RUBY, str(HARNESS), "nmea_plus", mode, *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def records_of(lines: list[str], tmp_path: Path, *args: str) -> list[dict]:
    prefix, out = tmp_path / "input", tmp_path / "records.jsonl"
    data = "".join(f"{line}\n" for line in lines).encode("latin-1")
    Path(f"{prefix}.nmea.zst").write_bytes(zstandard.ZstdCompressor().compress(data))
    run_harness("records", "--dataset", str(prefix), "--out", str(out), *args)
    return [json.loads(line) for line in out.read_text(encoding="ascii").splitlines()]


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    out = tmp_path_factory.mktemp("ruby-dataset")
    generate(load_profile(PROFILE), seed=5, message_count=3000, out_dir=out, dataset_id="t", profile_sha256="x")
    return out / "t"


def test_records_are_scored_by_the_standard_scorer(dataset, tmp_path):
    out = tmp_path / "records.jsonl"
    run_harness("records", "--tags", "stripped", "--dataset", str(dataset), "--out", str(out))
    records = [json.loads(line) for line in out.read_text(encoding="ascii").splitlines()]
    assert records
    assert not any("adapter_error" in record for record in records)
    report = score(read_golden(dataset), records)
    assert report["totals"]["decoded"] > 0
    for type_id in ("1", "18", "24"):
        stats = report["types"].get(type_id) or report["types"].get(int(type_id))
        for field in ("mmsi", "lat", "lon", "name"):
            assert not stats["fields"].get(field, {}).get("wrong"), (type_id, field)


def test_checksum_enforce_rejects_a_bad_checksum_and_default_accepts_it(tmp_path):
    line = f"!{BODY}*00"
    assert "error" not in records_of([line], tmp_path)[0]
    assert records_of([line], tmp_path, "--checksum", "enforce")[0]["error"].startswith("NmeaPlusAdapter::Checksum")


def test_an_exception_gives_an_error_record_and_the_reader_goes_on(tmp_path):
    records = records_of([sentence("AIVDM,1,1,,A,,0"), sentence(BODY)], tmp_path)
    assert [record["line"] for record in records] == [1, 2]
    assert records[0]["error_module"] == "builtins"
    assert records[1]["message_type"] == 1


def test_an_unsupported_type_is_marked(tmp_path):
    # Type 25, a single slot binary message.
    records = records_of([sentence("AIVDM,1,1,,A,I6SWVNP001a3P8FEKNf=Qb0@00S8,0")], tmp_path)
    assert records == [{"line": 1, "message_type": 25, "unsupported": True}]


def test_cases_mode_prints_one_json_line_per_case():
    total = len(read_cases(ADVERSARIAL))
    output = run_harness("cases", "--dataset", str(ADVERSARIAL), "--start", str(total - 3))
    results = [json.loads(line) for line in output.splitlines()]
    assert [r["case"] for r in results] == [total - 3, total - 2, total - 1]


def test_bench_mode_reports_one_pass_of_each_kind(dataset):
    args = ("--tags", "stripped", "--dataset", str(dataset), "--warmup", "0", "--latency")
    result = json.loads(run_harness("bench", *args))
    assert result["parse"]["messages"] == result["extract"]["messages"] > 0
    assert result["latency"]["p50_us"] <= result["latency"]["max_us"]


def test_info_has_the_build_block():
    info = json.loads(run_harness("info"))
    assert info["library_version"] == "1.1.1"
    assert info["build"]["package_integrity"].startswith("sha256-")
