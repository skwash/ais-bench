# AIS Parser Benchmark

A benchmark of AIS parsing libraries. It measures performance, accuracy, robustness, and capability. A quarterly run uses the latest release of each library. A static site shows the results.

Libraries in the first run: libais, marlin-ais, and pyais.

## Status

The repository holds the design, the message schema, and the encoder. The profile-driven generator, the runner, and the site are not built yet.

- `docs/design.md` explains the goals, the dataset types, and the build order.
- `docs/dataset-format.md` defines the common dataset format.
- `src/ais_bench/generator/schema.py` holds the bit layouts of message types 1-27.
- `src/ais_bench/generator/encode.py` encodes and decodes messages from the schema.
- `scripts/crosscheck.py` checks the encoder against pyais.
- `docs/findings.md` lists library behaviors found so far.

## Licenses

- Code: MIT, see `LICENSE`.
- Each dataset has its own license, which its sidecar file records.
