# Design

## Goals

- Measure performance, accuracy, robustness, and capability of AIS parsing libraries.
- Run each quarter with the latest release of each library.
- Publish the results on a static site.
- Stay a community resource that does not depend on one company.

## Dataset types

| Type             | Role                                                   | Ground truth                  |
|------------------|--------------------------------------------------------|-------------------------------|
| `synthetic`      | Capability, exact accuracy, repeatable performance     | Exact, from the generator     |
| `public`         | Real-world quirks. Anyone can reproduce it.            | Consensus and human review    |
| `private-results`| Held-out realism check. Only aggregates are published. | Consensus and human review    |
| `licensed-public`| A licensed vendor sample, redistributable (future)     | Consensus and human review    |

Each public dataset has a recipe in `datasets/<id>/` that fetches the source and converts it to the common format. See `dataset-format.md`.

## Generator

The generator is Python and has a fresh encoder written from ITU-R M.1371-5.

- `schema`: the field tables for message types 1-27.
- `encode`: field dict to bits, then 6-bit armor, then `!AIVDM` sentences with fragments and checksums.
- `profile`: a versioned file that sets the type mix, multipart share, value distributions, and the malformed-line rate.
- `mutate`: makes malformed input from valid output, with an expected outcome for each mutation.

The encoder is checked against hand-verified vectors from the spec. A cross-check job feeds the output to all libraries. Each disagreement is classified as an encoder bug, a decoder bug, or a spec ambiguity.

## Metrics

- Performance: throughput, per-message latency (p50 and p99), CPU time, peak RSS, import time, and multi-core scaling.
- Accuracy: field-level agreement with the golden file, per message type.
- Robustness: the outcome of each adversarial case. A case has one expected behavior:
  - `reject`: the parser must not return a message.
  - `recover`: the parser must still return the original message.
  - `either`: the parser can reject the input, or return the original message, but not a different one.
  The scorer compares a result with what the same library returns for the original, unbroken message. It does not compare with the golden file, so a known accuracy gap does not count as a robustness failure. The outcomes are `ok`, `false_accept`, `lost`, `wrong_content`, `internal_error`, `crash`, `hang`, and `unsupported`. The runner puts each case through a fresh parser. A supervisor process records a crash or a hang for the case in progress and continues with the next case.
- Capability: message types, multipart assembly, tag blocks, checksum validation, API styles, platforms, license, and maintenance signals.

The site reports each metric separately. It does not combine them into one score.

## Performance method

`src/ais_bench/perf.py` measures each library in a fresh child process that is pinned to one CPU. It reports three modes:

- `parse`: the adapter's bulk path (`parse_bulk`). It does the least work that gives a parsed message.
- `extract`: parse plus conversion to the canonical fields. It is the fair comparison for the work a user does.
- `latency`: the time of each line (p50, p99, max).

It also reports import time, peak RSS, throughput for chosen message types, and multi-process scaling. The scaling test uses a ready/go barrier so that all workers start together. The report schema is in `SCHEMA_VERSION` of `perf.py`.

Fairness caveats:

- marlin objects are lazy. pyais and libais decode all fields at once. Compare `extract` for equal work, not `parse`.
- Each library uses its own bulk path. The libraries do not decode the same number of messages, so the report lists the count for each library. Read throughput together with the count.
- Results depend on the machine. The report records the machine profile and `git_dirty`.

`describe` (`src/ais_bench/describe.py`) is a neutral reader. It reports message type counts and line statistics, and hides any count below 10.

## Native harnesses

A native harness decodes with the core of a library and has no Python bindings. Compare its results with the adapter results to separate the effect of a binding from the effect of the library.

- `native/libais/` is a C++ program. `native/libais/build.sh` downloads the pinned libais sdist from PyPI, checks its SHA-256, and compiles the library sources (not `ais_py.cpp`) with the harness.
- `native/marlin/` is a Rust program that uses the `marlin-ais` crate. `Cargo.lock` pins the crate version and checksum. The crate needs no Python bindings.
- `scripts/make-native.sh` builds both. `scripts/run-native.py` runs one harness, pins it to one CPU, writes records for `ais-bench score`, and writes a timing report.

Method:

- A harness reads the dataset (`zstd -dc`), reassembles fragments, decodes each message, and writes records in the same JSONL schema as `ais-bench decode`. `ais-bench score` scores them unchanged.
- The field names and conversions are the same as in the adapter of the library (`libais_adapter.py`, `marlin_adapter.py`). A difference to the adapter result comes from the binding or the queue.
- The timing covers decode only. File load and record writing are outside the timer. The report has two modes with the same meaning as in `perf.py`: `parse` (reassemble and decode) and `extract` (parse and build the canonical record). The build block of the report holds the compiler, the flags, the library version, and the source checksum.
- marlin has a second mode, `--assembler crate`. It uses `AisFragmentParser`, the pipeline that the Python binding calls.

Caveats:

- The reassembler is part of the harness. It is small, and both harnesses use the same rules (see the comment in each source file). It checks checksums and skips tag blocks. It is not the assembler of the library, so the results do not measure assembly or robustness. The libais Python adapter uses `NmeaQueue` and the C++ harness does not, so assembly differences can appear in the comparison.
- The libais harness gives an error record for a message that `CreateAisMsg` cannot decode. `NmeaQueue` drops such a message, and the scorer shows it as missing.
- libais has no field extraction for the binary sub-messages of types 6 and 8. Neither harness does this.
- The native results depend on the compiler and flags. Read them with the build block.

## Site

`src/ais_bench/site.py` turns the result files of one run into static pages: overview, capability, accuracy, robustness, performance, datasets, and method. It adds no numbers of its own.

The capability matrix comes from measured results. A message type is `full` when the synthetic run decoded every message with every field present and correct. Otherwise the cell names the missing or wrong fields. The checksum row comes from the `bad_checksum` robustness cases. Interface, license, and implementation come from `libraries/<adapter>.toml`.

## Runs

A maintainer runs the benchmark by hand on a fixed machine. The result file records the machine profile, the library versions, the tool's git SHA, and the dataset checksums. CI validates the result schema and builds the site. CI does not run the benchmark.

## Build order

1. Scaffold, result schema, and dataset format.
2. Field schema and encoder with hand-verified vectors.
3. Profile format and dataset generator.
4. Adapters for libais, marlin-ais, and pyais, and the accuracy scorer.
5. `mutate` and the robustness scorer.
6. Performance runner and the `describe` command.
7. Public dataset recipes.
8. Capability matrix and the site.
