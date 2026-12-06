#!/bin/sh
# Validate the Stage3 self-hosted compiler and execute it on a fixed fixture.
set -eu
cd "$(dirname "$0")/.."
OUT=${TMPDIR:-/tmp}/stage3-execute
SOURCE="$(cat compiler/runtime.soil compiler/core.soil tests/stage3-driver.soil)"
WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"}
wasmtime run --dir . -W max-wasm-stack=67108864 "$WASM" \
  --prelude core/prelude.soil --call main \
  compiler/core.soil compiler/main.soil --arg "$SOURCE" > "$OUT-bytes.txt"
python3 scripts/bytes-to-wasm.py "$OUT-bytes.txt" "$OUT.wasm"
wasm-tools validate "$OUT.wasm"
actual=$(wasmtime run --invoke main "$OUT.wasm" 2>/dev/null | tail -n 1)
test "$actual" = "42" || { echo "FAIL stage3 execute: expected 42, got $actual" >&2; exit 1; }
echo "stage3 execute: ok"
