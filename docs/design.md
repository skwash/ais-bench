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
