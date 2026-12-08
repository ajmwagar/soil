#!/bin/sh
# Actual jupyter_client test for the Soil kernel adapter.
#
# Requires a built soil-wasm.wasm and wasmtime. The normal installed toolchain
# can set SOIL_WASMTIME and SOIL_WASM instead of building from a source tree.
set -eu
cd "$(dirname "$0")/.."

WASMTIME=${SOIL_WASMTIME:-wasmtime}
WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"}
if ! command -v "$WASMTIME" >/dev/null 2>&1; then
  echo "test-jupyter: wasmtime not found; set SOIL_WASMTIME" >&2
  exit 2
fi
if [ ! -f "$WASM" ]; then
  echo "test-jupyter: missing soil-wasm.wasm; set SOIL_WASM" >&2
  exit 2
fi

ROOT=$PWD
TMP=$(mktemp -d "${TMPDIR:-/tmp}/soil-jupyter.XXXXXX")
trap 'rm -rf "$TMP"' EXIT HUP INT TERM

cat > "$TMP/soil-repl" <<SOILREPL
#!/bin/sh
cd "$ROOT"
exec "$WASMTIME" run --dir . "$WASM" \\
  --prelude core/prelude.soil --call main \\
  std/bindings/wasi-io.generated.soil \\
  std/bindings/wasi-cli.generated.soil \\
  core/repl.soil tools/repl/main.soil
SOILREPL
chmod +x "$TMP/soil-repl"

SOIL_JUPYTER_REPL="$TMP/soil-repl" \
  "${PYTHON:-python3}" -m unittest discover -s integrations/jupyter/tests -v
