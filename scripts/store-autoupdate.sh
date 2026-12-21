#!/bin/sh
# Apply signed Spore Store updates that do not need a person.
#
# Live and restart updates are installed from the local signed store index.
# Consent, system and hold classes are left for a human; policy stays with the
# store planner (`soil-store plan`), never with this loop.
set -eu

HOME=${HOME:?HOME is required}
PATH="${PATH:-/usr/bin:/bin}:/opt/homebrew/bin:/usr/local/bin"
BIN=${FUNGOS_BIN:-$HOME/.local/share/fungos/bin}
ROOT=${FUNGOS_SPORES_ROOT:-$HOME/.local/share/fungos/spores}
INDEX=${FUNGOS_STORE_INDEX:-$HOME/.local/share/fungos/store/index.json}
PACKAGES=${FUNGOS_STORE_PACKAGES:-$HOME/.local/share/fungos/store/packages}
ORIGIN=${FUNGOS_STORE_ORIGIN:-http://127.0.0.1:8800}
LOG=${FUNGOS_STORE_UPDATE_LOG:-$HOME/.local/share/fungos/store/autoupdate.log}
LOCK=${TMPDIR:-/tmp}/fungos-store-autoupdate.$(id -u).lock

mkdir -p "$(dirname "$LOG")"
if [ -f "$LOG" ] && [ "$(wc -c < "$LOG" | tr -d ' ')" -gt 1048576 ]; then
  tail -n 2000 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
fi

if ! mkdir "$LOCK" 2>/dev/null; then
  # A crashed job must not wedge the schedule forever.
  if [ -n "$(find "$LOCK" -type d -mmin +15 2>/dev/null)" ]; then
    rmdir "$LOCK" 2>/dev/null || true
    mkdir "$LOCK" 2>/dev/null || exit 0
  else
    exit 0
  fi
fi
trap 'rmdir "$LOCK" 2>/dev/null || true' EXIT HUP INT TERM

plan=$("$BIN/soil-store" plan --index "$INDEX" --spores-root "$ROOT" --json 2>/dev/null) || {
  printf '%s store-autoupdate: soil-store plan failed\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$LOG"
  exit 0
}

printf '%s\n' "$plan" | jq -r '.updates[] | select(.class == "live" or .class == "restart") | [.id, .class, .from, .to] | @tsv' |
while IFS=$(printf '\t') read -r id class from to; do
  [ -n "$id" ] || continue
  printf '%s store-autoupdate: installing %s %s %s -> %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$id" "$class" "$from" "$to" >> "$LOG"
  if "$BIN/soil" install --id "$id" --json \
      --spores-root "$ROOT" --index "$INDEX" --packages "$PACKAGES" --origin "$ORIGIN" \
      >> "$LOG" 2>&1; then
    printf '%s store-autoupdate: installed %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$id" >> "$LOG"
    if [ "$id" = "dev.fungos.store" ] && command -v launchctl >/dev/null 2>&1; then
      launchctl kickstart -k "gui/$(id -u)/dev.fungos.soil-store" >/dev/null 2>&1 || true
    fi
  else
    printf '%s store-autoupdate: failed %s (will retry on next run)\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$id" >> "$LOG"
  fi
done
