from pathlib import Path

import pytest

from ais_bench.ingest import verify

ROOT = Path(__file__).resolve().parent.parent / "datasets"


@pytest.mark.parametrize("name", ["synthetic-v1", "adversarial-v1"])
def test_committed_dataset_matches_its_sidecar(name):
    assert verify(ROOT / name / name) == []
