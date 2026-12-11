#!/usr/bin/env bash
# Build the native harnesses under native/. They decode with a library core and no Python bindings.
# Sources are fetched at pinned versions with checksums: libais from its PyPI sdist, marlin-ais
# from crates.io through Cargo.lock.
#
# Usage: scripts/make-native.sh [libais|marlin|all]
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
target=${1:-all}
case "$target" in
  libais|all) "$root/native/libais/build.sh" ;;
esac
case "$target" in
  marlin|all) (cd "$root/native/marlin" && cargo build --release --locked) ;;
esac
case "$target" in libais|marlin|all) ;; *) echo "unknown target: $target" >&2; exit 2 ;; esac
