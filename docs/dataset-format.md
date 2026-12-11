# Dataset format

Every dataset uses the same format. This holds for public, private, and synthetic datasets.

## Files

| File                          | Content                                                        |
|-------------------------------|----------------------------------------------------------------|
| `<id>.nmea.zst`               | The input lines, compressed with zstd                          |
| `<id>.json`                   | The sidecar: ID, visibility, license, source, counts, checksum |
| `<id>.golden.jsonl.zst`       | Optional. The expected decoded fields, one JSON object per line |

## Data file

Each line is `<rx_epoch_ms>` + TAB + `<raw line>`.

- `rx_epoch_ms` is the receive time in milliseconds since the Unix epoch.
- The raw line is byte-for-byte what the receiver sent. It includes tag blocks and `!AIVDM` fragments.
- Line order is the capture order. Fragments of one multipart message can be interleaved with other lines. A line can start with an NMEA tag block, `\c:<seconds>,s:<receiver>,g:<part>-<total>-<id>*<checksum>\`. Two copies of one message from different receivers appear as separate lines, and each has its own golden record.

## Sidecar

| Key           | Meaning                                                     |
|---------------|-------------------------------------------------------------|
| `id`          | Dataset ID, for example `synthetic-v1` or `private-a`        |
| `visibility`  | `public`, `private-results`, `synthetic`, or `licensed-public` |
| `license`     | License or terms of the data                                |
| `source`      | How the data was made or where it came from                 |
| `lines`       | Number of lines in the data file                            |
| `bytes`       | Size of the uncompressed data                               |
| `sha256`      | SHA-256 of the uncompressed data                            |
| `golden_sha256` | SHA-256 of the uncompressed golden file                   |
| `message_counts` | Message count by type                                    |
| `generator`   | For synthetic data: seed, profile and its SHA-256, generator version |

## Golden file

Each line is a JSON object with `line` (the 1-based line number of the last fragment) and the canonical fields from `src/ais_bench/generator/schema.py`. Values use the canonical units that the schema defines. A field that holds its not-available value is `null`. An opaque field is hex, and its bit length is in `<name>_bits`.

The hash covers the uncompressed bytes, because compressed bytes change between zstd versions.

## Public datasets

A public dataset has a recipe in `datasets/<id>/`:

- `recipe.json` pins the source (a commit or a file list), the SHA-256 of each source file, and the SHA-256 of the dataset.
- `convert.py` downloads the files, checks them, and writes the dataset with `ais_bench.ingest.write_dataset`.
- `README.md` states the source, the license, the time conversion, and what the data contains.

A public dataset has no golden file, because real data has no exact ground truth. Use it for performance and for agreement between libraries. `ais-bench verify` checks a dataset against its sidecar and an expected checksum.

Choose a source that holds raw NMEA. Decoded CSV archives (NOAA MarineCadastre, the Danish Maritime Authority, SBARC) cannot test a parser.

## Private datasets

A private dataset uses this format on the run machine. The repository holds only the sidecar-style aggregates: message counts by type, multipart share, tag-block share, malformed-line share, and time span. A count below 10 is hidden.

## Adversarial datasets

An adversarial dataset breaks valid messages in one known way. It uses the same data file and sidecar, with `kind` set to `adversarial`. A third file, `<id>.cases.jsonl.zst`, groups the lines into independent cases. A runner gives each case to a fresh parser.

Each line of the cases file is a JSON object:

| Key           | Meaning                                                                    |
|---------------|----------------------------------------------------------------------------|
| `case`        | Case number, starting at 0                                                 |
| `mutation`    | Name of the mutation, for example `bad_checksum`                           |
| `first_line`  | 1-based line number of the first line of the case in the data file         |
| `lines`       | Number of lines in the case                                                |
| `expect`      | `reject`, `recover`, or `either`                                           |
| `golden`      | The original message, or `null` when the case does not need it             |
| `clean_lines` | The original message as valid lines, or `null`                             |
| `flagged_ok`  | `true` when a library can return `null` for a value that is out of range   |

A raw line in an adversarial dataset can hold any byte except the newline byte, which ends the line.
