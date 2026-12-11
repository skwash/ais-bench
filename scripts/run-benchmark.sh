#!/usr/bin/env bash
# Run the whole benchmark and write the result files to results/<run-id>/.
# Usage: scripts/run-benchmark.sh <run-id> [adapter ...]
set -euo pipefail

RUN="${1:?usage: run-benchmark.sh <run-id> [adapter ...]}"
shift || true
ADAPTERS=("$@")
[ ${#ADAPTERS[@]} -gt 0 ] || ADAPTERS=(pyais libais marlin)
OUT="results/${RUN}"
DATA=data
mkdir -p "$OUT" "$DATA/records"

ais() { uv run ais-bench "$@"; }

SYNTHETIC=datasets/synthetic-v1/synthetic-v1
ADVERSARIAL=datasets/adversarial-v1/adversarial-v1
ais verify --dataset "$SYNTHETIC"
ais verify --dataset "$ADVERSARIAL"
uv run python datasets/vernon-2016/convert.py --out "$DATA"

ais describe --dataset "$SYNTHETIC" --out "$OUT/synthetic-v1.describe.json" > /dev/null
ais describe --dataset "$DATA/vernon-2016" --out "$OUT/vernon-2016.describe.json" > /dev/null

for adapter in "${ADAPTERS[@]}"; do
  python="envs/${adapter}/bin/python"
  "$python" -m ais_bench.cli decode --adapter "$adapter" --dataset "$SYNTHETIC" --out "$DATA/records/${adapter}.zst"
  ais score --dataset "$SYNTHETIC" --records "$DATA/records/${adapter}.zst" --out "$OUT/${adapter}.accuracy.json" > /dev/null
  ais robustness --adapter "$adapter" --python "$python" --dataset "$ADVERSARIAL" --out "$OUT/${adapter}.robustness.json" > /dev/null
  for dataset in "$SYNTHETIC" "$DATA/vernon-2016"; do
    name="$(basename "$dataset")"
    ais perf --adapter "$adapter" --python "$python" --dataset "$dataset" --repeats 5 --out "$OUT/${adapter}.perf.${name}.json" > /dev/null
  done
done

# Node libraries run through the Node harness. Run `scripts/make-node.sh` first, with Node 22 or newer.
if [ -d harnesses/node/node_modules ]; then
  for library in ais-nmea-decoder aisparser aisparser-checksum; do
    uv run python scripts/run-node.py "$library" "$DATA/records/node" --dataset "$SYNTHETIC" --adversarial "$ADVERSARIAL" --cpu 1
    mv "$DATA/records/node/${library}.perf.synthetic-v1.json" "$DATA/records/node/${library}.robustness.json" "$OUT/"
    ais score --dataset "$SYNTHETIC" --records "$DATA/records/node/${library}.records.zst" --out "$OUT/${library}.accuracy.json" > /dev/null
  done
fi

# Release dates come from the package registries and need the network.
ais maintenance --libraries libraries --out "$OUT/maintenance.json"

ais validate-results --results "$OUT"
