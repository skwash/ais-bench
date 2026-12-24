#!/usr/bin/env bash
# Install the Ruby harness libraries at the versions pinned in harnesses/ruby/Gemfile.lock.
# They install to harnesses/ruby/vendor/bundle, which Git ignores. Needs Ruby 3.1 or newer and Bundler 2.6 or newer.
#
# Usage: scripts/make-ruby.sh
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root/harnesses/ruby"
BUNDLE_GEMFILE="$PWD/Gemfile" BUNDLE_PATH="$PWD/vendor/bundle" BUNDLE_FROZEN=true bundle install
