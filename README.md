# AIS Parser Benchmark

A benchmark of AIS parsing libraries. It measures accuracy, completeness, robustness, capability, performance, and maintenance. A quarterly run uses the latest release of each library. A static site shows the results: <https://skwash.github.io/ais-bench/>.

The benchmark covers six libraries in eight runs:

| Group      | Runs                                    |
|------------|-----------------------------------------|
| Python     | `pyais`, `libais-py`, `marlin-py`       |
| Compiled   | `libais` (C++), `marlin` (Rust)         |
| JavaScript | `ais-nmea-decoder`, `aisparser`         |
| Ruby       | `nmea_plus`                             |

## Status

The dataset generator, the adapters and harnesses, the scorers, the performance runner, and the site are built. The result files of each run are in `results/<run-id>/`. The site shows the newest run.

- `docs/design.md` explains the goals, the dataset types, and the build order.
- `docs/dataset-format.md` defines the common dataset format.
- `src/ais_bench/generator/schema.py` holds the bit layouts of message types 1-27.
- `src/ais_bench/generator/encode.py` encodes and decodes messages from the schema.
- `src/ais_bench/generator/dataset.py` writes a synthetic dataset and its golden file from a profile in `profiles/`.
- `src/ais_bench/adapters/` has one adapter for each Python library: pyais, libais-py, and marlin-py.
- `native/` has the C++ and Rust harnesses.
- `harnesses/node/` has the Node harness and one adapter for each JavaScript library: ais-nmea-decoder and aisparser.
- `harnesses/ruby/` has the Ruby harness and the adapter for nmea_plus.
- `src/ais_bench/score/accuracy.py` scores adapter records against a golden file.
- `src/ais_bench/score/completeness.py` counts how many messages a library decodes on a dataset with no golden file (`ais-bench completeness`).
- `src/ais_bench/generator/adversarial.py` makes the adversarial cases. `src/ais_bench/robustness.py` runs and scores them.
- `src/ais_bench/score/library_score.py` computes the six category scores of each library (see `docs/design.md`, "Library scores").
- `src/ais_bench/message_types.py` holds the one table of links from message type numbers to their pages on the site and to the external references. `src/ais_bench/type_pages.py` writes the message type pages, and `scripts/make-type-samples.py` writes their samples.
- `src/ais_bench/perf.py` measures performance, and `src/ais_bench/site.py` builds the site.
- `docs/findings.md` lists library behaviors found so far. `docs/input-handling.md` records how each library treats its input.

## Licenses

- Code: MIT, see `LICENSE`.
- Each dataset has its own license, which its sidecar file records.

## Requirements

- [uv](https://docs.astral.sh/uv/) for Python.
- Node 22 or newer for the JavaScript libraries.
- Ruby 3.1 or newer with Bundler 2.6 or newer for the Ruby library.
- A C++ compiler, Rust, and the `zstd` command for the compiled harnesses.
- Linux for the performance measurements. They read `/proc` and pin each process to a CPU.

## Run the whole benchmark

```
scripts/make-env.sh pyais
scripts/make-env.sh libais-py
scripts/make-env.sh marlin-py
scripts/make-native.sh
scripts/make-node.sh
scripts/make-ruby.sh
scripts/run-benchmark.sh <run-id>
```

The script writes the result files of one run to `results/<run-id>/`. The sections below run single steps.

## Generate a dataset

The synthetic sets `synthetic-v1` and `adversarial-v1` are committed under `datasets/`, so runs are repeatable. To make a new set, write it to `data/`, which Git ignores:

```
uv run ais-bench generate --profile profiles/realistic-v1.toml --seed 1 --messages 200000 --id my-set --out data
```

## Run the adapters

Each library gets its own environment, so versions cannot conflict.

```
scripts/make-env.sh pyais
scripts/make-env.sh libais-py
scripts/make-env.sh marlin-py
envs/pyais/bin/python -m ais_bench.cli decode --adapter pyais --dataset datasets/synthetic-v1/synthetic-v1 --out results/pyais.records.jsonl.zst
uv run ais-bench score --dataset datasets/synthetic-v1/synthetic-v1 --records results/pyais.records.jsonl.zst
```

To run the tests with all three libraries, use `uv run --group libraries pytest`.

## Run the Node libraries

The Node harness needs Node 22 or newer. Install the pinned libraries once, then run each library. Neither library reads NMEA tag blocks, so the headline run of both uses `--tags stripped`: the harness removes the tag block from each line before it calls the library. `--tags as-is|stripped` and `--checksum default|enforce|ignore` set the input choices. A run that is not the headline run writes performance only. See `docs/design.md` ("Run matrix").

```
scripts/make-node.sh
uv run python scripts/run-harness.py aisparser results/run --dataset datasets/synthetic-v1/synthetic-v1 --adversarial datasets/adversarial-v1/adversarial-v1 --cpu 1
uv run ais-bench score --dataset datasets/synthetic-v1/synthetic-v1 --records results/run/aisparser.records.zst --out results/run/aisparser.accuracy.json
```

The script writes the records, `<library>.perf.<dataset>.json`, and `<library>.robustness.json`. Each timing repeat is a fresh Node process. See `docs/design.md` ("Node harnesses") for the method and the caveats.

## Run the Ruby library

Install the pinned library once, then run it. nmea_plus reads no tag blocks, so its headline run also uses `--tags stripped`.

```
scripts/make-ruby.sh
uv run python scripts/run-harness.py nmea_plus results/run --dataset datasets/synthetic-v1/synthetic-v1 --adversarial datasets/adversarial-v1/adversarial-v1 --cpu 1
```

## Run the robustness check

```
uv run ais-bench generate-adversarial --profile profiles/realistic-v1.toml --seed 1 --per-mutation 100 --id my-cases --out data
uv run ais-bench robustness --adapter pyais --python envs/pyais/bin/python --dataset datasets/adversarial-v1/adversarial-v1 --out results/pyais.robustness.json
```

## Run the performance benchmark

```
uv run ais-bench perf --adapter marlin-py --python envs/marlin-py/bin/python --dataset datasets/synthetic-v1/synthetic-v1 --repeats 5 --out results/marlin-py.perf.json
```

Run it on a quiet machine. Each measurement uses a fresh process that is pinned to one CPU.

## Describe a dataset

`describe` reads a dataset without any library. It prints aggregate counts only, and it hides any count below 10.

```
uv run ais-bench describe --dataset datasets/synthetic-v1/synthetic-v1
```

## Build a public dataset

Each public dataset has a recipe in `datasets/<id>/`. The recipe pins the source files and checks every checksum.

```
uv run python datasets/vernon-2016/convert.py --out data
uv run ais-bench verify --dataset data/vernon-2016 --expected-sha256 <sha256 from recipe.json>
```

## Use a private dataset

A private dataset stays on your machine. Build it with `scripts/make-private-dataset.py`, which writes `data/<id>.nmea.zst`, `data/<id>.json`, and a recipe `data/<id>.recipe.json`. Git ignores `data/`. Keep the recipe local, because it names the source. If `data/private-a.json` exists, `scripts/run-benchmark.sh` also measures every library on it (3 timing repeats instead of 5) and writes `private-a.describe.json` and a completeness result for each run. The site shows only aggregate statistics, the performance results, and the completeness counts for it. It never shows the lines or the source.

## Build the site

Put the result files of one run in a directory, for example `results/2026-q4-r4`. The names are `<adapter>.accuracy.json`, `<adapter>.robustness.json`, `<adapter>.perf.<dataset>.json` (and `<adapter>.perf.<dataset>.<tags>-<checksum>.json` for each extra input configuration), `<adapter>.completeness.<dataset>.json` (optional), and `<dataset>.describe.json`.

```
uv run ais-bench site --results results/2026-q4-r4 --out site
```

The pages use Bootstrap for layout and Observable Plot for charts. The site follows the light or dark setting of the browser. The build copies Bootstrap, D3, and Plot from `src/ais_bench/site_assets/vendor/` to the output, so a page makes no request to another host and works from `file://`. Library metadata is in `libraries/<adapter>.toml`. See the Site section of `docs/design.md` for the charts and for how to update the vendored files.

## Record the maintenance metric

The command reads the release lists of PyPI, crates.io, and npm, and writes the date of the latest stable release of each library. It needs the network. `scripts/run-benchmark.sh` runs it after the benchmarks.

```
uv run ais-bench maintenance --libraries libraries --out results/<run-id>/maintenance.json
```

Each library in `libraries/<adapter>.toml` has `registry` and `package`. The site shows the result in the overview table.

## Automation

- `.github/workflows/ci.yml` runs lint, tests, and result validation on each push and pull request.
- `.github/workflows/site.yml` builds the newest `results/<run>/` directory and publishes it to GitHub Pages from `main`.
- `.github/workflows/quarterly-reminder.yml` opens a benchmark issue on the first day of each quarter.

## Disclosure

The maintainer of this benchmark ([skwash](https://github.com/skwash)) also contributes to two of the libraries that it measures. As of 2026-12-23:

- marlin ([jkr78/marlin](https://github.com/jkr78/marlin)): open pull requests [#2](https://github.com/jkr78/marlin/pull/2), [#4](https://github.com/jkr78/marlin/pull/4), and [#10](https://github.com/jkr78/marlin/pull/10), and one open [issue](https://github.com/jkr78/marlin/issues/7). The maintainer also keeps a [fork](https://github.com/skwash/marlin) that has merged changes of their own.
- libais ([schwehr/libais](https://github.com/schwehr/libais)): open pull requests [#274 to #281](https://github.com/schwehr/libais/pulls?q=is%3Apr+author%3Askwash).

None of these pull requests is merged upstream. The benchmark measures released packages from PyPI, crates.io, and npm, so no result includes this work.
