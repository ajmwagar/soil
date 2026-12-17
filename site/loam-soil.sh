#!/bin/sh
# Run ordered Soil source files under the Loam command registry.
#
#   site/loam-soil.sh FILE...
#
# Environment:
#   LOAM               Loam binary (default: loam)
#   SOIL_COMMAND_ROOT  Loam command root with soil/command.toml + soil/module.wasm
#   SOIL_WASM          soil-wasm component path; used to prepare a cached command
#                      root when SOIL_COMMAND_ROOT is not set
set -eu
cd "$(dirname "$0")/.."

LOAM=${LOAM:-loam}
if [ -z "${SOIL_COMMAND_ROOT:-}" ]; then
  [ -n "${SOIL_WASM:-}" ] || {
    echo "set SOIL_COMMAND_ROOT or SOIL_WASM for the Loam soil command" >&2
    exit 1
  }
  if command -v sha256sum >/dev/null 2>&1; then
    hash=$(sha256sum "$SOIL_WASM" | awk '{print $1}')
  else
    hash=$(shasum -a 256 "$SOIL_WASM" | awk '{print $1}')
  fi
  SOIL_COMMAND_ROOT="${TMPDIR:-/tmp}/soil-loam-$hash"
  mkdir -p "$SOIL_COMMAND_ROOT/soil"
  if [ ! -f "$SOIL_COMMAND_ROOT/soil/module.wasm" ] || ! cmp -s "$SOIL_WASM" "$SOIL_COMMAND_ROOT/soil/module.wasm"; then
    cp "$SOIL_WASM" "$SOIL_COMMAND_ROOT/soil/module.wasm.tmp"
    mv "$SOIL_COMMAND_ROOT/soil/module.wasm.tmp" "$SOIL_COMMAND_ROOT/soil/module.wasm"
  fi
  cp site/soil-command.toml "$SOIL_COMMAND_ROOT/soil/command.toml"
fi

{
  for file in "$@"; do
    printf '\n'
    cat "$file"
  done
  printf '\n'
} | "$LOAM" run --root "$SOIL_COMMAND_ROOT" --stream soil --stdin --no-prelude --call main
