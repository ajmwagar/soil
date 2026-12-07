#!/bin/sh
# Run the native DevEx protocol, inspector, observer, and condition corpus.
set -eu
cd "$(dirname "$0")/.."
WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"}
if [ ! -f "$WASM" ]; then
  WASM="$PWD/../soil-rust/target/wasm32-wasip2/release/soil-wasm.wasm"
fi
if [ ! -f "$WASM" ]; then
  echo "test-devex: missing soil-wasm.wasm; set SOIL_WASM" >&2
  exit 2
fi

FILES="tools/lsp/protocol.soil tools/lsp/document.soil tools/lsp/analyze.soil \
tools/devex/condition.soil tools/devex/inspector.soil tools/devex/protocol.soil \
tests/devex.soil"

for name in $(sed -n 's/^(defun \(test\/[^ ]*\).*/\1/p' tests/devex.soil); do
  wasmtime run --dir . "$WASM" --prelude core/prelude.soil --call "$name" $FILES
done

printf '%s\n' \
  '(request 1 diagnostics "(defun a (")' \
  '(request 2 inspect "(list 1 2)")' \
  '(request 3 nope)' |
  wasmtime run --dir . "$WASM" --prelude core/prelude.soil --call main \
    std/bindings/wasi-io.generated.soil \
    std/bindings/wasi-cli.generated.soil \
    std/wasi/stdio.soil \
    $FILES \
    tools/devex/main.soil > /tmp/devex-protocol.out

grep -F '(response 1 ok' /tmp/devex-protocol.out >/dev/null
grep -F '(response 2 ok ((:kind list)' /tmp/devex-protocol.out >/dev/null
grep -F '(:text "(list 1 2)")' /tmp/devex-protocol.out >/dev/null
grep -F '(response 3 error' /tmp/devex-protocol.out >/dev/null
echo "devex: ok"
