#!/usr/bin/env bash
# Build and install two independently packaged Spores with Tend.
#
# This is the bootstrap compiler path: Tend lowers Soil source to
# build/module.wat with compiler/component-wat. The host wrapper then runs
# wasm-tools component embed/new. The output is a real component, not a claim
# that the bootstrap emitter is the full Spore image builder.
#
#   SOIL_WASM=/path/to/soil-wasm.wasm LOAM=/path/to/loam \
#     scripts/test-tend-library.sh
set -euo pipefail

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
WASM=${SOIL_WASM:-"$ROOT/../soil-rust/target/wasm32-wasip2/release/soil-wasm.wasm"}
LOAM=${LOAM:-loam}
TEND=${TEND:-}
WASM_TOOLS=${WASM_TOOLS:-wasm-tools}

for command in "$WASM_TOOLS" "$LOAM"; do
  command -v "$command" >/dev/null 2>&1 || {
    echo "test-tend-library: missing $command" >&2
    exit 2
  }
done
if [ -z "$TEND" ]; then
  command -v wasmtime >/dev/null 2>&1 || {
    echo "test-tend-library: missing wasmtime" >&2
    exit 2
  }
  [ -f "$WASM" ] || { echo "test-tend-library: missing $WASM; set SOIL_WASM" >&2; exit 2; }
fi

TMP=$(mktemp -d "${TMPDIR:-/tmp}/tend-library.XXXXXX")
if [ "${TEND_LIBRARY_KEEP:-0}" = "1" ]; then
  trap - EXIT HUP INT TERM
  echo "tend-library: keeping $TMP" >&2
else
  trap 'rm -rf "$TMP"' EXIT HUP INT TERM
fi

run_tend_build() {
  local dir=$1
  if [ -n "$TEND" ]; then
    (cd "$dir" && "$TEND" build)
    return
  fi
  (
    cd "$dir"
    TEND_MANIFEST="$dir/tend.soil" wasmtime run --dir . --dir "$ROOT" "$WASM" \
      --prelude "$ROOT/core/prelude.soil" --call main \
      "$ROOT/std/bindings/wasi-io.generated.soil" \
      "$ROOT/std/bindings/wasi-cli.generated.soil" \
      "$ROOT/std/wasi/stdio.soil" "$ROOT/std/wasi/fs.soil" \
      "$ROOT/compiler/core.soil" \
      "$ROOT/tools/tend/manifest.soil" "$ROOT/tools/tend/dispatch.soil" \
      "$ROOT/std/bindings/soil-digest.soil" \
      "$ROOT/tools/tend/digest.soil" "$ROOT/tools/tend/lock.soil" \
      "$ROOT/tools/tend/run.soil" \
      "$ROOT/tools/tend/init.soil" "$ROOT/tools/tend/build.soil" \
      "$ROOT/tools/tend/preview.soil" "$ROOT/tools/tend/main.soil" \
      --arg build
  )
}

componentize() {
  local package=$1
  local world=$2
  if [ ! -f "$package/module.wasm" ]; then
    "$WASM_TOOLS" component embed "$package/wit" --world "$world" \
      "$package/build/module.wat" -o "$package/build/embed.wasm"
    "$WASM_TOOLS" component new "$package/build/embed.wasm" -o "$package/module.wasm"
  fi
  "$WASM_TOOLS" validate "$package/module.wasm"
}

# Provider A: imports native WIT and exports the application facade.
mkdir -p "$TMP/provider" "$TMP/consumer"
cp "$ROOT/tests/component-live-provider.soil" "$TMP/provider/source.soil"
cp -R "$ROOT/tests/wit/live/provider" "$TMP/provider/wit"
sed -i.bak 's/marbles:facade/fungos:facade/g' \
  "$TMP/provider/source.soil" "$TMP/provider/wit/world.wit"
printf '(tend\n  (version 1)\n  (members "source.soil"))\n' > "$TMP/provider/tend.soil"

# Consumer B: imports A's versioned facade and declares the exact package pin.
cp "$ROOT/tests/component-live-consumer.soil" "$TMP/consumer/source.soil"
cp -R "$ROOT/tests/wit/live/consumer" "$TMP/consumer/wit"
sed -i.bak 's/marbles:facade/fungos:facade/g; s/marbles:consumer/fungos:consumer/g' \
  "$TMP/consumer/source.soil" "$TMP/consumer/wit/world.wit" \
  "$TMP/consumer/wit/deps/facade/facade.wit"
printf '(tend\n  (version 1)\n  (members "source.soil"))\n' > "$TMP/consumer/tend.soil"

run_tend_build "$TMP/provider" >/dev/null
run_tend_build "$TMP/consumer" >/dev/null
componentize "$TMP/provider" provider
componentize "$TMP/consumer" consumer

cat > "$TMP/provider/spore.toml" <<'TOML'
schema = 1
[spore]
id = "fungos.facade"
name = "facade"
version = "0.1.0"
license = "MIT"
summary = "Tend-built provider"
[engine]
soil = ">=0.1"
target = "wasm32-wasip2"
[module]
path = "module.wasm"
[launch]
default = "native"
surfaces = ["native"]
[grants]
"soil:records" = "native records import"
"loam:image" = "native live-image handler import"
TOML
cat > "$TMP/consumer/spore.toml" <<'TOML'
schema = 1
[spore]
id = "fungos.consumer"
name = "consumer"
version = "0.1.0"
license = "MIT"
summary = "Tend-built consumer"
[engine]
soil = ">=0.1"
target = "wasm32-wasip2"
[module]
path = "module.wasm"
[launch]
default = "native"
surfaces = ["native"]
[grants]
"fungos:facade" = "call the pinned provider"
[deps]
"fungos.facade" = "0.1.0"
TOML

find "$TMP/provider" "$TMP/consumer" -name '*.bak' -delete
"$LOAM" plugin pack "$TMP/provider" >/dev/null
"$LOAM" plugin pack "$TMP/consumer" >/dev/null

ROOTDIR="$TMP/root"
mkdir -p "$ROOTDIR" "$TMP/cache"
"$LOAM" install "$TMP/provider" --root "$ROOTDIR" --provider-root "$ROOTDIR" \
  --compose-cache "$TMP/cache" --allow-unsigned-dev >/dev/null
"$LOAM" install "$TMP/consumer" --root "$ROOTDIR" --provider-root "$ROOTDIR" \
  --compose-cache "$TMP/cache" --allow-unsigned-dev >/dev/null

"$LOAM" plugin list --root "$ROOTDIR" --json --allow-unsigned-dev |
  grep -q '"provider_id": "fungos.facade"'
"$LOAM" status --root "$ROOTDIR" --json |
  grep -q '"id": "fungos.facade"'
"$LOAM" status --root "$ROOTDIR" --json |
  grep -q '"id": "fungos.consumer"'

"$LOAM" plugin compose "$TMP/consumer/module.wasm" "$TMP/provider/module.wasm" \
  fungos:facade/facets@0.1.0 "$TMP/runtime.wasm" >/dev/null
"$WASM_TOOLS" validate "$TMP/runtime.wasm"

printf 'tend-library: ok (bootstrap compiler; Tend build -> wasm-tools -> loam plugin pack -> loam install/status/link)\n'
