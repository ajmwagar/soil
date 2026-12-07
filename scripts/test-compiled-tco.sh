#!/bin/sh
# Lightweight compiled tail-call regression. No runtime or heavy build.
set -eu
cd "$(dirname "$0")/.."
OUT=${TMPDIR:-/tmp}/compiled-tco
./scripts/soil-run.sh core/prelude.soil "$(cat tests/compiled-tco.soil)" \
  compiler/core.soil compiler/main.soil > "$OUT-bytes.txt"
python3 scripts/bytes-to-wasm.py "$OUT-bytes.txt" "$OUT.wasm"
wasm-tools validate "$OUT.wasm"
direct=$(wasmtime run --invoke 'tco-sum' "$OUT.wasm" 50000 0 2>/dev/null | tail -n 1)
test "$direct" = "1250025000" || { echo "FAIL direct TCO: $direct" >&2; exit 1; }
mutual=$(wasmtime run --invoke 'tco-even?' "$OUT.wasm" 100001 2>/dev/null | tail -n 1)
test "$mutual" = "0" || { echo "FAIL mutual TCO: $mutual" >&2; exit 1; }
if wasmtime run --invoke 'tco-non-tail-sum' "$OUT.wasm" 100000 >/dev/null 2>"$OUT-nontail.err"; then
  echo "FAIL non-tail recursion unexpectedly completed" >&2
  exit 1
fi
grep -q 'call stack exhausted' "$OUT-nontail.err"
echo "compiled TCO: ok (direct and mutual); non-tail bounded failure: ok"
