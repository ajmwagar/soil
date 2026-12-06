#!/bin/sh
# Reproduce the Stage 3 self-compilation attempt and print a receipt.
# This is a gate, not a claim: a missing primitive is reported as `blocked`.
set -eu
cd "$(dirname "$0")/.."

WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"}
OUT=${TMPDIR:-/tmp}/soil-stage3-receipt
SOURCE="$(cat compiler/runtime.soil compiler/core.soil)"

set +e
wasmtime run --dir . -W max-wasm-stack=67108864 "$WASM" \
  --prelude core/prelude.soil --call main \
  compiler/core.soil compiler/main.soil --arg "$SOURCE" \
  > "$OUT.bytes" 2> "$OUT.err"
RC=$?
set -e

OUTPUT=$(cat "$OUT.bytes")
STATUS=error
BLOCKER=
if [ "$RC" -eq 0 ]; then
  STATUS=ok
elif printf '%s\n' "$OUTPUT" | grep -q '^missing index '; then
  STATUS=blocked
  BLOCKER=$(printf '%s\n' "$OUTPUT" | grep '^missing index ' | tail -n 1 | sed 's/^missing index //')
fi

printf '{\n'
printf '  "schema": "soil.selfhost.stage3.receipt.v1",\n'
printf '  "status": "%s",\n' "$STATUS"
printf '  "blocker": "%s",\n' "$BLOCKER"
printf '  "exit_code": %s,\n' "$RC"
printf '  "soil_wasm": "%s",\n' "$WASM"
printf '  "soil_wasm_sha256": "%s",\n' "$(sha256sum "$WASM" | cut -d' ' -f1)"
printf '  "runtime_sha256": "%s",\n' "$(sha256sum compiler/runtime.soil | cut -d' ' -f1)"
printf '  "core_sha256": "%s",\n' "$(sha256sum compiler/core.soil | cut -d' ' -f1)"
printf '  "output_sha256": "%s"\n' "$(sha256sum "$OUT.bytes" | cut -d' ' -f1)"
printf '}\n'

if [ "$STATUS" = error ]; then
  cat "$OUT.err" >&2
  exit 1
fi
