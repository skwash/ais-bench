import os
import sys
from pathlib import Path

import pytest

from ais_bench.generator.dataset import generate
from ais_bench.generator.profile import load_profile
from ais_bench.perf import run_perf, summarize

PROFILE = Path(__file__).parent.parent / "profiles" / "realistic-v1.toml"
IMPORTS = {"pyais": "pyais", "libais-py": "ais", "marlin-py": "marlin"}


def test_summarize():
    stats = summarize([1.0, 2.0, 3.0, 4.0, 5.0])
    assert (stats["median"], stats["min"], stats["max"], stats["q1"], stats["q3"]) == (3.0, 1.0, 5.0, 2.0, 4.0)
    assert summarize([7.0]) == {"median": 7.0, "mean": 7.0, "min": 7.0, "max": 7.0, "q1": 7.0, "q3": 7.0}


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    out = tmp_path_factory.mktemp("perf")
    generate(load_profile(PROFILE), seed=6, message_count=3000, out_dir=out, dataset_id="t", profile_sha256="x")
    return out / "t"


@pytest.mark.parametrize("name", sorted(IMPORTS))
def test_perf_report_has_consistent_measurements(name, dataset):
    pytest.importorskip(IMPORTS[name])
    cores = sorted(os.sched_getaffinity(0))[:2]
    report = run_perf(
        name, sys.executable, dataset, repeats=2, warmup=0, types=[1, 5], cores=cores, scaling=len(cores) > 1
    )
    assert report["kind"] == "performance"
    assert report["dataset"]["id"] == "t"
    assert report["parse"]["messages_consistent"]
    assert report["parse"]["messages"] == report["extract"]["messages"]
    assert report["parse"]["messages_per_second"]["median"] > 0
    assert report["latency"]["p50_us"] <= report["latency"]["p99_us"] <= report["latency"]["max_us"]
    assert report["import"]["seconds"]["median"] > 0
    assert set(report["by_type"]) == {"1", "5"}
    assert report["memory"]["peak_rss_after_parse_mb"] >= report["memory"]["rss_before_mb"]
    if len(cores) > 1:
        assert [e["processes"] for e in report["scaling"]] == [1, 2]
        assert report["scaling"][0]["efficiency"] == pytest.approx(1.0)


def test_child_timeout_grows_with_the_dataset():
    from ais_bench.perf import CHILD_TIMEOUT_SECONDS, child_timeout

    assert child_timeout(0) == CHILD_TIMEOUT_SECONDS
    assert child_timeout(33_000_000) > 5 * CHILD_TIMEOUT_SECONDS
