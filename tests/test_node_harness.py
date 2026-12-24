"""Run the Node harness over a small dataset. A test skips when Node or the pinned libraries are not installed.

Install the libraries with `scripts/make-node.sh`, with Node 22 or newer.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from ais_bench.dataset_io import read_cases, read_golden
from ais_bench.generator.dataset import generate
from ais_bench.generator.profile import load_profile
from ais_bench.perf import harness_report, pinned_to
from ais_bench.score.accuracy import score

ROOT = Path(__file__).parent.parent
PROFILE = ROOT / "profiles" / "realistic-v1.toml"
HARNESS = ROOT / "harnesses/node/harness.mjs"
ADVERSARIAL = ROOT / "datasets/adversarial-v1/adversarial-v1"
LIBRARIES = ("ais-nmea-decoder", "aisparser")
BODY = "!AIVDM,1,1,,B,15MqhT0026:Otl8EoR4<H?vL0<1h,0*18"
NODE = os.environ.get("NODE") or shutil.which("node")
needs_node = pytest.mark.skipif(
    NODE is None or not (ROOT / "harnesses/node/node_modules").is_dir(), reason="Node harness libraries not installed"
)


def run_harness(library: str, mode: str, *args: str) -> str:
    command = [NODE, "--expose-gc", str(HARNESS), library, mode, *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    out = tmp_path_factory.mktemp("node-dataset")
    generate(load_profile(PROFILE), seed=5, message_count=3000, out_dir=out, dataset_id="t", profile_sha256="x")
    return out / "t"


@needs_node
@pytest.mark.parametrize("library", LIBRARIES)
def test_records_are_scored_by_the_standard_scorer(library, dataset, tmp_path):
    records_path = tmp_path / "records.jsonl"
    run_harness(library, "records", "--dataset", str(dataset), "--out", str(records_path))
    records_path.read_bytes().decode("ascii")
    # The scorer reads records as ASCII JSON. The harness writes error records for lines that the library rejects.
    records = list(read_records_file(records_path))
    assert records
    assert not any("adapter_error" in record for record in records)
    assert all("error_module" in record for record in records if "error" in record)
    report = score(read_golden(dataset), records)
    assert report["totals"]["wrong_type"] == 0
    assert report["totals"]["decoded"] > 0
    for stats in report["types"].values():
        for field in ("mmsi", "lat", "lon"):
            assert not stats["fields"].get(field, {}).get("wrong"), (library, field)


def read_records_file(path: Path):
    for line in path.read_text(encoding="ascii").splitlines():
        yield json.loads(line)


@needs_node
def test_checksum_enforce_rejects_a_bad_checksum_and_default_accepts_it():
    line = "!AIVDM,1,1,,B,15MqhT0026:Otl8EoR4<H?vL0<1h,0*2D"
    for mode, expected in (("default", True), ("ignore", True), ("enforce", False)):
        script = (
            "import('./adapters/aisparser.mjs').then(async (m) => {"
            f"const d = m.create(m.resolveOptions('{mode}'));"
            f"const r = d.parse({json.dumps(line)});"
            "console.log(d.outcome(r) === 0);})"
        )
        result = subprocess.run(
            [NODE, "-e", script], cwd=ROOT / "harnesses/node", check=True, capture_output=True, text=True
        )
        assert (result.stdout.strip() == "true") is expected, mode


@needs_node
def test_a_library_without_a_checksum_option_rejects_the_mode():
    script = (
        "import('./adapters/ais-nmea-decoder.mjs').then((m) => {"
        "let message = '';"
        "try { m.resolveOptions('enforce'); } catch (error) { message = error.message; }"
        "console.log(JSON.stringify(message));});"
    )
    assert "no checksum option" in run_node(script)


TAG_BLOCK = "\\s:a,c:1*7F\\"


def run_node(script: str):
    cwd = ROOT / "harnesses/node"
    result = subprocess.run([NODE, "-e", script], cwd=cwd, check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


@needs_node
def test_strip_tag_block_follows_the_native_rule():
    lines = [TAG_BLOCK + BODY, BODY, TAG_BLOCK.rstrip("\\")]
    script = (
        "import('./lib/tagblock.mjs').then((m) => "
        f"console.log(JSON.stringify({json.dumps(lines)}.map(m.stripTagBlock))));"
    )
    assert run_node(script) == [BODY, BODY, TAG_BLOCK.rstrip("\\")]


@needs_node
@pytest.mark.parametrize("library", LIBRARIES)
def test_stripped_tags_decode_more_lines_than_as_is(library, dataset, tmp_path):
    counts = {}
    for tags in ("as-is", "stripped"):
        records_path = tmp_path / f"{tags}.jsonl"
        run_harness(library, "records", "--tags", tags, "--dataset", str(dataset), "--out", str(records_path))
        counts[tags] = sum("error" not in record for record in read_records_file(records_path))
    assert counts["stripped"] > counts["as-is"] > 0


@needs_node
def test_the_harness_rejects_unknown_options(dataset):
    for option in (("--tags", "plain"), ("--checksum", "strict")):
        command = [NODE, "--expose-gc", str(HARNESS), "aisparser", "info", *option]
        assert subprocess.run(command, capture_output=True).returncode != 0


@needs_node
@pytest.mark.parametrize("library", LIBRARIES)
def test_cases_mode_prints_one_json_line_per_case(library):
    total = len(read_cases(ADVERSARIAL))
    output = run_harness(library, "cases", "--dataset", str(ADVERSARIAL), "--start", str(total - 3))
    results = [json.loads(line) for line in output.splitlines()]
    assert [r["case"] for r in results] == [total - 3, total - 2, total - 1]
    assert all("records" in r for r in results)


@needs_node
def test_bench_mode_reports_one_pass_of_each_kind(dataset):
    result = json.loads(run_harness("aisparser", "bench", "--dataset", str(dataset), "--warmup", "1", "--latency"))
    assert result["parse"]["messages"] == result["extract"]["messages"] > 0
    assert result["parse"]["wall_s"] > 0
    assert result["latency"]["p50_us"] <= result["latency"]["p99_us"] <= result["latency"]["max_us"]


@needs_node
def test_bench_mode_times_a_stripped_run(dataset):
    result = json.loads(
        run_harness("aisparser", "bench", "--tags", "stripped", "--dataset", str(dataset), "--warmup", "0")
    )
    plain = json.loads(run_harness("aisparser", "bench", "--dataset", str(dataset), "--warmup", "0"))
    assert result["parse"]["messages"] > plain["parse"]["messages"]


@needs_node
def test_info_has_the_build_block():
    info = json.loads(run_harness("ais-nmea-decoder", "info"))
    assert info["library_version"] == "2.1.3"
    assert info["build"]["package_integrity"].startswith("sha512-")
    assert info["build"]["flags"] == "--expose-gc"


def test_harness_report_has_the_perf_shape(dataset):
    run = {"wall_s": 0.5, "cpu_s": 0.4, "messages": 10}
    report = harness_report(
        mode="node",
        adapter="demo",
        library_version="1",
        build={"runtime": "node"},
        sidecar=json.loads(Path(f"{dataset}.json").read_text()),
        config={"repeats": 2, "warmup": 2},
        memory={"peak_rss_after_parse_mb": 1.0},
        parse_runs=[run, run],
        extract_runs=[run, run],
        latency={"samples": 1},
    )
    assert report["kind"] == "performance"
    assert report["build"] == {"runtime": "node"}
    assert report["config"]["warmup"] == 2
    assert report["parse"]["messages_consistent"]
    assert report["latency"] == {"samples": 1}


def test_pinned_to():
    assert pinned_to(None) is None
    assert callable(pinned_to(0))


@needs_node
def test_run_node_completeness_writes_counts_and_removes_records(dataset, tmp_path):
    out, report_path = tmp_path / "out", tmp_path / "completeness.json"
    command = [
        sys.executable, str(ROOT / "scripts/run-harness.py"), "aisparser", str(out),
        "--dataset", str(dataset), "--repeats", "1", "--warmup", "0", "--no-records",
        "--completeness", str(report_path),
    ]  # fmt: skip
    subprocess.run(command, check=True, capture_output=True, env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    report = json.loads(report_path.read_text())
    assert report["adapter"] == "aisparser"
    assert report["dataset"] == "t"
    assert not list(out.glob("*.records.*"))
    assert (out / "aisparser.perf.t.json").exists()


@needs_node
def test_run_node_writes_an_extra_configuration_as_a_named_perf_file(dataset, tmp_path):
    out = tmp_path / "out"
    command = [
        sys.executable, str(ROOT / "scripts/run-harness.py"), "aisparser", str(out),
        "--dataset", str(dataset), "--repeats", "1", "--warmup", "0", "--no-records", "--checksum", "enforce",
    ]  # fmt: skip
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    subprocess.run(command, check=True, capture_output=True, env=env)
    report = json.loads((out / "aisparser.perf.t.stripped-enforce.json").read_text())
    assert report["config"]["tags"] == "stripped" and report["config"]["checksum"] == "enforce"
    assert report["config"]["harness_strips_tags"] is True
    assert not (out / "aisparser.perf.t.json").exists()
    refused = subprocess.run([*command[:-2], "--checksum", "ignore"], capture_output=True, env=env)
    assert refused.returncode == 0  # `ignore` is the library default, so it is the headline run
    assert (out / "aisparser.perf.t.json").exists()
    records = subprocess.run(
        [*command[:-1], "enforce", "--adversarial", str(ADVERSARIAL)], capture_output=True, env=env
    )
    assert records.returncode != 0
