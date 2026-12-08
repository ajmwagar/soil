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

FILES="core/repl.soil tools/devex/audio.soil tools/lsp/protocol.soil tools/lsp/document.soil tools/lsp/analyze.soil \
tools/devex/presentation.soil tools/devex/condition.soil \
tools/devex/inspector.soil tools/devex/protocol.soil tests/devex.soil"

for name in $(sed -n 's/^(defun \(test\/[^ ]*\).*/\1/p' tests/devex.soil); do
  wasmtime run --dir . "$WASM" --prelude core/prelude.soil --call "$name" $FILES
done

printf '%s\n' \
  '(request 1 diagnostics "(defun a (")' \
  '(request 2 inspect "(list 1 2)")' \
  '(request 3 nope)' \
  '(request 4 execute "(+ 20 22)")' \
  '(request 5 execute "nil")' \
  '(request 6 execute "(missing)")' \
  '(request 7 execute "(defun wire (x) ; comment\n  (+ x 1))\n(wire 41)")' |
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
grep -F '(response 4 ok' /tmp/devex-protocol.out >/dev/null
grep -F '(:text "42")' /tmp/devex-protocol.out >/dev/null
grep -F '(response 5 ok' /tmp/devex-protocol.out >/dev/null
grep -F '(:text "nil")' /tmp/devex-protocol.out >/dev/null
grep -F '(response 6 error' /tmp/devex-protocol.out >/dev/null
grep -F '(:kind load-error)' /tmp/devex-protocol.out >/dev/null
grep -F '(response 7 ok' /tmp/devex-protocol.out >/dev/null
grep -F '(:text "42")' /tmp/devex-protocol.out >/dev/null
echo "devex: ok"
