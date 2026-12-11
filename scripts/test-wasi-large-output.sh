#!/bin/sh
# SPDX-License-Identifier: MIT OR Apache-2.0
# Regression for the WASI 4096-byte blocking-write limit that used to trap the
# Soil image runtime ("Buffer too large for blocking-write-and-flush") on large
# plots, tables, or rich results.
set -eu
cd "$(dirname "$0")/.."
WASM=${SOIL_WASM:?set SOIL_WASM to the built soil-wasm.wasm}
WASMTIME=${WASMTIME:-wasmtime}
TMP=soil-wasi-large-output-$$.soil
OUT=$(mktemp)
ERR=$(mktemp)
trap 'rm -f "$TMP" "$OUT" "$ERR"' EXIT

python3 - "$TMP" <<'PY'
import sys
n = 1_000_000
with open(sys.argv[1], "w", encoding="utf-8") as stream:
    stream.write('(defun main () (stdout-write "' + ("a" * n) + '"))\n')
PY

set +e
"$WASMTIME" run --dir . "$WASM" --prelude core/prelude.soil --call main \
  std/bindings/wasi-io.generated.soil \
  std/bindings/wasi-cli.generated.soil \
  std/wasi/stdio.soil "$TMP" >"$OUT" 2>"$ERR"
rc=$?
set -e

if [ "$rc" -ne 0 ]; then
  cat "$ERR" >&2
  echo "wasi-large-output: runner failed (status $rc)" >&2
  exit 1
fi
if grep -F 'Buffer too large for blocking-write-and-flush' "$ERR" >/dev/null; then
  cat "$ERR" >&2
  echo "wasi-large-output: WASI write limit trap regressed" >&2
  exit 1
fi
bytes=$(wc -c <"$OUT")
if [ "$bytes" -lt 1000000 ]; then
  echo "wasi-large-output: expected >=1000000 bytes, got $bytes" >&2
  exit 1
fi
echo "wasi-large-output: ok ($bytes bytes)"
