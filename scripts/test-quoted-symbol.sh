#!/bin/sh
# Regression for quoted-symbol emission and its local-slot accounting.
set -eu
cd "$(dirname "$0")/.."
OUT=${TMPDIR:-/tmp}/quoted-symbol
SOURCE="$(cat compiler/runtime.soil tests/quoted-symbol.soil)"
./scripts/soil-run.sh core/prelude.soil "$SOURCE" \
  compiler/core.soil compiler/main.soil > "$OUT-bytes.txt"
python3 scripts/bytes-to-wasm.py "$OUT-bytes.txt" "$OUT.wasm"
wasm-tools validate "$OUT.wasm"
echo "quoted-symbol: ok"
