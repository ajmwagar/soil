#!/bin/sh
# Differential seed-vs-C3 lowering for arithmetic, bit, and signed operators.
set -eu
cd "$(dirname "$0")/.."
OUT=${TMPDIR:-/tmp}/operator-lowering
SOURCE="$(cat tests/operators.soil)"
./scripts/soil-run.sh core/prelude.soil "$SOURCE" \
  compiler/core.soil compiler/main.soil > "$OUT-seed.txt"
python3 scripts/bytes-to-wasm.py "$OUT-seed.txt" "$OUT-seed.wasm"
wasm-tools validate "$OUT-seed.wasm"
rm -f "$OUT-stage3.json" "$OUT-stage3.wasm" "${TMPDIR:-/tmp}/soil-stage3-receipt.wasm"
SOIL_WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"} \
  ./scripts/selfhost-stage3-receipt.sh > "$OUT-stage3.json"
jq -e '.status == "ok"' "$OUT-stage3.json" >/dev/null
test -s "${TMPDIR:-/tmp}/soil-stage3-receipt.wasm"
cp "${TMPDIR:-/tmp}/soil-stage3-receipt.wasm" "$OUT-stage3.wasm"
node --stack-size=65500 scripts/run-emitted.js "$OUT-stage3.wasm" tests/operators.soil "$OUT-c3.wasm" >/dev/null 2>"$OUT-c3.err"
wasm-tools validate "$OUT-c3.wasm"
seed=$(sha256sum "$OUT-seed.wasm" | cut -d' ' -f1)
c3=$(sha256sum "$OUT-c3.wasm" | cut -d' ' -f1)
test "$seed" = "$c3" || { echo "FAIL operator lowering: seed=$seed c3=$c3" >&2; exit 1; }
echo "operator lowering: ok ($seed)"
