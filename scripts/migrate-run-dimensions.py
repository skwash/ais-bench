"""Convert a results directory from variant run names to the run model of libraries, tags, and checksum.

The old layout had 11 runs. The new layout has 7 libraries (see `ais_bench/runs.py` and docs/design.md).

| Old run                      | Tags     | Checksum | New file                                             |
|------------------------------|----------|----------|------------------------------------------------------|
| ais-nmea-decoder-notags      | stripped | default  | headline files of `ais-nmea-decoder`                 |
| aisparser-notags             | stripped | default  | headline files of `aisparser`                        |
| ais-nmea-decoder             | as-is    | default  | `ais-nmea-decoder.perf.<dataset>.as-is-default.json` |
| aisparser                    | as-is    | default  | `aisparser.perf.<dataset>.as-is-default.json`        |
| aisparser-checksum           | as-is    | enforce  | `aisparser.perf.<dataset>.as-is-enforce.json`        |
| aisparser-checksum-notags    | stripped | enforce  | `aisparser.perf.<dataset>.stripped-enforce.json`     |

The accuracy, completeness, and robustness files of the three runs that are not headline runs are removed, because
the new model keeps performance only for those configurations. Git history keeps them. The script also rewrites the
`adapter` field, adds `config.tags`, `config.checksum`, and `config.harness_strips_tags`, and updates
`type-samples.json` and `maintenance.json`. A directory in the new layout is left alone, so a second run changes
nothing.

Usage: python scripts/migrate-run-dimensions.py <results dir> [--libraries DIR] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from pathlib import Path

from ais_bench import runs

ROOT = Path(__file__).resolve().parents[1]

# old run -> (library, tags, checksum)
OLD_RUNS = {
    "ais-nmea-decoder-notags": ("ais-nmea-decoder", runs.STRIPPED, runs.DEFAULT),
    "ais-nmea-decoder": ("ais-nmea-decoder", runs.AS_IS, runs.DEFAULT),
    "aisparser-notags": ("aisparser", runs.STRIPPED, runs.DEFAULT),
    "aisparser": ("aisparser", runs.AS_IS, runs.DEFAULT),
    "aisparser-checksum": ("aisparser", runs.AS_IS, runs.ENFORCE),
    "aisparser-checksum-notags": ("aisparser", runs.STRIPPED, runs.ENFORCE),
}
OLD_ONLY_NAMES = ("ais-nmea-decoder-notags", "aisparser-notags", "aisparser-checksum", "aisparser-checksum-notags")
HEADLINE_OLD = {"ais-nmea-decoder-notags": "ais-nmea-decoder", "aisparser-notags": "aisparser"}
NOTE_KEY = "migrated_from"


def is_old_layout(directory: Path) -> bool:
    return any(path.name.split(".", 1)[0] in OLD_ONLY_NAMES for path in directory.glob("*.json"))


def annotate(report: dict, library: str, tags: str, checksum: str, strips: bool, source: str | None = None) -> dict:
    report["adapter"] = library
    config = report.setdefault("config", {})
    config.update({"tags": tags, "checksum": checksum, "harness_strips_tags": strips})
    if source and source != library:
        config[NOTE_KEY] = source
    if strips and source:
        config["tag_stripping"] = "inside the timed passes"
    return report


def plan(directory: Path, libraries: dict[str, dict]) -> tuple[dict[Path, str], list[Path]]:
    """Return ({path: new text}, [paths to delete]). A path that is also deleted must be written after the delete."""
    writes: dict[Path, str] = {}
    deletes: list[Path] = []

    def render(data: dict) -> str:
        return json.dumps(data, indent=2) + "\n"

    for path in sorted(directory.glob("*.json")):
        run, _, rest = path.name.partition(".")
        if run in OLD_RUNS:
            library, tags, checksum = OLD_RUNS[run]
            kind = rest.split(".")[0]
            strips = tags == runs.STRIPPED
            deletes.append(path)
            if run in HEADLINE_OLD:
                data = json.loads(path.read_text())
                if kind in ("perf", "completeness"):
                    data = annotate(data, library, tags, checksum, strips, run)
                writes[directory / f"{library}.{rest}"] = render(data)
            elif kind == "perf":
                dataset = rest.split(".")[1]
                data = annotate(json.loads(path.read_text()), library, tags, checksum, strips, run)
                writes[directory / runs.perf_name(library, dataset, runs.Configuration(tags, checksum))] = render(data)
        elif path.name == "type-samples.json":
            data = json.loads(path.read_text())
            for samples in data["types"].values():
                for sample in samples:
                    found = sample.get("libraries", {})
                    for old, new in HEADLINE_OLD.items():
                        if old in found:
                            found[new] = found.pop(old)
                    for old in OLD_ONLY_NAMES:
                        found.pop(old, None)
            writes[path] = render(data)
        elif path.name == "maintenance.json":
            data = json.loads(path.read_text())
            for old in OLD_ONLY_NAMES:
                data["libraries"].pop(old, None)
            writes[path] = render(data)
        else:
            name = runs.parse_name(path.name)
            is_headline_file = name and name.kind in ("perf", "completeness") and name.configuration is None
            if is_headline_file and name.library in libraries:
                data = json.loads(path.read_text())
                headline = runs.headline(libraries[name.library])
                config = data.setdefault("config", {})
                config.setdefault("tags", headline.tags)
                config.setdefault("checksum", headline.checksum)
                config.setdefault("harness_strips_tags", headline.tags == runs.STRIPPED)
                writes[path] = render(data)
    return writes, deletes


def load_libraries(directory: Path) -> dict[str, dict]:
    return {path.stem: tomllib.loads(path.read_text()) for path in sorted(directory.glob("*.toml"))}


def migrate(directory: Path, libraries: dict[str, dict], dry_run: bool = False) -> int:
    if not is_old_layout(directory):
        print(f"{directory}: already in the run model of libraries, tags, and checksum. Nothing to do.")
        return 0
    writes, deletes = plan(directory, libraries)
    for path in deletes:
        print(f"remove {path.name}")
    for path in writes:
        print(f"write  {path.name}")
    if dry_run:
        print(f"dry run: {len(writes)} files would be written and {len(deletes)} removed.")
        return 0
    for path in deletes:
        path.unlink()
    for path, text in writes.items():
        path.write_text(text)
    print(f"{len(writes)} files written and {len(deletes)} removed.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("results", type=Path)
    parser.add_argument("--libraries", type=Path, default=ROOT / "libraries")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and change nothing.")
    args = parser.parse_args()
    return migrate(args.results, load_libraries(args.libraries), args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
