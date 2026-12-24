"""Release-date maintenance metrics from the package registries.

The data comes only from the registry release lists (PyPI, crates.io, npm, RubyGems). The command needs the network.
The site build does not: it reads the `maintenance.json` file that this module writes.
"""

from __future__ import annotations

import json
import re
import tomllib
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

SCHEMA_VERSION = 1
USER_AGENT = "ais-bench"
FETCH_TIMEOUT_SECONDS = 30
REGISTRY_URLS = {
    "pypi": "https://pypi.org/pypi/{package}/json",
    "crates": "https://crates.io/api/v1/crates/{package}",
    "npm": "https://registry.npmjs.org/{package}",
    "rubygems": "https://rubygems.org/api/v1/versions/{package}.json",
}

FetchJson = Callable[[str], dict | list]  # RubyGems answers with a list.


def fetch_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT_SECONDS) as response:  # noqa: S310 (fixed https URLs)
        return json.load(response)


def _parse_time(text: str) -> datetime:
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _is_prerelease(registry: str, version: str) -> bool:
    if registry == "pypi":
        stripped = re.sub(r"post\d*|\+.*$", "", version, flags=re.IGNORECASE)
        return bool(re.search(r"[a-z]", stripped, flags=re.IGNORECASE))
    if registry == "rubygems":
        return bool(re.search(r"[a-z]", version, flags=re.IGNORECASE))
    return "-" in version.split("+")[0]


def stable_releases(registry: str, payload: dict) -> dict[str, datetime]:
    """Map each stable, not-yanked version to its release time (UTC)."""
    found: dict[str, datetime] = {}
    if registry == "pypi":
        for version, files in payload["releases"].items():
            times = [_parse_time(f["upload_time_iso_8601"]) for f in files if not f.get("yanked")]
            if times:
                found[version] = min(times)
    elif registry == "crates":
        for entry in payload["versions"]:
            if not entry.get("yanked"):
                found[entry["num"]] = _parse_time(entry["created_at"])
    elif registry == "npm":
        published = payload.get("versions", {})
        for version, text in payload["time"].items():
            if version not in ("created", "modified") and (not published or version in published):
                found[version] = _parse_time(text)
    elif registry == "rubygems":
        # The list holds no yanked versions. A version has one entry for each platform.
        for entry in payload:
            if not entry.get("prerelease"):
                time = _parse_time(entry["created_at"])
                found[entry["number"]] = min(time, found.get(entry["number"], time))
    else:
        raise ValueError(f"unknown registry {registry}")
    return {v: t for v, t in found.items() if not _is_prerelease(registry, v)}


def measure(registry: str, package: str, benchmarked_version: str | None, payload: dict, now: datetime) -> dict:
    """Release facts for one package. Days are whole days between `now` and the release date."""
    releases = stable_releases(registry, payload)
    if not releases:
        raise ValueError(f"{registry}:{package} has no stable release")
    latest_version, latest_time = max(releases.items(), key=lambda item: item[1])
    benchmarked_time = releases.get(benchmarked_version) if benchmarked_version else None
    behind = sum(1 for t in releases.values() if t > benchmarked_time) if benchmarked_time else None
    return {
        "package": package,
        "registry": registry,
        "benchmarked_version": benchmarked_version,
        "benchmarked_release_date": benchmarked_time.date().isoformat() if benchmarked_time else None,
        "latest_version": latest_version,
        "latest_release_date": latest_time.date().isoformat(),
        "releases_behind": behind,
        "days_since_latest_release": (now.date() - latest_time.date()).days,
        "days_since_benchmarked_release": (now.date() - benchmarked_time.date()).days if benchmarked_time else None,
        "retrieved_at": now.isoformat(timespec="seconds"),
    }


def benchmarked_versions(results_dir: Path) -> dict[str, str]:
    """Installed library versions that the run recorded in its performance reports."""
    versions: dict[str, str] = {}
    for path in sorted(results_dir.glob("*.perf.*.json")):
        report = json.loads(path.read_text())
        if "library_version" in report:
            versions.setdefault(path.name.split(".")[0], report["library_version"])
    return versions


def collect(
    libraries_dir: Path,
    results_dir: Path | None = None,
    fetch: FetchJson = fetch_json,
    now: datetime | None = None,
) -> dict:
    """Build the maintenance report. A failed lookup becomes an `error` entry and the others continue."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    versions = benchmarked_versions(results_dir) if results_dir else {}
    payloads: dict[tuple[str, str], dict] = {}
    entries: dict[str, dict] = {}
    for path in sorted(libraries_dir.glob("*.toml")):
        meta = tomllib.loads(path.read_text())
        if "registry" not in meta:
            continue
        registry, package, name = meta["registry"], meta["package"], path.stem
        try:
            if (registry, package) not in payloads:
                payloads[(registry, package)] = fetch(REGISTRY_URLS[registry].format(package=package))
            entries[name] = measure(registry, package, versions.get(name), payloads[(registry, package)], now)
        except Exception as error:  # noqa: BLE001 (one registry failure must not stop the other libraries)
            entries[name] = {
                "package": package,
                "registry": registry,
                "retrieved_at": now.isoformat(timespec="seconds"),
                "error": f"{type(error).__name__}: {error}",
            }
    return {"schema": SCHEMA_VERSION, "as_of": now.date().isoformat(), "libraries": entries}
