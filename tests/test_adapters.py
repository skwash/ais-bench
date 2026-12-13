"""Run each adapter over a small synthetic dataset. A test skips when its library is not installed.

Run with the libraries installed: `uv run --group libraries pytest`.
"""

from pathlib import Path

import pytest

from ais_bench.adapters import load_adapter
from ais_bench.dataset_io import read_golden, read_lines
from ais_bench.generator.dataset import generate
from ais_bench.generator.profile import load_profile
from ais_bench.score.accuracy import score

PROFILE = Path(__file__).parent.parent / "profiles" / "realistic-v1.toml"
IMPORTS = {"pyais": "pyais", "libais-py": "ais", "marlin-py": "marlin"}
# Types that each library decodes completely. The others are known gaps, see docs/findings.md.
FULLY_DECODED = {
    "pyais": set(range(1, 28)),
    "libais-py": {1, 2, 3, 4, 5, 7, 9, 10, 11, 12, 13, 14, 16, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27},
    "marlin-py": {1, 2, 3, 5, 9, 18, 19, 21, 24},
}


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    out = tmp_path_factory.mktemp("adapter-dataset")
    generate(load_profile(PROFILE), seed=5, message_count=4000, out_dir=out, dataset_id="t", profile_sha256="x")
    return out / "t"


@pytest.mark.parametrize("name", sorted(IMPORTS))
def test_adapter_decodes_its_supported_types(name, dataset):
    pytest.importorskip(IMPORTS[name])
    adapter = load_adapter(name)
    lines = read_lines(dataset)
    records = [adapter.record(number, native) for number, native in adapter.parse(lines)]
    report = score(read_golden(dataset), records)
    assert report["extra_records"] == 0
    for type_id, stats in report["types"].items():
        assert stats["wrong_type"] == 0, type_id
        if int(type_id) in FULLY_DECODED[name]:
            assert stats["decoded"] == stats["golden"], (name, type_id, stats)


@pytest.mark.parametrize("name", sorted(IMPORTS))
def test_bulk_parse_counts_the_same_messages(name, dataset):
    pytest.importorskip(IMPORTS[name])
    adapter = load_adapter(name)
    lines = read_lines(dataset)
    assert adapter.parse_bulk(lines) == sum(1 for _ in adapter.parse(lines))
