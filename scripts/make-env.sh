#!/usr/bin/env bash
# Create or update the virtual environment of one library under envs/<adapter>.
# Each library gets its own environment, so versions cannot conflict.
#
# Usage: scripts/make-env.sh <pyais|libais-py|marlin-py> [version]
set -euo pipefail

adapter=$1
version=${2:-}
case "$adapter" in
  pyais) package=pyais ;;
  libais-py) package=libais ;;
  marlin-py) package=marlin-py ;;
  *) echo "unknown adapter: $adapter" >&2; exit 2 ;;
esac

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
env_dir="$root/envs/$adapter"
[ -d "$env_dir" ] || uv venv --quiet "$env_dir"
uv pip install --quiet --python "$env_dir/bin/python" --upgrade -e "$root" "${package}${version:+==$version}"
"$env_dir/bin/python" -c "import importlib.metadata as m; print('$adapter', m.version('$package'))"
