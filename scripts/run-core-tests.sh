#!/usr/bin/env bash
# Run the host-free Soil tests with the new Wasmtime runner.
#
# Usage:
#   SOIL_WASM=/path/to/soil-wasm.wasm scripts/run-core-tests.sh
#
# Each test gets its own process, matching the old Python harness isolation.
set -u

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

WASM=${SOIL_WASM:-"$ROOT/../soil-rust/target/wasm32-wasip2/release/soil-wasm.wasm"}
if [ ! -f "$WASM" ]; then
  echo "run-core-tests: missing soil-wasm.wasm; set SOIL_WASM" >&2
  exit 2
fi

CORE=(
  core/prelude.soil
  core/cli.soil
  core/date.soil
  core/doc.soil
  core/highlight.soil
  core/json.soil
  core/ui.soil
  core/url.soil
  core/repl.soil
  core/repl-session.soil
  core/image.soil
)
STD=(
  std/wasi/time.soil
  std/soil/records.soil
  std/wasi/perf.soil
  std/soil/events.soil
  std/soil/diagnostics.soil
  std/loam/edit.soil
  std/inference/ooda.soil
  std/inference/ooda-provider.soil
  std/inference/ooda-stream.soil
)
FIXTURES=(
  boot/boot.soil
  examples/legacy/frigate_automation.soil
  examples/home/home.soil
  examples/home/ui.soil
  examples/home/dashboard.soil
  examples/hue/hue.soil
  examples/hue/hue_cli.soil
  examples/playback/playback.soil
  examples/playback/playback_cli.soil
  examples/vitals/vitals.soil
)
TESTS=(
  tests/loam/boot.soil tests/loam/cli.soil tests/loam/date.soil
  tests/loam/defconst.soil tests/loam/doc.soil tests/loam/events.soil
  tests/loam/onboarding.soil
  tests/loam/frigate.soil tests/loam/home.soil tests/loam/hue.soil
  tests/loam/json.soil tests/loam/macros.soil tests/loam/playback.soil
  tests/loam/prelude.soil tests/loam/tco.soil tests/loam/ui.soil
  tests/loam/url.soil
  tests/tend.soil
  tests/witgen.soil
  tests/lsp.soil
  tests/repl.soil
  tests/repl-session.soil
  tests/package.soil
  tests/package-resolution.soil
  tests/image.soil
  tests/selfhost.soil
  tests/edit.soil
  tests/safe-eval.soil
  tests/edit-lsp.soil
  tests/inference/ooda.soil
  tests/inference/provider.soil
  tests/inference/stream.soil
  tests/vitals.soil
  tests/diagnostics.soil
  tests/presentation.soil
  tests/hysteresis.soil
  tests/canvas-appearance.soil
)

base_files() {
  local f
  for f in "${CORE[@]}" "${STD[@]}"; do printf '%s\n' "$f"; done
  for f in std/bindings/*.soil; do printf '%s\n' "$f"; done
  for f in "${FIXTURES[@]}"; do printf '%s\n' "$f"; done
}

test_files() {
  local test_file=$1
  base_files
  case "$test_file" in
    tests/tend.soil) for f in tools/tend/*.soil; do printf '%s\n' "$f"; done ;;
    tests/loam/onboarding.soil) printf '%s\n' site/docs.soil ;;
    tests/lsp.soil) for f in tools/lsp/*.soil; do printf '%s\n' "$f"; done ;;
    tests/selfhost.soil) printf '%s\n' compiler/core.soil ;;
    tests/witgen.soil) printf '%s\n' tools/witgen/main.soil ;;
    tests/edit-lsp.soil)
      printf '%s\n' tools/lsp/protocol.soil tools/lsp/document.soil tools/lsp/workspace.soil tools/lsp/analyze.soil
      printf '%s\n' std/loam/edit-lsp.soil
      ;;
    tests/presentation.soil) printf '%s\n' tools/devex/presentation.soil ;;
    # The library under test, not just the test file: without this the tests
    # run against an image with no `hysteresis/*` definitions and every one of
    # them fails on an unbound form.
    tests/hysteresis.soil) printf '%s\n' lib/hysteresis.soil ;;
    tests/canvas-appearance.soil) printf '%s\n' tools/canvas/appearance.soil ;;
  esac
  printf '%s\n' "$test_file"
}

passed=0
failed=0
skipped=0
for test_file in "${TESTS[@]}"; do
  if [ ! -f "$test_file" ]; then
    echo "SKIP $test_file: missing"
    skipped=$((skipped + 1))
    continue
  fi
  names=$(sed -n 's/^(defun[[:space:]][[:space:]]*\(test\/[^[:space:]()]*\).*/\1/p' "$test_file")
  if [ -z "$names" ]; then
    echo "SKIP $test_file: no test/... defun"
    skipped=$((skipped + 1))
    continue
  fi
  files=()
  while IFS= read -r f; do files+=("$f"); done < <(test_files "$test_file")
  for name in $names; do
    out=$(SOIL_TEST="$name" wasmtime run --dir . --env SOIL_TEST "$WASM" \
      --prelude core/prelude.soil --call main \
      "${files[@]}" tools/test/run-one.soil 2>/tmp/soil-test.err)
    status=$?
    output=$(printf '%s' "$out" | tr -d '\r')
    if [ "$status" -ne 0 ]; then
      echo "ERR  $test_file::$name"
      sed -n '1,8p' /tmp/soil-test.err
      failed=$((failed + 1))
    elif [ -z "$output" ] || [ "$output" = "false" ] || [ "$output" = "nil" ]; then
      echo "FAIL $test_file::$name: ${output:-<nil>}"
      failed=$((failed + 1))
    else
      passed=$((passed + 1))
    fi
  done
done

printf '\n%d passed, %d failed, %d skipped\n' "$passed" "$failed" "$skipped"

# The Spore build path is a shell gate, not a Soil test: it needs wasm-tools to
# componentize. Skipped (not failed) when the tool is absent.
if command -v wasm-tools >/dev/null 2>&1; then
  if ! SOIL_WASM="$WASM" "$ROOT/scripts/test-tend-build.sh"; then
    failed=$((failed + 1))
  fi
else
  echo "SKIP test-tend-build: wasm-tools not installed"
  skipped=$((skipped + 1))
fi

if command -v wasm-tools >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then
  if ! "$ROOT/scripts/test-wit-discovery.sh"; then
    failed=$((failed + 1))
  fi
else
  echo "SKIP test-wit-discovery: wasm-tools or python3 not installed"
  skipped=$((skipped + 1))
fi

if command -v wasm-tools >/dev/null 2>&1 && command -v loam >/dev/null 2>&1; then
  if ! SOIL_WASM="$WASM" "$ROOT/scripts/test-tend-library.sh"; then
    failed=$((failed + 1))
  fi
else
  echo "SKIP test-tend-library: wasm-tools or loam not installed"
  skipped=$((skipped + 1))
fi

if command -v python3 >/dev/null 2>&1; then
  if ! SOIL_WASM="$WASM" "$ROOT/scripts/test-tend-cas.sh"; then
    failed=$((failed + 1))
  fi
else
  echo "SKIP test-tend-cas: python3 not installed"
  skipped=$((skipped + 1))
fi

if command -v gitmycd >/dev/null 2>&1 && command -v fungos-vfs >/dev/null 2>&1; then
  if ! "$ROOT/scripts/test-tend-vfs-slice.sh"; then
    failed=$((failed + 1))
  fi
else
  echo "SKIP test-tend-vfs-slice: gitmycd or fungos-vfs not installed"
  skipped=$((skipped + 1))
fi

[ "$failed" -eq 0 ]
