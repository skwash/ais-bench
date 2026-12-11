"""Decode a dataset with one adapter, and survive a library that crashes the process.

The parent starts a child that decodes and writes one record per line. When the child dies, the parent
records an error at the line the child was working on, and starts a new child after that line.
A multipart message that was in progress at that point is lost.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from ais_bench.dataset_io import read_lines


def decode_child(adapter_name: str, dataset: Path, skip: int, records_path: Path, progress_path: Path) -> None:
    from ais_bench.adapters import load_adapter

    adapter = load_adapter(adapter_name)
    lines = read_lines(dataset)[skip:]
    with records_path.open("a", encoding="ascii") as records, progress_path.open("w") as progress:
        for number, native in adapter.parse(lines):
            line = number + skip
            progress.seek(0)
            progress.write(str(line))
            progress.flush()
            records.write(json.dumps(adapter.record(line, native), separators=(",", ":")) + "\n")
            records.flush()


def decode_supervised(adapter_name: str, dataset: Path, records_path: Path) -> dict:
    """Write the records of every line to `records_path`. Return the run statistics."""
    progress_path = records_path.with_suffix(".progress")
    records_path.write_text("")
    crashes: list[int] = []
    skip = 0
    started = time.perf_counter()
    while True:
        progress_path.write_text("0")
        command = [sys.executable, "-m", "ais_bench.cli", "decode-child", "--adapter", adapter_name]
        command += ["--dataset", str(dataset), "--skip", str(skip), "--records", str(records_path)]
        command += ["--progress", str(progress_path)]
        result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode == 0:
            break
        line = int(progress_path.read_text() or 0)
        if line <= skip:
            raise SystemExit(f"{adapter_name} failed with exit code {result.returncode} before any message")
        crashes.append(line)
        error = f"Crash: the process ended with exit code {result.returncode}"
        with records_path.open("a", encoding="ascii") as records:
            records.write(json.dumps({"line": line, "error": error, "error_module": "ais_bench"}) + "\n")
        skip = line
    progress_path.unlink(missing_ok=True)
    return {"seconds": round(time.perf_counter() - started, 3), "crashes": crashes}
