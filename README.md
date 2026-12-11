# AIS Parser Benchmark

A benchmark of AIS parsing libraries. It measures performance, accuracy, robustness, and capability. A quarterly run uses the latest release of each library. A static site shows the results.

Libraries in the first run: libais, marlin-ais, and pyais.

## Status

The repository holds the design, the message schema, the encoder, and the synthetic dataset generator. The adapters, the runner, and the site are not built yet.

- `docs/design.md` explains the goals, the dataset types, and the build order.
- `docs/dataset-format.md` defines the common dataset format.
- `src/ais_bench/generator/schema.py` holds the bit layouts of message types 1-27.
- `src/ais_bench/generator/encode.py` encodes and decodes messages from the schema.
- `src/ais_bench/generator/dataset.py` writes a synthetic dataset and its golden file from a profile in `profiles/`.
- `scripts/crosscheck.py` checks the encoder against pyais.
- `docs/findings.md` lists library behaviors found so far.

## Licenses

- Code: MIT, see `LICENSE`.
- Each dataset has its own license, which its sidecar file records.

## Generate a dataset

```
uv run ais-bench generate --profile profiles/realistic-v1.toml --seed 1 --messages 100000 --id synthetic-v1 --out data
```
