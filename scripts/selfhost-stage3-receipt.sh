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
VALIDATION=
WASM_SHA=
if [ "$RC" -eq 0 ]; then
  STATUS=emitted
  if python3 scripts/bytes-to-wasm.py "$OUT.bytes" "$OUT.wasm" >/dev/null 2>"$OUT.convert.err"; then
    WASM_SHA=$(sha256sum "$OUT.wasm" | cut -d' ' -f1)
    if wasm-tools validate "$OUT.wasm" >/dev/null 2>"$OUT.validate.err"; then
      STATUS=ok
    else
      STATUS=invalid-wasm
      VALIDATION=$(tail -n 1 "$OUT.validate.err")
    fi
  else
    STATUS=invalid-output
    VALIDATION=$(tail -n 1 "$OUT.convert.err")
  fi
elif printf '%s\n' "$OUTPUT" | grep -q '^missing index '; then
  STATUS=blocked
  BLOCKER=$(printf '%s\n' "$OUTPUT" | grep '^missing index ' | tail -n 1 | sed 's/^missing index //')
else
  VALIDATION=$(tail -n 1 "$OUT.err")
fi

printf '{\n'
printf '  "schema": "soil.selfhost.stage3.receipt.v2",\n'
printf '  "status": "%s",\n' "$STATUS"
printf '  "blocker": "%s",\n' "$BLOCKER"
printf '  "validation_error": "%s",\n' "$(printf '%s' "$VALIDATION" | sed 's/"/\\"/g')"
printf '  "exit_code": %s,\n' "$RC"
printf '  "soil_wasm": "%s",\n' "$WASM"
printf '  "soil_wasm_sha256": "%s",\n' "$(sha256sum "$WASM" | cut -d' ' -f1)"
printf '  "runtime_sha256": "%s",\n' "$(sha256sum compiler/runtime.soil | cut -d' ' -f1)"
printf '  "core_sha256": "%s",\n' "$(sha256sum compiler/core.soil | cut -d' ' -f1)"
printf '  "output_sha256": "%s",\n' "$(sha256sum "$OUT.bytes" | cut -d' ' -f1)"
printf '  "wasm_sha256": "%s"\n' "$WASM_SHA"
printf '}\n'

case "$STATUS" in
  ok|blocked) ;;
  *)
    [ -n "$VALIDATION" ] && echo "$VALIDATION" >&2
    exit 1
    ;;
esac
