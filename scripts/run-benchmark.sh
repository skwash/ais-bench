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

ais generate --profile profiles/realistic-v1.toml --seed 1 --messages 200000 --id synthetic-v1 --out "$DATA"
ais generate-adversarial --profile profiles/realistic-v1.toml --seed 1 --per-mutation 100 --id adversarial-v1 --out "$DATA"
uv run python datasets/vernon-2016/convert.py --out "$DATA"

ais describe --dataset "$DATA/synthetic-v1" --out "$OUT/synthetic-v1.describe.json" > /dev/null
ais describe --dataset "$DATA/vernon-2016" --out "$OUT/vernon-2016.describe.json" > /dev/null

for adapter in "${ADAPTERS[@]}"; do
  python="envs/${adapter}/bin/python"
  "$python" -m ais_bench.cli decode --adapter "$adapter" --dataset "$DATA/synthetic-v1" --out "$DATA/records/${adapter}.zst"
  ais score --dataset "$DATA/synthetic-v1" --records "$DATA/records/${adapter}.zst" --out "$OUT/${adapter}.accuracy.json" > /dev/null
  ais robustness --adapter "$adapter" --python "$python" --dataset "$DATA/adversarial-v1" --out "$OUT/${adapter}.robustness.json" > /dev/null
  for dataset in synthetic-v1 vernon-2016; do
    ais perf --adapter "$adapter" --python "$python" --dataset "$DATA/$dataset" --repeats 5 --out "$OUT/${adapter}.perf.${dataset}.json" > /dev/null
  done
done

ais validate-results --results "$OUT"
