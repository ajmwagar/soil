#!/bin/sh
# Build the Soil provider/consumer pair used by Loam's native live image.
#
# This proves the Soil side: the provider imports the existing soil:records
# host and the generic loam:image/handler seam, and still exports the unchanged
# marbles facade. Loam's own test proves the live Store and safe-point patch.
set -eu
cd "$(dirname "$0")/.."

WASM_TOOLS=${WASM_TOOLS:-wasm-tools}
LOAM=${LOAM:-loam}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/soil-live.XXXXXX")
trap 'rm -rf "$TMP"' EXIT

build() {
  src=$1
  wit=$2
  world=$3
  out=$4
  SOURCE=$(cat "$src")
  ./scripts/soil-run.sh core/prelude.soil "$SOURCE" \
    compiler/core.soil compiler/component-main.soil > "$out.wat"
  "$WASM_TOOLS" component embed "$wit" --world "$world" "$out.wat" \
    -o "$out.embed.wasm"
  "$WASM_TOOLS" component new "$out.embed.wasm" -o "$out.wasm"
  "$WASM_TOOLS" validate "$out.wasm"
}

build tests/component-live-provider.soil tests/wit/live/provider provider "$TMP/provider"
build tests/component-live-consumer.soil tests/wit/live/consumer consumer "$TMP/consumer"

"$WASM_TOOLS" component wit "$TMP/provider.wasm" > "$TMP/provider.wit"
"$WASM_TOOLS" component wit "$TMP/consumer.wasm" > "$TMP/consumer.wit"
grep -F 'import soil:records/records@0.1.0;' "$TMP/provider.wit" >/dev/null
grep -F 'import loam:image/handler@0.1.0;' "$TMP/provider.wit" >/dev/null
grep -F 'export marbles:facade/facets@0.1.0;' "$TMP/provider.wit" >/dev/null
grep -F 'export probe: func() -> u32;' "$TMP/consumer.wit" >/dev/null

"$LOAM" plugin compose "$TMP/consumer.wasm" "$TMP/provider.wasm" \
  marbles:facade/facets@0.1.0 "$TMP/runtime.wasm" >/dev/null
"$WASM_TOOLS" validate "$TMP/runtime.wasm"
"$WASM_TOOLS" component wit "$TMP/runtime.wasm" > "$TMP/runtime.wit"
grep -F 'import soil:records/records@0.1.0;' "$TMP/runtime.wit" >/dev/null
grep -F 'import loam:image/handler@0.1.0;' "$TMP/runtime.wit" >/dev/null
grep -F 'export probe: func() -> u32;' "$TMP/runtime.wit" >/dev/null

printf 'component-live: ok (Soil provider imports records + handler, exports facade; Loam composes probe)\n'
