import json
from datetime import UTC, datetime
from pathlib import Path

from ais_bench.maintenance import collect, measure, stable_releases

NOW = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)

PYPI = {
    "releases": {
        "1.0.0": [{"upload_time_iso_8601": "2025-01-10T08:00:00.000000Z"}],
        "1.1.0": [
            {"upload_time_iso_8601": "2025-03-01T08:00:00Z", "yanked": False},
            {"upload_time_iso_8601": "2025-03-02T08:00:00Z", "yanked": False},
        ],
        "1.1.0.post1": [{"upload_time_iso_8601": "2025-04-01T00:00:00Z"}],
        "1.2.0": [{"upload_time_iso_8601": "2025-05-01T00:00:00Z", "yanked": True}],
        "2.0.0rc1": [{"upload_time_iso_8601": "2025-06-01T00:00:00Z"}],
        "2.0.0": [],
    }
}
CRATES = {
    "versions": [
        {"num": "0.3.0", "created_at": "2025-02-01T00:00:00.000000+00:00", "yanked": False},
        {"num": "0.4.0-beta.1", "created_at": "2025-08-01T00:00:00+00:00", "yanked": False},
        {"num": "0.3.1", "created_at": "2025-09-01T00:00:00+00:00", "yanked": True},
    ]
}
NPM = {
    "versions": {"1.0.0": {}, "1.1.0": {}, "2.0.0-next.1": {}},
    "time": {
        "created": "2020-01-01T00:00:00.000Z",
        "modified": "2026-01-01T00:00:00.000Z",
        "1.0.0": "2024-01-01T00:00:00.000Z",
        "1.1.0": "2024-07-01T00:00:00.000Z",
        "2.0.0-next.1": "2025-01-01T00:00:00.000Z",
    },
}


RUBYGEMS = [
    {"number": "1.1.0", "created_at": "2025-04-05T03:26:53.948Z", "prerelease": False, "platform": "ruby"},
    {"number": "1.1.0", "created_at": "2025-04-06T00:00:00.000Z", "prerelease": False, "platform": "java"},
    {"number": "2.0.0.pre1", "created_at": "2025-05-01T00:00:00.000Z", "prerelease": True, "platform": "ruby"},
    {"number": "1.0.0", "created_at": "2020-03-02T13:46:07.698Z", "prerelease": False, "platform": "ruby"},
]


def test_rubygems_releases_skip_prereleases_and_use_the_first_platform():
    releases = stable_releases("rubygems", RUBYGEMS)
    assert set(releases) == {"1.0.0", "1.1.0"}
    assert releases["1.1.0"].day == 5


def test_stable_releases_skip_yanked_and_prereleases():
    pypi = stable_releases("pypi", PYPI)
    assert set(pypi) == {"1.0.0", "1.1.0", "1.1.0.post1"}
    assert pypi["1.1.0"] == datetime(2025, 3, 1, 8, tzinfo=UTC)
    assert set(stable_releases("crates", CRATES)) == {"0.3.0"}
    assert set(stable_releases("npm", NPM)) == {"1.0.0", "1.1.0"}


def test_measure_counts_releases_and_days():
    entry = measure("pypi", "demo", "1.0.0", PYPI, NOW)
    assert entry["latest_version"] == "1.1.0.post1"
    assert entry["latest_release_date"] == "2025-04-01"
    assert entry["releases_behind"] == 2
    assert entry["days_since_latest_release"] == 551
    assert entry["days_since_benchmarked_release"] == 632
    assert entry["retrieved_at"].startswith("2026-10-04T12:00:00")


def test_measure_with_unknown_benchmarked_version():
    entry = measure("npm", "demo", "9.9.9", NPM, NOW)
    assert entry["releases_behind"] is None
    assert entry["benchmarked_release_date"] is None


def test_collect_is_offline_and_reads_run_versions(tmp_path):
    libraries = tmp_path / "libraries"
    libraries.mkdir()
    (libraries / "demo.toml").write_text('name = "demo"\nregistry = "pypi"\npackage = "demo-pkg"\n')
    (libraries / "no-registry.toml").write_text('name = "no-registry"\n')
    (libraries / "broken.toml").write_text('name = "broken"\nregistry = "npm"\npackage = "gone"\n')
    results = tmp_path / "run"
    results.mkdir()
    (results / "demo.perf.synthetic-v1.json").write_text(json.dumps({"library_version": "1.1.0"}))
    urls = []

    def fetch(url: str) -> dict:
        urls.append(url)
        if "gone" in url:
            raise OSError("offline")
        return PYPI

    report = collect(libraries, results, fetch, NOW)
    assert report["as_of"] == "2026-10-04"
    assert set(report["libraries"]) == {"demo", "broken"}
    assert urls == ["https://registry.npmjs.org/gone", "https://pypi.org/pypi/demo-pkg/json"]
    demo = report["libraries"]["demo"]
    assert demo["benchmarked_version"] == "1.1.0"
    assert demo["releases_behind"] == 1
    assert "OSError" in report["libraries"]["broken"]["error"]


def test_every_library_names_a_registry_package():
    import tomllib

    for path in Path(__file__).parent.parent.joinpath("libraries").glob("*.toml"):
        meta = tomllib.loads(path.read_text())
        assert meta["registry"] in ("pypi", "crates", "npm", "rubygems"), path.name
        assert meta["package"], path.name


def test_python_and_compiled_libais_share_one_pypi_fetch():
    urls = []

    def fetch(url: str) -> dict:
        urls.append(url)
        return PYPI

    libraries = Path(__file__).parent.parent / "libraries"
    report = collect(libraries, None, fetch, NOW)
    assert {"libais", "libais-py"} <= set(report["libraries"])
    assert urls.count("https://pypi.org/pypi/libais/json") == 1


def test_every_library_names_a_known_group():
    import tomllib

    from ais_bench.groups import GROUP_ORDER

    for path in Path(__file__).parent.parent.joinpath("libraries").glob("*.toml"):
        assert tomllib.loads(path.read_text())["group"] in GROUP_ORDER, path.name
