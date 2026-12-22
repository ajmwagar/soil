#!/usr/bin/env bash
# Run host-free Hysteresis policy tests with the installed Soil runtime.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
soil_lang="${SOIL_LANG:-}"
if [ -z "$soil_lang" ]; then
  for candidate in "$HOME/.local/share/soil/bin/soil-lang" "$HOME/.local/share/theseus/bin/soil-lang"; do
    if [ -x "$candidate" ]; then soil_lang="$candidate"; break; fi
  done
fi
if [ -z "$soil_lang" ] || [ ! -x "$soil_lang" ]; then
  echo "test-hysteresis: soil-lang not found (set SOIL_LANG)" >&2
  exit 2
fi
names=$(sed -n 's/^(defun[[:space:]][[:space:]]*\(test\/hysteresis-[^[:space:]()]*\).*/\1/p' tests/hysteresis.soil)
failed=0
for name in $names; do
  tmp=$(mktemp "${TMPDIR:-/tmp}/hysteresis-test.XXXXXX.soil")
  printf '(println (%s))\n' "$name" > "$tmp"
  result=$("$soil_lang" --prelude core/prelude.soil lib/hysteresis.soil tests/hysteresis.soil "$tmp" 2>&1) || {
    echo "ERR  $name"; echo "$result" | head -6; failed=$((failed + 1)); rm -f "$tmp"; continue;
  }
  rm -f "$tmp"
  case "$result" in
    "true"|"t"|"#t"|"1") echo "PASS $name" ;;
    *) echo "FAIL $name: $result"; failed=$((failed + 1)) ;;
  esac
done
if [ "$failed" -eq 0 ]; then echo "HYSTERESIS-TESTS-OK"; fi
exit "$failed"
