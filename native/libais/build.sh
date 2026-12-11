#!/usr/bin/env bash
# Build the native libais harness. Fetches the pinned libais sdist from PyPI, verifies its
# SHA-256, and compiles the library C++ sources (not the CPython binding) with the harness.
# Output: native/libais/build/ais-bench-libais
set -euo pipefail

VERSION=0.17
SDIST_URL=https://files.pythonhosted.org/packages/8c/be/df64b5f1dfa2bc26f7cc4c8483129ef6cdf8683c93789439f67701fb4c26/libais-0.17.tar.gz
SDIST_SHA256=eb2aea2298c5e976927d748e4c0d01e1fdda2dc1d792003fdd6059041350d35f
CXX=${CXX:-g++}
OPT_FLAGS="-O3 -DNDEBUG -std=c++17"

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
build=$here/build
mkdir -p "$build/obj"

tarball=$build/libais-$VERSION.tar.gz
if [ ! -f "$tarball" ]; then
  curl -fsSL -o "$tarball" "$SDIST_URL"
fi
echo "$SDIST_SHA256  $tarball" | sha256sum -c --quiet - || { echo "libais sdist checksum mismatch" >&2; rm -f "$tarball"; exit 1; }
if [ ! -d "$build/libais-$VERSION" ]; then
  tar -xzf "$tarball" -C "$build"
fi

src=$build/libais-$VERSION/src/libais
objects=()
for file in "$src"/*.cpp; do
  name=$(basename "$file" .cpp)
  case "$name" in ais_py|ais_decode_normed) continue ;; esac
  object=$build/obj/$name.o
  if [ ! -f "$object" ]; then
    $CXX $OPT_FLAGS -I"$src" -c "$file" -o "$object"
  fi
  objects+=("$object")
done

compiler=$($CXX --version | head -1)
$CXX $OPT_FLAGS -I"$src" \
  -DBUILD_COMPILER="\"$compiler\"" -DBUILD_FLAGS="\"$OPT_FLAGS\"" \
  -DLIBAIS_VERSION_STRING="\"$VERSION\"" -DLIBAIS_SOURCE_SHA256="\"$SDIST_SHA256\"" \
  "$here/ais_bench_libais.cpp" "${objects[@]}" -o "$build/ais-bench-libais"
echo "built $build/ais-bench-libais"
