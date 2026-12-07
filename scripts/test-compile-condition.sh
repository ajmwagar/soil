#!/bin/sh
# Actual compiler failure -> native condition result. No compiler change.
set -eu
cd "$(dirname "$0")/.."
TMP=$(mktemp -d "${TMPDIR:-/tmp}/soil-compile-condition.XXXXXX")
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
python3 tools/devex/compile_condition.py \
  --source tests/call-arity-bad.soil \
  --source-id tests/call-arity-bad.soil \
  --output "$TMP/condition.sexp" 2> "$TMP/meta.json"
grep -F '(:kind compile-error)' "$TMP/condition.sexp" >/dev/null
grep -F 'call arity: callee expects 2 args, got 1' "$TMP/condition.sexp" >/dev/null
grep -F '(:name abort)' "$TMP/condition.sexp" >/dev/null
grep -F '(:name retry)' "$TMP/condition.sexp" >/dev/null
grep -F '(:type repl-result)' "$TMP/condition.sexp" >/dev/null
cat "$TMP/meta.json"
echo "compile condition: ok (actual compiler stderr -> native condition)"
