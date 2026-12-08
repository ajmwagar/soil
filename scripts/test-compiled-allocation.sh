#!/bin/sh
# Compiled checked-allocation and fatal host-trap regression.
set -eu
cd "$(dirname "$0")/.."
OUT=${TMPDIR:-/tmp}/compiled-allocation
SOURCE="$(cat compiler/runtime.soil tests/compiled-allocation.soil)"
./scripts/soil-run.sh core/prelude.soil "$SOURCE" \
  compiler/core.soil compiler/main.soil > "$OUT-bytes.txt"
python3 scripts/bytes-to-wasm.py "$OUT-bytes.txt" "$OUT.wasm"
wasm-tools validate "$OUT.wasm"
for fn in alloc-normal alloc-zero alloc-negative alloc-overflow alloc-exhausted bytes-push-grows; do
  val=$(wasmtime run --invoke "$fn" "$OUT.wasm" 2>/dev/null | tail -n 1)
  test "$val" = "1" || { echo "FAIL $fn: $val" >&2; exit 1; }
done
if wasmtime run --invoke 'alloc-fatal' "$OUT.wasm" >/dev/null 2>"$OUT-fatal.err"; then
  echo "FAIL alloc-fatal unexpectedly completed" >&2
  exit 1
fi
grep -q 'out of bounds memory access' "$OUT-fatal.err"
echo "compiled allocation: ok (normal/boundary/OOM/overflow/negative; fatal host trap bounded)"
