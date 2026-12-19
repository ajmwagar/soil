#!/bin/sh
# SPDX-License-Identifier: MIT OR Apache-2.0
# Clean-prefix smoke for `tend run` + `tend repl` on one Loam live image.
#
#   scripts/smoke-tend-preview.sh [KIT]
#
# KIT is the directory printed by the Soil installer (the one containing bin/).
# Requires only POSIX sh and curl. SMOKE_PORT selects the loopback preview port.
set -eu

if [ "${1:-}" != "" ]; then
  KIT=$1
elif [ -n "${SOIL_KIT:-}" ]; then
  KIT=$SOIL_KIT
else
  TEND=$(command -v tend || true)
  [ -n "$TEND" ] || { echo "usage: smoke-tend-preview.sh [KIT]" >&2; exit 2; }
  KIT=$(CDPATH= cd -- "$(dirname -- "$TEND")/.." && pwd)
fi
[ -x "$KIT/bin/tend" ] || { echo "smoke: missing $KIT/bin/tend" >&2; exit 2; }
command -v curl >/dev/null || { echo "smoke: missing curl" >&2; exit 2; }
PORT=${SMOKE_PORT:-8799}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/tend-preview-smoke.XXXXXX")
PID=
cleanup() {
  if [ -n "$PID" ]; then
    kill "$PID" 2>/dev/null || true
    wait "$PID" 2>/dev/null || true
  fi
  rm -rf "$TMP"
}
trap cleanup EXIT HUP INT TERM

PATH="$KIT/bin:$PATH"
(cd "$TMP" && tend init spore hello) >/dev/null
APP="$TMP/hello"
(
  cd "$APP"
  PATH="$KIT/bin:$PATH" tend run --port "$PORT" >run.log 2>&1
) &
PID=$!
n=0
while [ ! -f "$APP/.tend/run/url" ] && [ "$n" -lt 150 ]; do
  sleep 0.1
  n=$((n + 1))
done
if [ ! -f "$APP/.tend/run/url" ]; then
  cat "$APP/run.log" 2>/dev/null || true
  cat "$APP/.tend/run/loamd.log" 2>/dev/null || true
  echo "smoke: preview did not start" >&2
  exit 1
fi
URL=$(cat "$APP/.tend/run/url")
BASE=${URL%%/\?*}
curl -fsS --max-time 5 "$URL" | grep -Fq 'Soil editable preview'

post() {
  curl -fsS --max-time 5 -X POST "$BASE/api/image/eval" \
    -H 'content-type: application/json' -d "$1"
}
expect() {
  printf '%s' "$1" | grep -Fq "$2" || {
    echo "smoke: expected $2 in $1" >&2
    exit 1
  }
}

expect "$(post '{"id":"preview","source":"(tend-preview/status)"}')" '\"state\":0'
expect "$(post '{"id":"preview","source":"(tend-preview/action \"inc\")"}')" '\"state\":1'
expect "$(post '{"id":"preview","source":"(tend-preview/status)"}')" '\"state\":1'
expect "$(post '{"id":"preview","source":"(defun tend-app/title () \"Smoke title\")"}')" '"ok":true'
expect "$(post '{"id":"preview","source":"(tend-preview/status)"}')" '\"title\":\"Smoke title\"'
expect "$(post '{"id":"preview","source":"(tend-preview/status)"}')" '\"state\":1'
expect "$(post '{"id":"preview","source":"(defun tend-app/title () \"Soil counter\")"}')" '"ok":true'
expect "$(post '{"id":"preview","source":"(tend-preview/status)"}')" '\"title\":\"Soil counter\"'
expect "$(post '{"id":"preview","source":"(tend-preview/status)"}')" '\"state\":1'

REPL=$(cd "$APP" && printf '%s\n' \
  '(tend-preview/action "inc")' \
  '(tend-preview/status)' | PATH="$KIT/bin:$PATH" tend repl)
expect "$REPL" '\"state\":2'
expect "$REPL" '\"title\":\"Soil counter\"'
[ "$(cat "$APP/.tend/run/url")" = "$URL" ] || { echo "smoke: preview URL changed" >&2; exit 1; }

printf 'tend preview smoke ok: %s (state 2, title edit/rollback, same image)\n' "$URL"
