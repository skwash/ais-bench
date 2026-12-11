#!/usr/bin/env bash
# Install the Node harness libraries at the versions pinned in harnesses/node/package-lock.json.
# They install to harnesses/node/node_modules, which Git ignores.
# Run it with the Node version that CI uses (22 or newer).
#
# Usage: scripts/make-node.sh
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root/harnesses/node"
npm ci --ignore-scripts
