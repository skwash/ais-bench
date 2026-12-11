# AGENTS.md

Project instructions for agents. `README.md` is for humans.

## Purpose

This project benchmarks AIS parsing libraries. Read `docs/design.md` first.

## Rules

- The project must stay independent of any employer. Do not add employer names, code, or data to the repository.
- Never commit raw AIS data from a private dataset. Private datasets appear only as anonymous IDs with aggregate statistics.
- Dataset bytes come from the common format in `docs/dataset-format.md`. Do not add a second format.
- The field schema in `src/ais_bench/generator/schema.py` is the only source of field names, units, and bit layouts. The encoder and the golden-file writer read it. Do not copy it.
- Write the encoder from ITU-R M.1371-5. Do not copy code from a library under test.
- An adapter converts a value only where the library documents its unit or meaning. Do not fix a library's wrong output in an adapter. The scorer must see it.
- Each library runs in its own environment under `envs/`. Create it with `scripts/make-env.sh`.
- The generator must be deterministic. Use a pinned PRNG, never the global `random` state.

## Commands

- Install: `uv sync`
- Test: `uv run --group libraries pytest` (adapter tests skip a library that is not installed)
- Lint: `uv run ruff check .`
