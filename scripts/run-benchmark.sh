#!/usr/bin/env bash
# Run the whole benchmark and write the result files to results/<run-id>/.
# One run covers the Python adapters, the native harnesses, and the Node and Ruby libraries.
#
# Each library has one headline run (tags as-is when the library reads tag blocks, stripped when it does not, and the
# checksum default). The headline run gives accuracy, robustness, completeness, and performance results. Every other
# configuration of the run matrix (`ais-bench run-matrix --library <library>`, from the keys `tags_supported` and
# `checksum_options` of libraries/<library>.toml) gives a performance file only:
# `<library>.perf.<dataset>.<tags>-<checksum>.json`. See docs/design.md, "Run matrix".
# Run it with Node 22 or newer on the PATH, after `make-env.sh`, `make-native.sh`, `make-node.sh`, and
# `make-ruby.sh`, with Ruby 3.1 or newer on the PATH.
# Every output is rewritten on each run, so a repeated run with the same run id gives the same file set.
#
# The private dataset `private-a` is optional and local. When data/private-a.json exists and verifies, every run also
# gets a perf report and a describe file for it, with 3 repeats instead of 5 (a pass over 33M lines is long). It has no
# golden file, no records, and no accuracy result. The repository never holds its data or its recipe.
#
# Datasets with no golden file (`vernon-2016` and `private-a`) also get a completeness result for each run:
# `<run>.completeness.<dataset>.json` (see docs/design.md). It needs a records pass. The pass writes plain records, counts
# them against the reference of the neutral reader, and deletes them. For `private-a` the pass adds 5 to 15 minutes
# and 7 GB of temporary disk space for each run. Each run reads its accuracy result to
# list the types that it does not decode.
#
# `ais score` also writes `binary_pairs` (outcome of each DAC and FI pair of types 6 and 8) and `name_extension` (type 21)
# into each accuracy result. The Binary messages page reads them. No extra step is needed.
#
# Usage: [ONLY=node|ruby] scripts/run-benchmark.sh <run-id> [adapter ...]
#   ONLY=node or ONLY=ruby runs the libraries of that harness, then maintenance and validate-results. Use the run id of an
#   earlier run to add the results to its output directory. The default runs everything.
#   An adapter list limits the Python adapters. The native, Node, and Ruby runs always happen.
set -euo pipefail

RUN="${1:?usage: run-benchmark.sh <run-id> [adapter ...]}"
shift || true
ADAPTERS=("$@")
[ ${#ADAPTERS[@]} -gt 0 ] || ADAPTERS=(pyais libais-py marlin-py)
NATIVE_HARNESSES=(libais marlin)
NODE_LIBRARIES=(ais-nmea-decoder aisparser)
RUBY_LIBRARIES=(nmea_plus)
ONLY="${ONLY:-}"
case "$ONLY" in
  "") SCRIPT_LIBRARIES=("${NODE_LIBRARIES[@]}" "${RUBY_LIBRARIES[@]}") ;;
  node) SCRIPT_LIBRARIES=("${NODE_LIBRARIES[@]}") ;;
  ruby) SCRIPT_LIBRARIES=("${RUBY_LIBRARIES[@]}") ;;
  *) echo "run-benchmark: ONLY must be empty, node, or ruby" >&2; exit 1 ;;
esac
OUT="results/${RUN}"
DATA=data
mkdir -p "$OUT" "$DATA/records"

ais() { uv run ais-bench "$@"; }
# Print the extra configurations of a library as "<tags> <checksum>" lines.
extra_runs() { ais run-matrix --library "$1"; }
die() { echo "run-benchmark: $*" >&2; exit 1; }

SYNTHETIC=datasets/synthetic-v1/synthetic-v1
ADVERSARIAL=datasets/adversarial-v1/adversarial-v1

for adapter in "${ADAPTERS[@]}"; do
  [ -x "envs/${adapter}/bin/python" ] || die "envs/${adapter} is missing. Run scripts/make-env.sh ${adapter}."
done
for harness in "${NATIVE_HARNESSES[@]}"; do
  [ -x "native/${harness}/build/ais-bench-${harness}" ] || [ -x "native/${harness}/target/release/ais-bench-${harness}" ] \
    || die "the ${harness} native harness is not built. Run scripts/make-native.sh."
done
if [ "$ONLY" != ruby ]; then
  [ -d harnesses/node/node_modules ] || die "Node libraries are missing. Run scripts/make-node.sh."
  node -e 'process.exit(parseInt(process.versions.node) >= 22 ? 0 : 1)' || die "Node 22 or newer is required."
fi
if [ "$ONLY" != node ]; then
  [ -d harnesses/ruby/vendor/bundle ] || die "Ruby libraries are missing. Run scripts/make-ruby.sh."
fi

ais verify --dataset "$SYNTHETIC"
ais verify --dataset "$ADVERSARIAL"
uv run python datasets/vernon-2016/convert.py --out "$DATA"
VERNON="$DATA/vernon-2016"
PERF_DATASETS=("$SYNTHETIC" "$VERNON")
REPEATS=5
PRIVATE_REPEATS=3
PRIVATE="$DATA/private-a"
# Node needs a larger heap than its default to hold every line of the private dataset.
PRIVATE_NODE_OPTIONS="--max-old-space-size=49152"

repeats_for() { if [ "$(basename "$1")" = "private-a" ]; then echo "$PRIVATE_REPEATS"; else echo "$REPEATS"; fi; }

if [ -f "$PRIVATE.json" ] && ais verify --dataset "$PRIVATE"; then
  PERF_DATASETS+=("$PRIVATE")
else
  echo "run-benchmark: private-a is absent or failed verification. The run skips it." >&2
fi

ais describe --dataset "$SYNTHETIC" --out "$OUT/synthetic-v1.describe.json" > /dev/null
ais describe --dataset "$VERNON" --out "$OUT/vernon-2016.describe.json" > /dev/null
# `describe` hides every count below 10 and writes no line, name, or position.
if [[ " ${PERF_DATASETS[*]} " == *" $PRIVATE "* ]]; then
  ais describe --dataset "$PRIVATE" --out "$OUT/private-a.describe.json" > /dev/null
fi

if [ -z "$ONLY" ]; then

# Python adapters. Vernon has no golden file, so it gets performance results and decoded counts only.
for adapter in "${ADAPTERS[@]}"; do
  python="envs/${adapter}/bin/python"
  "$python" -m ais_bench.cli decode --adapter "$adapter" --dataset "$SYNTHETIC" --out "$DATA/records/${adapter}.zst"
  ais score --dataset "$SYNTHETIC" --records "$DATA/records/${adapter}.zst" --out "$OUT/${adapter}.accuracy.json" > /dev/null
  ais robustness --adapter "$adapter" --python "$python" --dataset "$ADVERSARIAL" --out "$OUT/${adapter}.robustness.json" > /dev/null
  for dataset in "${PERF_DATASETS[@]}"; do
    ais perf --adapter "$adapter" --python "$python" --dataset "$dataset" --repeats "$(repeats_for "$dataset")" --out "$OUT/${adapter}.perf.$(basename "$dataset").json" > /dev/null
    while read -r tags checksum <&3; do
      ais perf --adapter "$adapter" --python "$python" --dataset "$dataset" --repeats "$(repeats_for "$dataset")" \
        --tags "$tags" --checksum "$checksum" --out "$OUT/${adapter}.perf.$(basename "$dataset").${tags}-${checksum}.json" > /dev/null
    done 3< <(extra_runs "$adapter")
    if [ "$dataset" != "$SYNTHETIC" ]; then
      "$python" -m ais_bench.cli decode --adapter "$adapter" --dataset "$dataset" \
        --completeness "$OUT/${adapter}.completeness.$(basename "$dataset").json" --accuracy "$OUT/${adapter}.accuracy.json" > /dev/null
    fi
  done
done

# Native harnesses. They have no robustness mode, so the run has no robustness file for them.
for harness in "${NATIVE_HARNESSES[@]}"; do
  for dataset in "${PERF_DATASETS[@]}"; do
    name="$(basename "$dataset")"
    work="$DATA/records/native/${name}"
    extra=()
    [ "$name" = "synthetic-v1" ] || [ "$name" = "vernon-2016" ] || extra=(--no-records)
    [ "$name" = "synthetic-v1" ] || extra+=(--completeness "$OUT/${harness}.completeness.${name}.json" --accuracy "$OUT/${harness}.accuracy.json")
    uv run python scripts/run-native.py "$harness" "$dataset" "$work" --cpu 1 --repeats "$(repeats_for "$dataset")" "${extra[@]}"
    mv "$work/${harness}.perf.${name}.json" "$OUT/"
    while read -r tags checksum <&3; do
      uv run python scripts/run-native.py "$harness" "$dataset" "$work" --cpu 1 --repeats "$(repeats_for "$dataset")" \
        --tags "$tags" --checksum "$checksum" --no-records
      mv "$work/${harness}.perf.${name}.${tags}-${checksum}.json" "$OUT/"
    done 3< <(extra_runs "$harness")
    # The accuracy result of the run must exist before the completeness pass of the next dataset.
    if [ "$name" = "synthetic-v1" ]; then
      ais score --dataset "$SYNTHETIC" --records "$work/${harness}.zst" --out "$OUT/${harness}.accuracy.json" > /dev/null
    fi
  done
done

fi

# Node and Ruby libraries. Each library runs its headline configuration, then the extra performance configurations.
for library in "${SCRIPT_LIBRARIES[@]}"; do
  work="$DATA/records/node" # Ruby records go here too. The sample and consensus scripts read this directory.
  uv run python scripts/run-harness.py "$library" "$work" --dataset "$SYNTHETIC" --adversarial "$ADVERSARIAL" --cpu 1
  mv "$work/${library}.perf.synthetic-v1.json" "$work/${library}.robustness.json" "$OUT/"
  ais score --dataset "$SYNTHETIC" --records "$work/${library}.records.zst" --out "$OUT/${library}.accuracy.json" > /dev/null
  uv run python scripts/run-harness.py "$library" "$work/vernon" --dataset "$VERNON" --cpu 1 \
    --completeness "$OUT/${library}.completeness.vernon-2016.json" --accuracy "$OUT/${library}.accuracy.json"
  mv "$work/vernon/${library}.perf.vernon-2016.json" "$OUT/"
  if [[ " ${PERF_DATASETS[*]} " == *" $PRIVATE "* ]]; then
    NODE_OPTIONS="$PRIVATE_NODE_OPTIONS" uv run python scripts/run-harness.py "$library" "$work/private-a" --dataset "$PRIVATE" --cpu 1 --repeats "$PRIVATE_REPEATS" --no-records \
      --completeness "$OUT/${library}.completeness.private-a.json" --accuracy "$OUT/${library}.accuracy.json"
    mv "$work/private-a/${library}.perf.private-a.json" "$OUT/"
  fi
  while read -r tags checksum <&3; do
    for dataset in "${PERF_DATASETS[@]}"; do
      name="$(basename "$dataset")"
      options=""
      [ "$name" != "private-a" ] || options="$PRIVATE_NODE_OPTIONS"
      NODE_OPTIONS="$options" uv run python scripts/run-harness.py "$library" "$work/extra" --dataset "$dataset" --cpu 1 \
        --repeats "$(repeats_for "$dataset")" --tags "$tags" --checksum "$checksum" --no-records
      mv "$work/extra/${library}.perf.${name}.${tags}-${checksum}.json" "$OUT/"
    done
  done 3< <(extra_runs "$library")
done

# Release dates come from the package registries and need the network.
ais maintenance --libraries libraries --out "$OUT/maintenance.json"

# Sample messages of each type with the output of each library, for the message type pages. It reads the records files.
uv run python scripts/make-type-samples.py --out "$OUT/type-samples.json"

ais validate-results --results "$OUT" --libraries libraries

# Decoded message counts. Vernon has no golden file, so these counts show the differences between libraries.
uv run python - "$OUT" <<'PY'
import json, sys
from pathlib import Path

for path in sorted(Path(sys.argv[1]).glob("*.perf.*.json")):
    report = json.loads(path.read_text())
    adapter, _, dataset, *configuration = path.name[: -len(".json")].split(".")
    print(f"{adapter:20} {dataset:14} {(configuration or ['headline'])[0]:18} decoded={report['parse']['messages']:>10,}")
PY
