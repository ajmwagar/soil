#!/bin/sh
# SPDX-License-Identifier: MIT OR Apache-2.0
# Canonical ajmwagar/soil is the language/spec repository. Rust bootstrap
# implementation belongs in ajmwagar/soil-rust; runtime hosting belongs in Loam.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

bad=$(git ls-files | grep -E '(^|/)Cargo\.(toml|lock)$|(^|/)rust-toolchain(\.|$)|^\.cargo/|\.rs$' || true)
if [ -n "$bad" ]; then
  printf '%s\n' 'canonical soil must not track Rust implementation/Cargo:' >&2
  printf '%s\n' "$bad" >&2
  exit 1
fi
printf '%s\n' 'canonical soil: no tracked Rust/Cargo implementation'
