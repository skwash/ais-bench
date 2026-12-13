#!/usr/bin/env bash
# Build the consensus reference and score each run against it, for the datasets in the list.
# It reads the records that `run-benchmark.sh` keeps in data/records, and it writes:
#   data/<dataset>.consensus.jsonl.zst            the consensus golden file. It holds values. Keep it local.
#   results/<run-id>/<dataset>.consensus.json     counts only
#   results/<run-id>/<run>.consensus-accuracy.<dataset>.json   counts only
# The run names come from the file names, so a renamed library needs no change here.
# `synthetic-v1` also gets a validation section that compares the consensus with its true golden file.
# `private-a` needs records of each run in data/records/private-a/<run>.zst (the benchmark does not keep them,
# because they are large). The script skips it when they are missing.
#
# Usage: [DATA=data] [GOLDEN_DIR=data] [AIS_BENCH=command] scripts/run-consensus.sh <run-id> [dataset ...]
set -euo pipefail

RUN="${1:?usage: run-consensus.sh <run-id> [dataset ...]}"
shift || true
DATASETS=("$@")
[ ${#DATASETS[@]} -gt 0 ] || DATASETS=(synthetic-v1 vernon-2016)
DATA="${DATA:-data}"
GOLDEN_DIR="${GOLDEN_DIR:-data}"
OUT="results/${RUN}"
mkdir -p "$OUT" "$GOLDEN_DIR/cache"

# AIS_BENCH sets another command, for a machine where `uv run` is not the way to start the tool.
ais() { ${AIS_BENCH:-uv run ais-bench} "$@"; }

# Print one RUN=FILE pair for each records file of a dataset. Python adapters keep the records of
# synthetic-v1 in data/records, and the records of the other datasets in data/records/<dataset>.
run_files() {
  local dataset="$1" file python_dir node_dir
  if [ "$dataset" = synthetic-v1 ]; then
    python_dir="$DATA/records"
    node_dir="$DATA/records/node"
  else
    python_dir="$DATA/records/$dataset"
    node_dir="$DATA/records/node/${dataset%-2016}"
  fi
  for file in "$python_dir"/*.zst; do [ -e "$file" ] && echo "$(basename "$file" .zst)=$file"; done
  for file in "$DATA/records/native/$dataset"/*.zst; do [ -e "$file" ] && echo "$(basename "$file" .zst)=$file"; done
  for file in "$node_dir"/*.records.zst; do [ -e "$file" ] && echo "$(basename "$file" .records.zst)=$file"; done
  return 0
}

for dataset in "${DATASETS[@]}"; do
  prefix="$DATA/$dataset"
  [ "$dataset" = synthetic-v1 ] && prefix="datasets/synthetic-v1/synthetic-v1"
  extra=()
  [ "$dataset" = synthetic-v1 ] && extra=(--truth "datasets/synthetic-v1/synthetic-v1.golden.jsonl.zst")
  mapfile -t runs < <(run_files "$dataset")
  if [ ${#runs[@]} -lt 3 ]; then
    echo "run-consensus: $dataset has fewer than 3 records files. Skipping it." >&2
    continue
  fi
  args=()
  for entry in "${runs[@]}"; do args+=(--records "$entry"); done
  ais consensus --dataset "$prefix" "${args[@]}" --out "$GOLDEN_DIR/$dataset" --results "$OUT" --cache "$GOLDEN_DIR/cache" "${extra[@]}"
done

ais validate-results --results "$OUT"
