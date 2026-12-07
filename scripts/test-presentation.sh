#!/bin/sh
# Headless presentation tests: pure descriptor, real REPL output, host validation.
set -eu
cd "$(dirname "$0")/.."
WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"}
if [ ! -f "$WASM" ]; then
  echo "test-presentation: missing soil-wasm.wasm; set SOIL_WASM" >&2
  exit 2
fi
TMP=$(mktemp -d "${TMPDIR:-/tmp}/soil-presentation.XXXXXX")
trap 'rm -rf "$TMP"' EXIT HUP INT TERM

for name in $(sed -n 's/^(defun \(test\/[^ ]*\).*/\1/p' tests/presentation.soil); do
  wasmtime run --dir . "$WASM" --prelude core/prelude.soil --call "$name" \
    tools/devex/presentation.soil tests/presentation.soil
done

SHA=$(shasum -a 256 site/og.png | cut -d' ' -f1)
BYTES=$(wc -c < site/og.png | tr -d ' ')
SOURCE="(presentation/image-result 'image \"$SHA\" \"image/png\" $BYTES 1200 630 \"Soil OG\" (presentation/inspect-ref \"repl\" 1 \"inspect:1:0\"))"
printf '%s\n:quit\n' "$SOURCE" |
  wasmtime run --dir . "$WASM" --prelude core/prelude.soil --call main \
    std/bindings/wasi-io.generated.soil std/bindings/wasi-cli.generated.soil \
    std/wasi/stdio.soil core/repl.soil tools/devex/presentation.soil tools/repl/main.soil \
    > "$TMP/repl.out" 2> "$TMP/repl.err"

grep -F '((:type repl-result)' "$TMP/repl.out" >/dev/null
grep -F "(:value image)" "$TMP/repl.out" >/dev/null
grep -F '(:kind image)' "$TMP/repl.out" >/dev/null
grep -F '(:generation 1)' "$TMP/repl.out" >/dev/null
python3 tools/devex/kitty_present.py --descriptor "$TMP/repl.out" \
  --asset site/og.png --current-generation 1 --validate-only
if python3 tools/devex/kitty_present.py --descriptor "$TMP/repl.out" \
  --asset site/og.png --current-generation 2 --validate-only >/dev/null 2>&1; then
  echo "test-presentation: stale generation was accepted" >&2
  exit 1
fi
./scripts/test-presentation-neovim.sh
echo "presentation: ok"
