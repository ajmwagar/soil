#!/usr/bin/env bash
# Run host-free artifact/composition/conversation + Hysteresis policy tests.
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
  echo "test-artifact-conversation: soil-lang not found (set SOIL_LANG)" >&2
  exit 2
fi
failed=0
for test_file in lib/tests/hysteresis.soil tests/hysteresis.soil tests/artifact_composition.soil tests/conversation.soil; do
  [ -f "$test_file" ] || continue
  names=$(sed -n 's/^(defun[[:space:]][[:space:]]*\(test\/[A-Za-z0-9_-]*\).*/\1/p' "$test_file")
  for name in $names; do
    tmp=$(mktemp "${TMPDIR:-/tmp}/hyst-policy-test.XXXXXX.soil")
    printf '(println (%s))\n' "$name" > "$tmp"
    result=$("$soil_lang" --prelude core/prelude.soil \
      lib/hysteresis.soil lib/artifact.soil lib/composition.soil lib/conversation.soil \
      "$test_file" "$tmp" 2>&1) || {
      echo "ERR  $test_file::$name"; echo "$result" | head -8; failed=$((failed + 1)); rm -f "$tmp"; continue;
    }
    rm -f "$tmp"
    case "$result" in
      "true"|"t"|"#t"|"1") echo "PASS $test_file::$name" ;;
      *) echo "FAIL $test_file::$name: $result"; failed=$((failed + 1)) ;;
    esac
  done
done
if [ "$failed" -eq 0 ]; then echo "ARTIFACT-CONVERSATION-TESTS-OK"; fi
exit "$failed"
