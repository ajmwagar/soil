#!/bin/sh
# Stage4 fixed-point harness. Stage3 is built by the seed, then asked to
# compile the identical pinned runtime+compiler source. Output is validated,
# hashed, and compared with Stage3; if it differs, Stage4 compiles the source
# again for a Stage5 convergence check. Error text is never treated as bytes.
set -eu
cd "$(dirname "$0")/.."
OUT=${TMPDIR:-/tmp}/soil-stage4-receipt
SOURCE="$OUT.source.soil"
STAGE3_JSON="$OUT.stage3.json"
STAGE3_WASM="$OUT.stage3.wasm"
STAGE4_BYTES="$OUT.stage4.bytes"
STAGE4_WASM="$OUT.stage4.wasm"
STAGE4_ERR="$OUT.stage4.err"
STAGE5_BYTES="$OUT.stage5.bytes"
STAGE5_WASM="$OUT.stage5.wasm"
STAGE5_ERR="$OUT.stage5.err"
cat compiler/runtime.soil compiler/core.soil > "$SOURCE"
rm -f "$STAGE3_JSON" "$STAGE3_WASM" "${TMPDIR:-/tmp}/soil-stage3-receipt.wasm"
SOIL_WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"} \
  ./scripts/selfhost-stage3-receipt.sh > "$STAGE3_JSON"
if ! jq -e '.status == "ok"' "$STAGE3_JSON" >/dev/null 2>&1; then
  echo "stage3 receipt not ok" >&2
  cat "$STAGE3_JSON" >&2
  exit 1
fi
test -s "${TMPDIR:-/tmp}/soil-stage3-receipt.wasm" || { echo "stage3 wasm missing" >&2; exit 1; }
cp "${TMPDIR:-/tmp}/soil-stage3-receipt.wasm" "$STAGE3_WASM"
STATUS=stage4-error
ERROR=
if node --stack-size=65500 scripts/run-emitted.js "$STAGE3_WASM" "$SOURCE" "$STAGE4_BYTES" >"$OUT.stage4.stdout" 2>"$STAGE4_ERR"; then
  cp "$STAGE4_BYTES" "$STAGE4_WASM"
  if wasm-tools validate "$STAGE4_WASM" >"$OUT.stage4.validate" 2>&1; then
    if [ "$(sha256sum "$STAGE3_WASM" | cut -d' ' -f1)" = "$(sha256sum "$STAGE4_WASM" | cut -d' ' -f1)" ]; then
      STATUS=fixed-point
    else
      STATUS=stage4-different
    fi
  else
    STATUS=stage4-invalid
    ERROR=$(tail -n 1 "$OUT.stage4.validate" 2>/dev/null || tail -n 1 "$OUT.stage4.convert")
  fi
else
  ERROR=$(grep -m1 -E 'RuntimeError|RangeError|Error:' "$STAGE4_ERR" || tail -n 1 "$STAGE4_ERR")
fi
if [ "$STATUS" = stage4-different ]; then
  if node --stack-size=65500 scripts/run-emitted.js "$STAGE4_WASM" "$SOURCE" "$STAGE5_BYTES" >"$OUT.stage5.stdout" 2>"$STAGE5_ERR"; then
    cp "$STAGE5_BYTES" "$STAGE5_WASM"
    if wasm-tools validate "$STAGE5_WASM" >"$OUT.stage5.validate" 2>&1; then
      if [ "$(sha256sum "$STAGE4_WASM" | cut -d' ' -f1)" = "$(sha256sum "$STAGE5_WASM" | cut -d' ' -f1)" ]; then
        STATUS=stage4-converged
      else
        STATUS=stage5-different
      fi
    else
      STATUS=stage5-invalid
      ERROR=$(tail -n 1 "$OUT.stage5.validate" 2>/dev/null || tail -n 1 "$OUT.stage5.convert")
    fi
  else
    STATUS=stage5-error
    ERROR=$(grep -m1 -E 'RuntimeError|RangeError|Error:' "$STAGE5_ERR" || tail -n 1 "$STAGE5_ERR")
  fi
fi
json_escape() { python3 -c 'import json,sys; print(json.dumps(sys.stdin.read())[1:-1])' <<EOF
$1
EOF
}
printf '{\n'
printf '  "schema": "soil.selfhost.stage4.receipt.v1",\n'
printf '  "status": "%s",\n' "$STATUS"
printf '  "error": "%s",\n' "$(json_escape "$ERROR")"
printf '  "source_sha256": "%s",\n' "$(sha256sum "$SOURCE" | cut -d' ' -f1)"
printf '  "runtime_sha256": "%s",\n' "$(sha256sum compiler/runtime.soil | cut -d' ' -f1)"
printf '  "core_sha256": "%s",\n' "$(sha256sum compiler/core.soil | cut -d' ' -f1)"
printf '  "stage3_sha256": "%s",\n' "$(sha256sum "$STAGE3_WASM" | cut -d' ' -f1)"
[ -f "$STAGE4_WASM" ] && printf '  "stage4_sha256": "%s",\n' "$(sha256sum "$STAGE4_WASM" | cut -d' ' -f1)" || printf '  "stage4_sha256": "",\n'
[ -f "$STAGE5_WASM" ] && printf '  "stage5_sha256": "%s",\n' "$(sha256sum "$STAGE5_WASM" | cut -d' ' -f1)" || printf '  "stage5_sha256": "",\n'
printf '  "stage3_receipt": "%s"\n' "$(json_escape "$(cat "$STAGE3_JSON")")"
printf '}\n'
case "$STATUS" in
  fixed-point|stage4-converged) exit 0 ;;
  *) exit 1 ;;
esac
