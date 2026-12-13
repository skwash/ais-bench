"""Rename the runs of a results directory from the old run names to the new run names.

Old names: `libais` (Python binding), `marlin` (Python binding), `libais-native` (C++), `marlin-native` (Rust).
New names: `libais-py`, `marlin-py`, `libais` (C++), `marlin` (Rust).

The script renames each `<run>.*` file and rewrites the `adapter` field of perf and completeness results. It also
rewrites the run keys of `maintenance.json`. The script finds the old layout from the files `libais-native.*` and
`marlin-native.*`. A directory in the new layout is left alone, so a second run changes nothing.

Usage: python scripts/rename-run-files.py <results dir> [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RENAMES = {
    "libais": "libais-py",
    "marlin": "marlin-py",
    "libais-native": "libais",
    "marlin-native": "marlin",
}
OLD_LAYOUT_MARKERS = ("libais-native", "marlin-native")


def is_old_layout(directory: Path) -> bool:
    return any(path.name.split(".", 1)[0] in OLD_LAYOUT_MARKERS for path in directory.glob("*.json"))


def plan(directory: Path) -> list[tuple[Path, Path, str]]:
    """Return (source, destination, new text) for every file that changes."""
    changes = []
    for path in sorted(directory.glob("*.json")):
        stem, dot, rest = path.name.partition(".")
        text = path.read_text()
        if path.name == "maintenance.json":
            data = json.loads(text)
            data["libraries"] = {RENAMES.get(name, name): entry for name, entry in data["libraries"].items()}
            new_text = json.dumps(data, indent=2) + "\n"
        elif stem in RENAMES:
            data = json.loads(text)
            if "adapter" in data:
                data["adapter"] = RENAMES[data["adapter"]] if data["adapter"] in RENAMES else data["adapter"]
            new_text = json.dumps(data, indent=2) + "\n"
        else:
            continue
        destination = directory / f"{RENAMES.get(stem, stem)}{dot}{rest}"
        changes.append((path, destination, new_text))
    return changes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("results", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and change nothing.")
    args = parser.parse_args()
    if not is_old_layout(args.results):
        print(f"{args.results}: already in the new layout. Nothing to do.")
        return 0
    changes = plan(args.results)
    for source, destination, _ in changes:
        print(f"{source.name} -> {destination.name}")
    if args.dry_run:
        print(f"dry run: {len(changes)} files would change.")
        return 0
    # Write every destination before any source is deleted, because new and old names overlap.
    destinations = {destination for _, destination, _ in changes}
    staged = {destination: text for _, destination, text in changes}
    for source, _, _ in changes:
        if source not in destinations:
            source.unlink()
    for destination, text in staged.items():
        destination.write_text(text)
    print(f"{len(changes)} files changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
