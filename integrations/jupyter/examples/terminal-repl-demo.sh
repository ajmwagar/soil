#!/bin/sh
# Executable terminal-REPL demo for the shared Soil result contract.
# Set SOIL_CANONICAL_ROOT and SOIL_WASM, or use the canonical defaults.
set -eu
ROOT=${SOIL_CANONICAL_ROOT:-"$HOME/work/jupyter-soil-501257e2"}
WASM=${SOIL_WASM:-"$HOME/src/soil-rust-pilot/target/wasm32-wasip2/release/soil-wasm.wasm"}
WASMTIME=${SOIL_WASMTIME:-wasmtime}
if [ ! -f "$WASM" ]; then
  echo "terminal-repl-demo: missing soil-wasm.wasm; set SOIL_WASM" >&2
  exit 2
fi
cd "$ROOT"
printf '%s\n' \
  '(+ 1 2)' \
  '(presentation/json-result (list (list :answer 42)) "{\"answer\":42}" (presentation/inspect-ref "repl" 1 "inspect:1:0"))' \
  '(presentation/table-result (quote table) "name value alpha 1" (list "name" "value") (list (list "alpha" "1")) (presentation/inspect-ref "repl" 1 "inspect:1:0"))' \
  '(presentation/svg-result (quote svg) "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"80\" height=\"20\"><text x=\"2\" y=\"15\">Soil</text></svg>" (presentation/inspect-ref "repl" 1 "inspect:1:0"))' \
  '(presentation/artifact-result (quote audio-artifact) "artifacts/soil-jupyter-kernel-1209/sine-440.wav" "2e944cf4c4c0279b7b11d6224811b979be5700e759ddec04496d3f981c3c3d3f" "audio/wav" 684 (presentation/inspect-ref "vfs:agora-one" 1 "artifacts/soil-jupyter-kernel-1209/sine-440.wav"))' \
  '(missing-function 1)' \
  '(+ 5 6)' \
  ':quit' |
  "$WASMTIME" run --dir . "$WASM" --prelude core/prelude.soil --call main \
    std/bindings/wasi-io.generated.soil \
    std/bindings/wasi-cli.generated.soil \
    std/wasi/stdio.soil \
    core/repl.soil tools/devex/presentation.soil tools/devex/audio.soil tools/repl/main.soil 2>&1
