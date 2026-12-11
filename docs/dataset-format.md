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
- Line order is the capture order. Fragments of one multipart message can be interleaved with other lines.

## Sidecar

| Key           | Meaning                                                     |
|---------------|-------------------------------------------------------------|
| `id`          | Dataset ID, for example `synthetic-v1` or `private-a`        |
| `visibility`  | `public`, `private-results`, `synthetic`, or `licensed-public` |
| `license`     | License or terms of the data                                |
| `source`      | How the data was made or where it came from                 |
| `lines`       | Number of lines in the data file                            |
| `bytes`       | Size of the uncompressed data                               |
| `sha256`      | SHA-256 of the data file                                    |
| `generator`   | For synthetic data: seed, profile version, generator version |

## Golden file

Each line is a JSON object with `line` (the 1-based line number of the last fragment) and the canonical fields from `src/ais_bench/generator/schema.py`. Values use the canonical units that the schema defines.

## Private datasets

A private dataset uses this format on the run machine. The repository holds only the sidecar-style aggregates: message counts by type, multipart share, tag-block share, malformed-line share, and time span. A count below 10 is hidden.
