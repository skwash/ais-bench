"""Performance measurement.

Each measurement runs in a fresh child process in the library's own
environment. The child loads the dataset into memory before any timer starts,
so the timings cover parsing and not disk or decompression.

Modes:

- parse: the library's fastest idiomatic path, with no conversion. The result is
  the library's native message objects.
- extract: parse, then convert every message to the canonical record. This adds
  the adapter's conversion cost, which is the same kind of work for every library.
- latency: the time between consecutive messages in the per-line streaming path.

No mode counts a `ParseFailure` as a message. The time that it takes to make the
failure and its error record stays in the measured time.
"""

from __future__ import annotations

import gc
import json
import os
import platform
import resource
import statistics
import subprocess
import sys
import time
from array import array
from pathlib import Path

from ais_bench import __version__
from ais_bench.adapters import load_adapter
from ais_bench.adapters.base import ParseFailure
from ais_bench.dataset_io import read_lines, read_sidecar
from ais_bench.describe import message_types_by_line
from ais_bench.tagblock import strip_tag_blocks

SCHEMA_VERSION = 1
IMPORT_RUNS = 5
SCALING_PASSES = 3
CHILD_TIMEOUT_SECONDS = 3600
CHILD_TIMEOUT_SECONDS_PER_MILLION_LINES = 600


def child_timeout(lines: int) -> float:
    """Return the time limit of a measurement child. A large dataset needs more time than a small one."""
    return CHILD_TIMEOUT_SECONDS + CHILD_TIMEOUT_SECONDS_PER_MILLION_LINES * lines / 1_000_000


def _rss_mb() -> float:
    with open("/proc/self/statm") as stream:
        pages = int(stream.read().split()[1])
    return round(pages * os.sysconf("SC_PAGE_SIZE") / 1_048_576, 1)


def _peak_rss_mb() -> float:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def _timed_pass(run, lines) -> dict:
    gc.collect()
    wall_start, cpu_start = time.perf_counter(), time.process_time()
    messages = run(lines)
    cpu = time.process_time() - cpu_start
    wall = time.perf_counter() - wall_start
    return {"wall_s": wall, "cpu_s": cpu, "messages": messages}


def _repeat(run, lines, repeats: int, warmup: int) -> list[dict]:
    for _ in range(warmup):
        run(lines)
    return [_timed_pass(run, lines) for _ in range(repeats)]


def _latency(adapter, lines) -> dict:
    gaps = array("q")
    previous = time.perf_counter_ns()
    for _, native in adapter.parse(lines):
        if isinstance(native, ParseFailure):
            continue  # Its time goes to the gap of the next message.
        now = time.perf_counter_ns()
        gaps.append(now - previous)
        previous = time.perf_counter_ns()
    ordered = sorted(gaps)
    if not ordered:
        return {"samples": 0}

    def percentile(p: float) -> float:
        return round(ordered[int(p / 100 * (len(ordered) - 1))] / 1000, 2)

    return {
        "samples": len(ordered),
        "p50_us": percentile(50),
        "p90_us": percentile(90),
        "p99_us": percentile(99),
        "p999_us": percentile(99.9),
        "max_us": round(ordered[-1] / 1000, 2),
    }


def _extract(adapter):
    def run(lines) -> int:
        count = 0
        for number, native in adapter.parse(lines):
            adapter.record(number, native)
            count += not isinstance(native, ParseFailure)
        return count

    return run


def child_import_only(adapter_name: str) -> dict:
    began = time.perf_counter()
    adapter = load_adapter(adapter_name)
    return {"import_seconds": time.perf_counter() - began, "version": adapter.version()}


def child_measure(
    adapter_name: str,
    prefix: Path,
    repeats: int,
    warmup: int,
    types: list[int],
    tags: str = "as-is",
    checksum: str = "default",
) -> dict:
    began = time.perf_counter()
    adapter = load_adapter(adapter_name, checksum)
    import_seconds = time.perf_counter() - began
    lines = read_lines(prefix)
    if tags == "stripped":
        lines = strip_tag_blocks(lines)
    gc.collect()
    rss_before = _rss_mb()
    parse = _repeat(adapter.parse_bulk, lines, repeats, warmup)
    peak_after_parse = _peak_rss_mb()
    result = {
        "import_seconds": import_seconds,
        "library_version": adapter.version(),
        "rss_before_mb": rss_before,
        "peak_rss_after_parse_mb": peak_after_parse,
        "parse": parse,
        "extract": _repeat(_extract(adapter), lines, repeats, warmup),
        "latency": _latency(adapter, lines),
    }
    if types:
        by_line = message_types_by_line(lines)
        result["by_type"] = {}
        for type_id in types:
            subset = [line for line, t in zip(lines, by_line, strict=True) if t == type_id]
            if subset:
                result["by_type"][str(type_id)] = {
                    "lines": len(subset),
                    "runs": _repeat(adapter.parse_bulk, subset, repeats, warmup),
                }
    return result


def child_scaling_worker(adapter_name: str, prefix: Path) -> None:
    """Warm up, tell the parent, wait for `go`, then decode the dataset repeatedly."""
    adapter = load_adapter(adapter_name)
    lines = read_lines(prefix)
    adapter.parse_bulk(lines)
    print("ready", flush=True)
    sys.stdin.readline()
    gc.collect()
    started = time.monotonic()
    messages = sum(adapter.parse_bulk(lines) for _ in range(SCALING_PASSES))
    print(json.dumps({"start": started, "end": time.monotonic(), "messages": messages}), flush=True)


def pin(core: int | None) -> None:
    if core is not None:
        os.sched_setaffinity(0, {core})


def pinned_to(cpu: int | None):
    """Return a `preexec_fn` that pins a child process to one CPU, or None when `cpu` is None."""
    return (lambda: os.sched_setaffinity(0, {cpu})) if cpu is not None else None


def harness_report(
    *,
    mode: str,
    adapter: str,
    library_version: str,
    build: dict,
    sidecar: dict,
    config: dict,
    memory: dict,
    parse_runs: list[dict],
    extract_runs: list[dict],
    **extra: object,
) -> dict:
    """Build the report of an external harness (`mode` is `native` or `node`).

    It has the shape of `run_perf` plus a `build` block. `extra` adds sections such as `import` and `latency`.
    """
    lines = sidecar["lines"]
    return {
        "schema": SCHEMA_VERSION,
        "kind": "performance",
        "mode": mode,
        "tool": tool_info(),
        "machine": machine_profile(),
        "adapter": adapter,
        "library_version": library_version,
        "build": build,
        "dataset": {k: sidecar[k] for k in ("id", "visibility", "lines", "bytes", "sha256") if k in sidecar},
        "config": config,
        "memory": memory,
        "parse": summarize_runs(parse_runs, lines),
        "extract": summarize_runs(extract_runs, lines),
        **extra,
    }


def summarize(values: list[float]) -> dict:
    ordered = sorted(values)
    if len(ordered) >= 4:
        q1, _, q3 = statistics.quantiles(ordered, n=4, method="inclusive")
    else:
        q1, q3 = ordered[0], ordered[-1]
    return {
        "median": statistics.median(ordered),
        "mean": statistics.fmean(ordered),
        "min": ordered[0],
        "max": ordered[-1],
        "q1": q1,
        "q3": q3,
    }


def summarize_runs(runs: list[dict], lines: int) -> dict:
    messages = runs[0]["messages"]
    return {
        "messages": messages,
        "messages_consistent": all(r["messages"] == messages for r in runs),
        "messages_per_second": summarize([r["messages"] / r["wall_s"] for r in runs]),
        "lines_per_second": summarize([lines / r["wall_s"] for r in runs]),
        "cpu_us_per_message": summarize([r["cpu_s"] / max(r["messages"], 1) * 1e6 for r in runs]),
        "wall_seconds": summarize([r["wall_s"] for r in runs]),
    }


def machine_profile() -> dict:
    model = ""
    with open("/proc/cpuinfo") as stream:
        for line in stream:
            if line.startswith("model name"):
                model = line.split(":", 1)[1].strip()
                break
    siblings = Path("/sys/devices/system/cpu/cpu0/topology/thread_siblings_list")
    governor = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
    with open("/proc/meminfo") as stream:
        memory_kb = int(stream.readline().split()[1])
    return {
        "cpu_model": model,
        "logical_cpus": os.cpu_count(),
        "allowed_cpus": len(os.sched_getaffinity(0)),
        "thread_siblings_of_cpu0": siblings.read_text().strip() if siblings.exists() else None,
        "threads_per_core": len(siblings.read_text().strip().split(",")) if siblings.exists() else None,
        "cpu_governor": governor.read_text().strip() if governor.exists() else None,
        "memory_gb": round(memory_kb / 1_048_576, 1),
        "kernel": platform.release(),
        "machine": platform.machine(),
    }


def tool_info() -> dict:
    root = Path(__file__).resolve().parents[2]

    def git(*args: str) -> str | None:
        try:
            return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None

    status = git("status", "--porcelain", "--untracked-files=no", "--", ".", ":!results", ":!data")
    return {
        "version": __version__,
        "git_sha": git("rev-parse", "HEAD"),
        "git_dirty": bool(status) if status is not None else None,
    }


def _run_child(
    python: str, args: list[str], stdin=None, timeout: float = CHILD_TIMEOUT_SECONDS
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [python, "-m", "ais_bench.cli", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
    )


def _json_tail(output: str) -> dict:
    return json.loads(output.strip().splitlines()[-1])


def measure_imports(python: str, adapter: str) -> dict:
    runs = [
        _json_tail(_run_child(python, ["perf-child", "--adapter", adapter, "--import-only"]).stdout)
        for _ in range(IMPORT_RUNS)
    ]
    return {"runs": IMPORT_RUNS, "seconds": summarize([r["import_seconds"] for r in runs])}


def measure_scaling(python: str, adapter: str, prefix: Path, cores: list[int], counts: list[int]) -> list[dict]:
    results = []
    for count in counts:
        workers = [
            subprocess.Popen(
                [
                    python,
                    "-m",
                    "ais_bench.cli",
                    "perf-child",
                    "--adapter",
                    adapter,
                    "--dataset",
                    str(prefix),
                    "--worker",
                    "--pin",
                    str(core),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            for core in cores[:count]
        ]
        try:
            for worker in workers:
                if worker.stdout.readline().strip() != "ready":
                    raise RuntimeError("a scaling worker failed to start")
            for worker in workers:
                worker.stdin.write("go\n")
                worker.stdin.flush()
            outputs = [json.loads(worker.stdout.readline()) for worker in workers]
        finally:
            for worker in workers:
                worker.kill()
                worker.wait()
        window = max(o["end"] for o in outputs) - min(o["start"] for o in outputs)
        results.append({"processes": count, "messages_per_second": sum(o["messages"] for o in outputs) / window})
    base = results[0]["messages_per_second"]
    for entry in results:
        entry["efficiency"] = entry["messages_per_second"] / (base * entry["processes"])
    return results


def run_perf(
    adapter: str,
    python: str,
    prefix: Path,
    repeats: int,
    warmup: int,
    types: list[int],
    cores: list[int],
    scaling: bool,
    tags: str = "as-is",
    checksum: str = "default",
) -> dict:
    """Measure one adapter. `tags` and `checksum` are the input dimensions of the run (see `ais_bench/runs.py`).

    A stripped run removes the tag blocks once, before any timer starts.
    """
    sidecar = read_sidecar(prefix)
    measure_core = cores[0]
    child_args = [
        "perf-child",
        "--adapter",
        adapter,
        "--dataset",
        str(prefix),
        "--repeats",
        str(repeats),
        "--warmup",
        str(warmup),
        "--pin",
        str(measure_core),
        "--tags",
        tags,
        "--checksum",
        checksum,
    ]
    if types:
        child_args += ["--types", ",".join(map(str, types))]
    lines = sidecar["lines"]
    child = _json_tail(_run_child(python, child_args, timeout=child_timeout(lines)).stdout)
    report = {
        "schema": SCHEMA_VERSION,
        "kind": "performance",
        "tool": tool_info(),
        "machine": machine_profile(),
        "adapter": adapter,
        "library_version": child["library_version"],
        "dataset": {k: sidecar[k] for k in ("id", "visibility", "lines", "bytes", "sha256") if k in sidecar},
        "config": {
            "repeats": repeats,
            "warmup": warmup,
            "pinned_cpu": measure_core,
            "python": platform.python_version(),
            "tags": tags,
            "checksum": checksum,
            "harness_strips_tags": tags == "stripped",
            **({"tag_stripping": "before the timed passes"} if tags == "stripped" else {}),
        },
        "import": measure_imports(python, adapter),
        "memory": {
            "rss_before_mb": child["rss_before_mb"],
            "peak_rss_after_parse_mb": child["peak_rss_after_parse_mb"],
        },
        "parse": summarize_runs(child["parse"], lines),
        "extract": summarize_runs(child["extract"], lines),
        "latency": child["latency"],
    }
    if "by_type" in child:
        report["by_type"] = {
            t: {"lines": v["lines"], **summarize_runs(v["runs"], v["lines"])} for t, v in child["by_type"].items()
        }
    if scaling and len(cores) > 1:
        counts = [n for n in (1, 2, 4, 8, 16, 32) if n <= len(cores)]
        report["scaling"] = measure_scaling(python, adapter, prefix, cores, counts)
    return report
