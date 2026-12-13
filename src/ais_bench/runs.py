"""Run identity and result file names.

A run is one library measured with one input configuration. Two input dimensions exist:

- tags: `as-is` (the line keeps its NMEA tag block) or `stripped` (the harness removes the tag block first).
- checksum: `default` (the library as it ships), `enforce`, or `ignore`.

Every library has one headline run. It gives the accuracy, completeness, robustness, and headline performance
results. The other configurations of a library give extra performance results only.

File names in a results directory:

| Kind                  | Headline run                          | Extra configuration                          |
|-----------------------|---------------------------------------|----------------------------------------------|
| accuracy, robustness  | `<library>.<kind>.json`               | none                                         |
| completeness          | `<library>.completeness.<dataset>.json` | none                                       |
| performance           | `<library>.perf.<dataset>.json`       | `<library>.perf.<dataset>.<tags>-<checksum>.json` |

The run matrix of a library comes from three keys of `libraries/<library>.toml`:

- `tags_supported` (bool, default false): the library reads tag blocks.
- `checksum_options` (array, default `["default"]`): the checksum modes that the harness can set.
- `default_checksum` (`"enforce"` or `"ignore"`, default `"enforce"`): what the library does without an option.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

AS_IS = "as-is"
STRIPPED = "stripped"
TAGS = (AS_IS, STRIPPED)

DEFAULT = "default"
ENFORCE = "enforce"
IGNORE = "ignore"
CHECKSUMS = (DEFAULT, ENFORCE, IGNORE)

TAG_CAVEAT = "The harness strips tag blocks for libraries that do not read them."


@dataclass(frozen=True, order=True)
class Configuration:
    """The input dimensions of one run."""

    tags: str
    checksum: str = DEFAULT

    def __post_init__(self) -> None:
        if self.tags not in TAGS:
            raise ValueError(f"tags must be one of {TAGS}, not {self.tags!r}")
        if self.checksum not in CHECKSUMS:
            raise ValueError(f"checksum must be one of {CHECKSUMS}, not {self.checksum!r}")

    @property
    def suffix(self) -> str:
        return f"{self.tags}-{self.checksum}"

    @classmethod
    def from_suffix(cls, suffix: str) -> Configuration:
        tags, _, checksum = suffix.rpartition("-")
        return cls(tags, checksum)


@dataclass(frozen=True)
class ResultName:
    """A parsed result file name. `configuration` is set for an extra performance file only."""

    library: str
    kind: str
    dataset: str = ""
    configuration: Configuration | None = None


def load_libraries(libraries_dir: Path) -> dict[str, dict]:
    return {path.stem: tomllib.loads(path.read_text()) for path in sorted(libraries_dir.glob("*.toml"))}


def tags_supported(meta: dict) -> bool:
    return bool(meta.get("tags_supported", False))


def harness_strips_tags(meta: dict) -> bool:
    """True when the library file says that the library does not read tag blocks."""
    return "tags_supported" in meta and not meta["tags_supported"]


def checksum_options(meta: dict) -> tuple[str, ...]:
    """The checksum modes of a library, with `default` first. A library with no option has `default` only."""
    options = list(meta.get("checksum_options", [DEFAULT]))
    unknown = set(options) - set(CHECKSUMS)
    if unknown:
        raise ValueError(f"unknown checksum options {sorted(unknown)}")
    return tuple(dict.fromkeys([DEFAULT, *options]))


def default_checksum(meta: dict) -> str:
    mode = meta.get("default_checksum", ENFORCE)
    if mode not in (ENFORCE, IGNORE):
        raise ValueError(f"default_checksum must be {ENFORCE!r} or {IGNORE!r}, not {mode!r}")
    return mode


def headline(meta: dict) -> Configuration:
    """The headline run reads tag blocks when the library does, and uses the checksum default."""
    return Configuration(AS_IS if tags_supported(meta) else STRIPPED, DEFAULT)


def extra_configurations(meta: dict) -> list[Configuration]:
    """The performance-only runs of a library, in a fixed order.

    A library that reads tag blocks also runs with the tag block stripped. A library with a checksum option runs
    once for each non-default mode, with the tags of the headline run.
    """
    base = headline(meta)
    extras = []
    if tags_supported(meta):
        extras.append(Configuration(STRIPPED, DEFAULT))
    extras += [Configuration(base.tags, mode) for mode in checksum_options(meta) if mode != DEFAULT]
    return extras


def all_configurations(meta: dict) -> list[Configuration]:
    return [headline(meta), *extra_configurations(meta)]


def effective_checksum(meta: dict, configuration: Configuration) -> str:
    """The checksum behavior of a run: `enforce` or `ignore`, with `default` resolved."""
    return default_checksum(meta) if configuration.checksum == DEFAULT else configuration.checksum


def is_headline(meta: dict, configuration: Configuration) -> bool:
    return configuration == headline(meta)


def canonical(meta: dict, configuration: Configuration) -> Configuration:
    """Name the behavior of the library default `default`. For a library that ignores the checksum by default,
    `ignore` is the same run as `default`."""
    if configuration.checksum == default_checksum(meta):
        return Configuration(configuration.tags, DEFAULT)
    return configuration


def check_supported(library: str, meta: dict, configuration: Configuration) -> None:
    """Raise ValueError when the run matrix of the library does not hold the configuration."""
    if configuration not in all_configurations(meta):
        known = ", ".join(c.suffix for c in all_configurations(meta))
        raise ValueError(
            f"{library} has no run with tags={configuration.tags}, checksum={configuration.checksum}. Known: {known}"
        )


def checksum_configurable(meta: dict) -> bool:
    return len(checksum_options(meta)) > 1


def perf_name(library: str, dataset: str, configuration: Configuration | None = None) -> str:
    """The perf file name. `None` names the headline run."""
    suffix = f".{configuration.suffix}" if configuration else ""
    return f"{library}.perf.{dataset}{suffix}.json"


def parse_name(filename: str) -> ResultName | None:
    """Parse a result file name, or return None when the name is not a run file."""
    if not filename.endswith(".json"):
        return None
    parts = filename[: -len(".json")].split(".")
    if len(parts) == 2 and parts[1] in ("accuracy", "robustness"):
        return ResultName(parts[0], parts[1])
    if len(parts) == 3 and parts[1] in ("perf", "completeness"):
        return ResultName(parts[0], parts[1], parts[2])
    if len(parts) == 4 and parts[1] == "perf":
        try:
            return ResultName(parts[0], "perf", parts[2], Configuration.from_suffix(parts[3]))
        except ValueError:
            return None
    return None


def resolve(results_dir: Path) -> dict[str, dict[str, dict]]:
    """Map library -> dataset -> {"headline": path or None, "extras": {Configuration: path}}.

    Only `perf` files count. `extras` holds every configuration found. A configuration that is not in
    `extra_configurations` of the library is a kept measurement outside the run matrix, such as the as-is run of a
    library that does not read tag blocks.
    """
    found: dict[str, dict[str, dict]] = {}
    for path in sorted(results_dir.glob("*.perf.*.json")):
        name = parse_name(path.name)
        if name is None:
            continue
        entry = found.setdefault(name.library, {}).setdefault(name.dataset, {"headline": None, "extras": {}})
        if name.configuration is None:
            entry["headline"] = path
        else:
            entry["extras"][name.configuration] = path
    return found


def missing_extras(results_dir: Path, libraries: dict[str, dict], datasets: list[str]) -> list[str]:
    """Names of the extra perf files that the run matrix expects and the directory lacks."""
    present = resolve(results_dir)
    missing = []
    for library, meta in sorted(libraries.items()):
        for dataset in datasets:
            have = present.get(library, {}).get(dataset, {"extras": {}})["extras"]
            missing += [
                perf_name(library, dataset, config) for config in extra_configurations(meta) if config not in have
            ]
    return missing
