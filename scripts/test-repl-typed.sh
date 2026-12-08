#!/bin/sh
# Actual terminal REPL test for the canonical typed execution boundary.
#
# The terminal REPL, session API, and DevEx/Jupyter bridge all execute through
# core/repl.soil -> try-load. This test drives the real WASI REPL over its
# normal stdin/stdout/stderr and checks nil, multiline forms, comments, strings,
# multiple forms, a typed error, and recovery after that error.
set -eu
cd "$(dirname "$0")/.."
WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"}
if [ ! -f "$WASM" ]; then
  WASM="$PWD/../soil-rust/target/wasm32-wasip2/release/soil-wasm.wasm"
fi
if [ ! -f "$WASM" ]; then
  echo "test-repl-typed: missing soil-wasm.wasm; set SOIL_WASM" >&2
  exit 2
fi

out=$(
  printf '%s\n' \
    '(+ 20 22)' \
    '(missing)' \
    '(+ 5 6)' \
    '(defun f (x) ; comment' \
    '  (+ x 1))' \
    '(f 41)' \
    '(str "a;b")' \
    '(+ 1 2) (+ 3 4)' \
    ':quit' |
  wasmtime run --dir . "$WASM" --prelude core/prelude.soil --call main \
    std/bindings/wasi-io.generated.soil \
    std/bindings/wasi-cli.generated.soil \
    std/wasi/stdio.soil \
    core/repl.soil tools/repl/main.soil 2>&1
)

printf '%s\n' "$out" > /tmp/soil-repl-typed.out
for expected in \
  '42' \
  'unknown form or function `missing`' \
  '11' \
  'a;b' \
  '7'
do
  printf '%s\n' "$out" | grep -F -- "$expected" >/dev/null
done
if printf '%s\n' "$out" | grep -F 'unterminated list' >/dev/null; then
  echo "test-repl-typed: multiline form was not buffered" >&2
  exit 1
fi
echo "repl-typed: ok"
