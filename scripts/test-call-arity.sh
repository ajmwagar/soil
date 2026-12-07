#!/bin/sh
# Regression: reject fixed-arity calls with the wrong operand count before
# emitting a Wasm binary, and keep the matching valid call executable.
set -eu
cd "$(dirname "$0")/.."
OUT=${TMPDIR:-/tmp}/call-arity

SOURCE=$(cat tests/call-arity-good.soil)
./scripts/soil-run.sh core/prelude.soil "$SOURCE" \
  compiler/core.soil compiler/main.soil > "$OUT-good-bytes.txt"
python3 scripts/bytes-to-wasm.py "$OUT-good-bytes.txt" "$OUT-good.wasm"
wasm-tools validate "$OUT-good.wasm"
actual=$(wasmtime run --invoke good "$OUT-good.wasm" 2>/dev/null | tail -n 1)
test "$actual" = "42" || { echo "FAIL good: expected 42, got $actual" >&2; exit 1; }
echo "ok good = $actual"

SOURCE=$(cat tests/call-arity-bad.soil)
if ./scripts/soil-run.sh core/prelude.soil "$SOURCE" \
  compiler/core.soil compiler/main.soil > "$OUT-bad-bytes.txt" 2> "$OUT-bad-err.txt"; then
  echo "FAIL bad: compiler exited zero on an arity error" >&2
  exit 1
fi
if grep -q 'call arity: callee expects 2 args, got 1' "$OUT-bad-err.txt"; then
  echo "ok bad rejected with deterministic arity diagnostic"
else
  echo "FAIL bad: expected arity diagnostic, got:" >&2
  cat "$OUT-bad-bytes.txt" "$OUT-bad-err.txt" >&2
  exit 1
fi
if grep -q '(0 97 115 109' "$OUT-bad-bytes.txt"; then
  echo "FAIL bad: emitted a Wasm module" >&2
  exit 1
fi
SOURCE=$(cat tests/call-arity-cond-bad.soil)
if ./scripts/soil-run.sh core/prelude.soil "$SOURCE" \
  compiler/core.soil compiler/main.soil > "$OUT-cond-bytes.txt" 2> "$OUT-cond-err.txt"; then
  echo "FAIL bad cond: compiler exited zero on an arity error" >&2
  exit 1
fi
if grep -q 'call arity: callee expects 2 args, got 1' "$OUT-cond-err.txt"; then
  echo "ok bad cond test rejected"
else
  echo "FAIL bad cond: expected arity diagnostic" >&2
  cat "$OUT-cond-err.txt" >&2
  exit 1
fi

echo "call-arity: ok"
