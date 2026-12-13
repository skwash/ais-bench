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
| `private`        | Held-out realism check. Only aggregates are published. | None                          |
| `licensed-public`| A licensed vendor sample, redistributable (future)     | Consensus and human review    |

Each public dataset has a recipe in `datasets/<id>/` that fetches the source and converts it to the common format. See `dataset-format.md`.

### Private dataset

A `private` dataset is local to the run machine. `scripts/make-private-dataset.py` builds it from a private source into `data/<id>.nmea.zst`, `data/<id>.json`, and `data/<id>.recipe.json`. The recipe names the source and stays local. Git ignores `data/`, so the data, the sidecar, and the recipe are never committed or published.

`scripts/run-benchmark.sh` treats `private-a` as an optional, performance-only dataset. If `data/private-a.json` exists and `ais-bench verify --dataset data/private-a` passes, every run (Python adapters, native harnesses, and all Node runs, including `-notags`) writes `<run>.perf.private-a.json`, and the script writes `private-a.describe.json`. If the dataset is absent, the script prints a message and skips it. The dataset has no golden file, so it has no accuracy result and no kept records file (`--no-records` in `run-native.py` and `run-node.py`). Each run gets a completeness result instead (see Completeness method).

The run uses 3 timing repeats on `private-a` and 5 on the other datasets, because one pass over 33M lines takes minutes. The method is the same in all other respects: a fresh process, one pinned CPU, and the same warm-up. Node runs set `--max-old-space-size` so the heap holds all lines. A Python measurement child gets a time limit that grows with the line count (`child_timeout` in `src/ais_bench/perf.py`).

The site publishes only the aggregates of `describe` (counts by type with counts below 10 hidden, shares, distributions, and counts of distinct vessels and sources) and the perf reports. A perf report holds the dataset ID, visibility, line and byte counts, and checksum. The sidecar `source` text and the recipe are not copied. The Datasets page and the Performance page label the dataset as private. `validate-results` rejects a describe file that has unknown keys or a count below 10 that is not hidden.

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

The site reports each metric separately. It also shows one score for each category and library (see Library scores). It shows no single score that combines the categories.

## Performance method

`src/ais_bench/perf.py` measures each library in a fresh child process that is pinned to one CPU. It reports three modes:

- `parse`: the adapter's bulk path (`parse_bulk`). It does the least work that gives a parsed message.
- `extract`: parse plus conversion to the canonical fields. It is the fair comparison for the work a user does.
- `latency`: the time of each line (p50, p99, max).

It also reports import time, peak RSS, throughput for chosen message types, and multi-process scaling. The scaling test uses a ready/go barrier so that all workers start together. The report schema is in `SCHEMA_VERSION` of `perf.py`.

Fairness caveats:

- marlin objects and aisparser results are lazy. pyais, libais, and ais-nmea-decoder decode all fields at once. Compare `extract` for equal work, not `parse`.
- Each library uses its own bulk path. The libraries do not decode the same number of messages, so the report lists the count for each library. Read throughput together with the count.
- Results depend on the machine. The report records the machine profile and `git_dirty`.

`describe` (`src/ais_bench/describe.py`) is a neutral reader. It reports message type counts and line statistics, and hides any count below 10.

## Completeness method

`vernon-2016` and `private-a` have no golden file, so the accuracy scorer cannot run on them. `src/ais_bench/score/completeness.py` measures how many messages a library decodes. It uses the neutral reader of `describe.py` as the reference, and it never uses a library under test. `ais-bench completeness --dataset PREFIX --records FILE --adapter NAME [--accuracy FILE] --out FILE` writes `<run>.completeness.<dataset>.json`.

Definitions, for one run and one dataset:

- Reference: each message that the reader finds. A message has valid checksums on all fragments, complete fragments, and a payload that holds every field except spare bits (see the length rule below). The line number of its last fragment identifies it (1-based, the `line` of a record).
- Decoded: a record with no `error` and no `unsupported`. A record with `adapter_error` counts as decoded, because the library returned a message.
- `reference_count`: reference messages in scope (see below).
- `correct_decoded`: reference lines in scope that have at least one decoded record.
- `completeness` is `correct_decoded / reference_count`. `missed` is `reference_count - correct_decoded`.
- `overdecode`: decoded records at lines that are not a reference message. `overdecode.bad_checksum` counts those at a line that fails its checksum. `overdecode.other` counts the rest (a short payload, a fragment, or a line that is not AIS).
- `records`: all records of the run, with `decoded_records`, `error_records`, and `unsupported_records`. It is not a quality measure.

Length rule: a payload can lack the trailing spare bits of its message type and still be a reference message. A payload that cuts a field that is not a spare is not a reference message. A library that decodes it gets `overdecode.other`. A library that rejects a payload that lacks only spare bits (for example, a type [5](https://navcen.uscg.gov/ais-class-a-reports) message of 418 bits instead of 424) gets `missed`, and a library that decodes it gets credit. `MIN_BITS` in `completeness.py` lists the minimum bit count of each type. It is the end of the last field that is not a spare in `generator/schema.py`, with three exceptions. A text field at the end of a message (types 12 and 14) needs only its first character. Type 5 needs 418 bits, which is the project decision: the destination can lose its last characters. Type 24 needs 162 bits for part B and 160 for part A. The bit count of a message is 6 times the payload characters, minus the fill bits of the last fragment. `describe.py` does not use this rule, so `messages` in a describe file can be higher than `reference_total`.

Completeness and overdecode stay separate. The tool never combines them into one ratio. A library that decodes bad input gets a high `overdecode`, and its `completeness` does not change.

Scope: a library gets no credit or penalty for a message type that it does not claim to decode. A message type is out of scope for a run when the run decoded none of the golden messages of that type in `synthetic-v1`. This includes the `unsupported` types of marlin and aisparser, and the types that `ais-nmea-decoder` rejects. `--accuracy` gives the accuracy result of the same run, and the tool reads the types from it. Without `--accuracy`, no type is out of scope. The result lists `out_of_scope_types` and `out_of_scope_count`. A type that a library decodes only in part (libais type 6 with an unknown DAC and FI, for example) stays in scope, so the gap shows as `missed`.

The result holds counts only. It has no line, MMSI, or position. The reference is cached as one byte for each line number, in `data/` (Git ignores it), so a second run on the same dataset is fast.

Record sources. The command reads plain JSONL or zstd records and scans them once. Memory use is one byte for each line of the dataset. The scripts write the records of a run only for the length of the pass:

- Python adapters: `ais-bench decode --completeness OUT --accuracy FILE` (without `--out`, the records are not kept).
- Native harnesses: `scripts/run-native.py --completeness OUT --accuracy FILE`.
- Node libraries: `scripts/run-node.py --completeness OUT --accuracy FILE`. The `records` mode writes in batches, because 33M records do not fit in one JavaScript string.

`scripts/run-benchmark.sh` runs the pass for `vernon-2016` and for `private-a`. It adds the time of one records pass for each run and dataset. For `private-a` the pass needs about 7 GB of temporary disk space.

## Consensus reference

`vernon-2016` and `private-a` have no golden file. The completeness method counts messages. It does not check values. The consensus reference gives an accuracy measure for these datasets. It is not the truth. It is a reference that independent decoders build together. `src/ais_bench/score/consensus.py` builds it. `ais-bench consensus` runs it.

The site says this in plain words. The ground truth of a real dataset is not known. We have high confidence in the reference, and we cannot prove it. The reference is wrong where all agreeing decoders make the same mistake.

### Method

- Message: the neutral reader of the completeness method names the messages and their types. A message is identified by the line number of its last fragment. The reader is not a library under test. A line that the reader does not name is never in the reference.
- Decoded: a family decodes a message when one of its runs returns a record at the line, with no `error`, with no `unsupported`, and with the message type of the reader. A record with another type is counted as a type dissent of the family and does not vote.
- Field: the scored fields of a message type are the fields of the schema, without `rot`, spare fields, and raw data. A family votes on a field only when its record holds the field. A library that decodes a message but does not report a field does not vote on that field.
- Agreement: two values agree when the accuracy scorer calls one correct against the other (`_compare` in `accuracy.py`). Text loses its `@` and space padding. Numbers agree within a quarter of the wire resolution. The raw not-available code of a field is read as `None`, because both say "not available". The vote reads the two as one value. The score keeps them apart: the scorer reports a raw code against `None` as `sentinel` (the library did not normalize).
- Families: all runs that share one decoder form one family and cast one vote. `DECODER_FAMILIES` in `consensus.py` lists them: `libais` (the Python binding and the compiled harness), `marlin` (the Python binding and the compiled harness), `pyais`, `aisparser` (all variants), and `ais-nmea-decoder` (all variants). A run belongs to the family whose name is a prefix of the run name. A run with no family is its own family. `--family RUN=FAMILY` sets a family by hand. When the runs of one family disagree on a field, the value of most runs is the value of the family. When there is no strict most, the family does not vote on the field, and the aggregate counts it as `family_self_disagreement`.
- Vote: a value needs at least `MIN_FAMILIES` families (3). At most `MAX_DISSENT` families (1) may return another value. The agreeing families must be more than the dissenting families. Both constants are at the top of `consensus.py`.

### Tiers

| Tier           | Rule                                                                | In the reference |
|----------------|---------------------------------------------------------------------|------------------|
| `unanimous`    | At least 3 voting families, and all return the same value.          | Yes              |
| `majority`     | At least 3 families agree, and at most 1 family returns another.    | Yes              |
| `split`        | At least 3 voting families, and no value meets the majority rule.   | No               |
| `insufficient` | Fewer than 3 families vote on the field.                            | No               |

A library behavior that the benchmark found, such as `vendor_id` of type 24, is not a special case. It appears as dissent of that family on that field. A family that decodes a message but disagrees with the others on a field never stops the others from agreeing.

### Leave one family out

A run is never scored against a vote that it helped to make. For each run, the scorer rebuilds the vote without the family of the run. Then it scores the records of the run with the existing accuracy scorer (`Tally` in `accuracy.py`). All runs of one family use the same reduced reference. The reduced reference holds a field only when at least 3 other families agree. So a family is scored on fewer messages than the full reference holds. The families do not share one message set. Compare the share of correct values, not the counts.

### Outputs

- `data/<id>.consensus.jsonl.zst`: the consensus golden file. It has the format of the synthetic golden file (`line`, `message_type`, and the field values), with `layout` set to `any` (the scorer reads the field table of all layouts of the type), `confidence` (`unanimous` or `majority`, the weakest tier of the record), and `majority` (the names of the fields at the majority tier). It holds decoded values. Git ignores `data/`. Never commit it and never publish it. For a private dataset it stays on the run machine.
- `<dataset>.consensus.json`: counts of the reference: messages, field values by tier, counts by message type and field, the dissent of each family by field, and the validation section (only when a true golden file exists). It holds no value and no line.
- `<run>.consensus-accuracy.<dataset>.json`: the outcome counts (`correct`, `sentinel`, `wrong`, `absent`) of one run by message type and field, and by tier. It has the same shape as an accuracy result, without the examples.

For a private dataset, a count below 10 is replaced with `null`, as in the describe report. `validate-results` checks that such a file holds only counts and known names. `write_reports` refuses to write a private file that holds more.

### Streaming

The command reads the records files in line order, one line at a time, with a heap merge. It holds one message and the reference (one byte for each line). A records file must be sorted by line. The decode harnesses write records in this order. Memory use does not depend on the dataset size. The consensus golden file is written while the pass runs. A scorer for one run needs no records file in memory: the pass scores every run at the same time. For `private-a`, a records file for each run is needed. The files must fit in the temporary disk budget.

Cost: the pass takes about 0.4 CPU milliseconds for each line with 11 runs (`vernon-2016`, 395k lines: 5 CPU minutes). `private-a` has 33M lines, so the pass needs about 5 CPU hours, plus the records of each run (7 GB uncompressed for each run). The benchmark does not keep them. Use one run for each decoder family to cut the cost. `scripts/run-consensus.sh` runs the whole procedure for the datasets in its list. `ais-bench score --golden FILE` scores one run against a consensus golden file without leaving out its family. Use it for a quick look only.

### Validation on `synthetic-v1`

The same procedure runs on `synthetic-v1` with `--truth`. The command compares the consensus golden file with the true golden file. The result has a `validation` section: the agreement rate (consensus fields that equal the true value), the coverage (true fields that the consensus holds), the agreement by tier, and a list of the fields where the consensus is wrong, with examples. The Accuracy page shows this result next to the tables. It backs the confidence claim. It does not prove the claim for real data, because the synthetic dataset has no real-world quirks.

### Limits

- A mistake that all agreeing families share is not found.
- A field that only one or two families report (for example `radio`) never gets a value.
- Message types that fewer than 3 families decode are not in the reference.
- Libraries that copied code from each other, or that follow one source, can still agree in a wrong way. The family list covers only the decoders that are known to share code.
- The neutral reader limits the reference to messages with a valid checksum and all fragments.

## Binary message results

`score/accuracy.py` writes two extra keys in `<run>.accuracy.json`. Older result files lack them, and the site and `validate-results` accept both.

- `binary_pairs`: for types 6 and 8, one outcome count for each DAC and FI pair of the golden file. The key is `"<dac>/<fid>"`. The outcomes are `decoded`, `unsupported`, `error`, `dropped` (the golden line has no record), `crash`, and `wrong_type`.
- `name_extension`: for type 21, the decoded golden messages with a non-empty name extension, split into `separate` (the extension is in its own field), `joined` (the name field holds the name and the extension), `absent`, and `wrong`.

The Binary messages page reads these keys, the per-field results, and the completeness results. A table with no input shows a "not in this run" note. The synthetic dataset has a grid of pairs, not real traffic, so the page makes no statement about a pair that the dataset lacks. The private dataset adds no DAC and FI table.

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
- libais has no field extraction for the binary sub-messages of types [6](https://navcen.uscg.gov/ais-addressed-binary-message6) and [8](https://navcen.uscg.gov/ais-binary-broadcast-message8). Neither harness does this.
- The native results depend on the compiler and flags. Read them with the build block.

## Node harnesses

Two JavaScript libraries run through a Node harness in `harnesses/node/`. A Node library has no Python binding, so the harness plays the role of the adapter. It follows the same contract as the native harnesses.

- `ais-nmea-decoder` (npm, TypeScript): `new AisDecoder().parse(line)`. The decoder joins two-part messages.
- `aisparser` (npm, JavaScript): `new AisParser({ checksum }).parse(line)`. The result decodes each field when code reads its getter. The parser joins multipart messages, so the harness needs no reassembler.
- Two named runs use `aisparser`: `aisparser` with the default `checksum: false`, and `aisparser-checksum` with `checksum: true`.
- Three more named runs are harness variants, with the `-notags` suffix: `ais-nmea-decoder-notags`, `aisparser-notags`, and `aisparser-checksum-notags`. The harness removes the NMEA tag block from each line before it calls the library. See "Tag-block variants" below.
- `harnesses/node/package.json` and `package-lock.json` pin the exact versions. `scripts/make-node.sh` runs `npm ci` into `harnesses/node/node_modules`, which Git ignores. Both libraries share this one directory, instead of one environment for each library.
- `scripts/run-node.py` runs one library, pins each process to one CPU, and writes the files that the site reads.

Files:

| File                                         | Role                                                                           |
|----------------------------------------------|--------------------------------------------------------------------------------|
| `harnesses/node/harness.mjs`                 | Entry point. Modes: `info`, `records`, `bench`, `cases`.                       |
| `harnesses/node/adapters/<package>.mjs`      | One adapter for each library. It maps library output to the common field names. |
| `harnesses/node/lib/records.mjs`             | Builds one record or error record, and writes ASCII JSON.                      |
| `harnesses/node/lib/dataset.mjs`             | Reads the dataset (`zstd -dc`) as latin-1 strings, so each byte stays intact.   |

Method:

- The harness gives each raw line to the library, as a string, with no preparation. The libraries get tag blocks, noise, and bad lines as they are.
- `records` writes the JSONL records that `ais-bench score` reads unchanged. A line that completes a message gives one record. A line that gives an error gives an error record. A part of a multipart message gives no record. A getter that throws gives an error record for the message and names the field. NaN is the library's way to say "not available", and it is written as `null`.
- `bench` is one fresh Node process for each repeat. It loads the dataset, runs the warm-up passes, and then times one pass. The default is 2 warm-up passes before the `parse` timing and 2 before the `extract` timing (`--warmup`). The report records the number in `config.warmup`. The timer starts after `global.gc()`. Wall time uses `process.hrtime`, and CPU time uses `process.cpuUsage` (all threads). File load and record writing are outside the timer.
- `parse` is the library call for each line. `extract` is the library call plus the conversion to the common fields (the adapter's `convert`). The record is built and not serialized. For `aisparser`, `parse` does almost no decoding, because the result decodes on demand. Compare `extract` for equal work.
- The first repeat also measures the latency of each message (the time between two messages that the library returns). Each repeat measures the import time of the library inside the process, without the start of the Node runtime.
- `run-node.py` pins every Node process to one CPU. The V8 compiler and garbage collector threads share that CPU with the main thread.
- The report has the shape of `ais-bench perf` with a `build` block: the Node version, the V8 version, the Node flags (`--expose-gc`), the package, its integrity hash from the lockfile, and the SHA-256 of the lockfile.
- `cases` runs adversarial cases through the same contract as `ais-bench run-cases`. A fresh decoder handles each case. `ais_bench.robustness.supervise` starts the Node process, records a crash or a hang, and restarts it after the case. `run-node.py --adversarial` scores the results with `score_cases`.

Caveats:

- The adapter converts a value only where the library documents the unit or meaning. The libraries document degrees, knots, and meters, so the adapter converts no number. `aisparser` documents `offPosInd` as `IN_POS`, `OFF_POS`, or `NA`, so the adapter converts it to true, false, or null.
- An exception from a getter or from `parse` is a library error. The error record has `error_module` `builtins` when the exception is a JavaScript runtime error (`TypeError`, `RangeError`, and so on). The scorer reports it as an internal error. Any other error has the package name.
- Neither library reads NMEA tag blocks. A line with a tag block gives an error. About 30 % of the lines in `synthetic-v1` have a tag block, so both libraries decode fewer messages than the libraries that read tag blocks. The as-is runs do not remove tag blocks, and they are the headline results. Compare the accuracy of the decoded messages and the decoded counts, and do not compare the counts alone. The `-notags` variants show the behavior of each library on input without tag blocks.
- `ais-nmea-decoder` keeps one open first part. A new first part replaces it. A multipart message that interleaves with another one is lost. The decoder rejects a part 2 that arrives more than 3 seconds after part 1, by the wall clock of the machine. A fast run does not reach that limit.
- `ais-nmea-decoder` returns an error for each type that it does not decode. `aisparser` returns an `UNSUPPORTED` status, and the harness writes an `unsupported` record for it.
- The libraries return the type [21](https://navcen.uscg.gov/ais-aton-report) name in different ways. `ais-nmea-decoder` joins the name and the name extension and drops the boundary, so the adapter cannot split them. `aisparser` has `nameExt`.
- `aisparser` caches only some values, and each other read decodes the field again. The `extract` timing includes all reads.

### Tag-block variants

The `-notags` runs exist to show what each library does on clean input. The library does not do the stripping. The harness does it (`harnesses/node/lib/tagblock.mjs`), so these runs are not a feature of the library.

- The harness uses the tag-block rule of the native reassemblers (`native/libais`, `native/marlin`). A line that starts with a backslash loses everything up to the next backslash. The sentence after it is not changed, so it keeps its own checksum.
- A line with no closing backslash is not changed. The library gets it as it is and returns an error.
- The harness removes nothing else. It does not trim the line end, and it does not change the sentence.
- The variant is part of the timed `parse` and `extract` passes, because the harness does it on each line. The stripping adds a small cost to the timing of a `-notags` run.
- The as-is runs (`ais-nmea-decoder`, `aisparser`, `aisparser-checksum`) stay the headline. They show what a user gets when a feed has tag blocks. The `-notags` runs are secondary. Do not rank a variant above the library that reads tag blocks itself.
- The site marks each variant in the overview and keeps it as a separate adapter name. `libraries/<variant>.toml` has `variant_of` and `note`.

## Maintenance metric

`src/ais_bench/maintenance.py` measures the time since the last release of each library. It reads only the release lists of the package registries. It does not read commit dates or the GitHub API.

- `libraries/<adapter>.toml` has `registry` (`pypi`, `crates`, or `npm`) and `package` for each base library. A variant (`variant_of`) has neither field and uses the entry of its base library. `marlin` records `marlin-py` on PyPI, the package that the Python adapter uses. The native harness uses the `marlin-ais` crate on crates.io.
- `ais-bench maintenance --libraries libraries --out <run>/maintenance.json` fetches PyPI JSON, crates.io, and npm metadata with `urllib` and the User-Agent `ais-bench`. It sends no other data. `scripts/run-benchmark.sh` runs it after the benchmarks.
- The command ignores yanked versions and pre-releases. The release date of a PyPI version is the earliest file upload. The latest release is the stable release with the newest date.
- Each entry has `package`, `registry`, `benchmarked_version`, `benchmarked_release_date`, `latest_version`, `latest_release_date`, `releases_behind`, `days_since_latest_release`, `days_since_benchmarked_release`, and `retrieved_at`. The file has `as_of`, a UTC date. Both day counts use this date.
- The benchmarked version is the `library_version` of the `<adapter>.perf.*.json` reports of the run. These reports take it from the adapter environment or from the Node harness `info` mode. `releases_behind` counts stable releases with a later date than the benchmarked release. A backport release counts too.
- A failed lookup writes an `error` entry for that library, and the command exits with status 1 after it writes the file.
- `collect` takes the fetch function as an argument, so the tests run offline with fixtures. `validate-results` checks `maintenance.json` when it is present and accepts a run without it.
- A release date reflects release practice as well as activity. The site says this on the Method page.

## Library scores

`src/ais_bench/score/library_score.py` turns the result files of a run into six scores from 0 to 100 for each library. The functions are pure. Every constant is at the top of the module. A change to a formula or a constant raises `SCORE_VERSION` (now 1). A category with no input gives n/a, and its why line says what is missing.

| Category     | Formula                                                                                                                              |
|--------------|--------------------------------------------------------------------------------------------------------------------------------------|
| Accuracy     | `field_correct / (field_correct + field_wrong + field_absent)` of the synthetic accuracy result, times 100.                           |
| Completeness | Mean over datasets. Synthetic: `decoded / golden`. Each dataset with no golden file: `completeness - min(0.2, overdecode / reference)`. |
| Robustness   | Cases with the outcome `ok` divided by scored cases. Cases with the outcome `unsupported` are not scored. Every other outcome counts against. |
| Capability   | Message types with at least 1 decoded golden message, divided by 27.                                                                  |
| Performance  | Per dataset and mode (parse, extract): `clamp(1 + log10(rate / fastest rate) / 3, 0, 1)`. The fastest rate is the best run on the same dataset. A run that decoded nothing gets 0. The mean over modes and datasets, times 100. |
| Maintenance  | 100 at 180 days or fewer since the latest release, a straight line to 0 at 730 days. Minus 10 points for each release behind the benchmarked version. |

Each category gives a why sentence that quotes the numbers. Accuracy, completeness, robustness, and capability also give a sentence that names the 3 largest losses (fields, types, or cases). A variant run and a native harness run get their own scores and a label. The as-is runs are the headline.

The module also computes an internal overall score: the mean of the available category scores, with equal weights (`CATEGORY_WEIGHTS`). The site never shows it. It orders the libraries on every page that lists them, highest first, with ties in alphabetical order. A library with no score comes last. The color of a library does not change with the order.

## Site

`src/ais_bench/site.py` turns the result files of one run into static pages: overview, capability, accuracy, binary messages, robustness, performance, datasets, and method. It adds no numbers of its own.

The overview has a score card for each library (see Library scores). Message type numbers on the site link to the USCG Navigation Center through the one table in `src/ais_bench/message_types.py`. Its only external links are these message type links, the library homepages, and the package registries. Each external link has `rel="noopener"`.

The overview table lists the language of each library (`language` in `libraries/<adapter>.toml`) and, when the run has `maintenance.json`, the latest release and the days since it. A variant shows the values of its base library. The site build makes no network request. The performance and robustness pages show Node libraries next to the Python libraries. They use the same result file names, so the run name is the adapter name (`aisparser`, `aisparser-checksum`, `ais-nmea-decoder`, and the `-notags` variants). A variant uses the color of its base library, so a library has one color in every chart. The chart labels name each variant. The overview table marks it with `variant of <base>`, and a note under the table explains the harness change.

### Page layout

Each page has a sticky Bootstrap navbar with the title "AIS Bench" and a contents list. `_contents_nav` builds the list from the headings that have an anchor, so a heading made with `_h2` or `_h3` joins it. The Performance page lists each dataset with its two charts and its results table. A score card is a Bootstrap card. Each category score is a progress bar in the color of the library. A capability cell is a badge, and the text of the cell always names the state. The "Days since release" header has a tooltip. A long table is in a `table-responsive` wrapper, and a table with many rows can sit in a `details` element.

Bootstrap sets the light or dark theme through `data-bs-theme`. An inline script in the head sets it from `prefers-color-scheme` before the first paint, and `site.js` follows later changes. `site.css` sets the dark page background to `#191919`, the surface that the chart colors are checked against.

### Charts

`src/ais_bench/charts.py` writes the chart markup and a JSON spec for each chart. `src/ais_bench/site_assets/site.js` draws the specs with Observable Plot. Every page that has charts holds its specs in one `<script type="application/json" id="page-data">` block, so the page needs no data file and works from `file://`.

- A throughput chart has horizontal bars on a linear axis that starts at zero. Each bar has a value label, and a tip shows the exact value. The color is the library color from `libraries/<adapter>.toml`. The library order is the same in every chart. A chart of one series has no legend.
- An outcome chart stacks the outcomes of each library to equal length and has a legend. `charts.py` holds the outcome colors, a light set and a dark set. They come from the validated categorical palette of the data visualization skill, in its order. An outcome with no slot (unsupported) is gray. The colors need more checks when a new outcome appears.
- A chart that is narrower than 560 px puts the library name above its bar. A wide chart puts the name at the left. The charts draw again when the width changes and when the color scheme changes.
- Each chart has `role="img"` and an `aria-label` that holds a text summary. An outcome chart has a "Table view" `details` element with the counts. A throughput chart links to the results table of its dataset.

A library color must have a contrast ratio of at least 3 to 1 on both chart surfaces (`#ffffff` and `#191919`). `tests/test_site.py` checks this and checks that a variant has the color of its base library. Check a new palette with `scripts/validate_palette.js` of the data visualization skill, for both modes.

### Vendored files

`src/ais_bench/site_assets/vendor/` holds Bootstrap 5.3.9 (CSS and bundle with Popper), D3 7.9.2, and Observable Plot 0.6.19, with their license texts and `NOTICE.txt`. The build copies the folder to `vendor/` in the output. `MANIFEST.json` records the package, version, license, and SHA-256 of each file. A test checks the hashes.

To update a file, take the file from the same path in the npm package (`npm pack <package>@<version>`), without a change. Replace the file, update the version and the SHA-256 in `MANIFEST.json`, update the versions in `NOTICE.txt` and in `_METHOD_SOFTWARE` in `site.py`, and copy the new license texts when they change. Then build the site and look at every page in light and dark at 1400 px and 400 px.

### Accessibility

Every chart has a text alternative (see Charts). Color never carries meaning alone: each bar has a label, each outcome has a legend entry and a table column, and each badge has text. Tables use `th scope`. The page has one `h1`, and the headings go in order. A tooltip trigger can take focus. The test `tests/test_site_browser.py` opens every page in a browser at two widths and in both color schemes. It checks for console errors, horizontal overflow, and requests to other hosts. The test skips when Playwright is not installed.

The capability matrix comes from measured results. A message type is `full` when the synthetic run decoded every message with every field present and correct. Otherwise the cell names the missing or wrong fields. The checksum row comes from the `bad_checksum` robustness cases. Interface, license, and implementation come from `libraries/<adapter>.toml`.

## Runs

A maintainer runs the benchmark by hand on a fixed machine, with `scripts/run-benchmark.sh <run-id>`. One run covers the Python adapters, the native harnesses, and the Node libraries (with the `-notags` variants). Every run measures performance on `synthetic-v1` and `vernon-2016`, and on `private-a` when the run machine has it (see Private dataset). Vernon has no golden file, so it has no accuracy result, and its decoded counts are in `parse.messages` of each perf report. The native harnesses have no robustness mode, so they have no robustness result. The result file records the machine profile, the library versions, the tool's git SHA, and the dataset checksums. CI validates the result schema and builds the site. CI does not run the benchmark. Set `ONLY=node` (for example `ONLY=node scripts/run-benchmark.sh <run-id>`) to run only the Node libraries, `maintenance`, and `validate-results` into the output directory of that run id. The setup, verify, and describe steps still run.

## Build order

1. Scaffold, result schema, and dataset format.
2. Field schema and encoder with hand-verified vectors.
3. Profile format and dataset generator.
4. Adapters for libais, marlin-ais, and pyais, and the accuracy scorer.
5. `mutate` and the robustness scorer.
6. Performance runner and the `describe` command.
7. Public dataset recipes.
8. Capability matrix and the site.
