#!/bin/sh
# Soil Framework Alpha live-image slice.
#
# Builds the same task provider plus the Loam safe-point handler, composes a
# probe consumer, starts a native live image on an isolated records/VFS context,
# proves authorized patch/clear with same-PID state preservation, then proves
# durable restart and rollback. No production daemon, no shared book.
#
# Set LOAMD to a binary containing merged mycelium-linux/loam#239. The
# 2026-11-27 system loamd predates the host-capability plan and refuses these
# imports; use LOAMD=.../target/debug/loamd from the merged Loam checkout.
set -eu
cd "$(dirname "$0")/.."

WASM_TOOLS=${WASM_TOOLS:-wasm-tools}
LOAM=${LOAM:-loam}
LOAMD=${LOAMD:-loamd}
SQLITE=${SQLITE:-sqlite3}
SOIL_WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/marbles-alpha-live.XXXXXX")
SOCK="$TMP/loamd.sock"
DAEMON_PID=

cleanup() {
  if [ -n "$DAEMON_PID" ]; then kill "$DAEMON_PID" 2>/dev/null || true; fi
  rm -rf "$TMP"
}
trap cleanup EXIT
[ -f "$SOIL_WASM" ] || { echo "missing soil-wasm: $SOIL_WASM" >&2; exit 2; }
printf 'bootstrap runtime sha256: %s\n' "$(shasum -a 256 "$SOIL_WASM" | awk '{print $1}')"

build() {
  src=$1; wit=$2; world=$3; out=$4
  SOURCE=$(cat "$src")
  SOIL_WASM="$SOIL_WASM" ./scripts/soil-run.sh core/prelude.soil "$SOURCE" \
    compiler/core.soil compiler/component-main.soil > "$out.wat"
  "$WASM_TOOLS" component embed "$wit" --world "$world" "$out.wat" -o "$out.embed.wasm"
  "$WASM_TOOLS" component new "$out.embed.wasm" -o "$out.wasm"
  "$WASM_TOOLS" validate "$out.wasm"
}

pack() {
  dir=$1; manifest=$2; module=$3
  rm -rf "$dir"; mkdir -p "$dir/signatures"
  cp "$manifest" "$dir/spore.toml"; cp "$module" "$dir/module.wasm"
  printf 'local test seal\n' > "$dir/signatures/local.asc"
  "$LOAM" plugin pack "$dir" >/dev/null
}

seed_records() {
  root=$1
  mkdir -p "$root"
  "$SQLITE" "$root/records.sqlite3" <<'SQL'
CREATE TABLE IF NOT EXISTS records(
  book_id TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  schema_id TEXT NOT NULL,
  schema_version INTEGER NOT NULL,
  revision TEXT NOT NULL,
  fields TEXT NOT NULL,
  updated_hlc INTEGER NOT NULL,
  deleted INTEGER NOT NULL DEFAULT 0,
  origin TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(book_id, entity_id)
);
INSERT OR REPLACE INTO records
  (book_id, entity_id, schema_id, schema_version, revision, fields, updated_hlc, deleted, origin)
VALUES
  ('test/soil-alpha', 'task/soil-alpha', 'marbles/task', 1, '1',
   '{"state":"closed"}', 1, 0, 'seed');
SQL
}

printf 'soil marbles alpha live image\n'
build tests/marbles-alpha/provider-live.soil tests/marbles-alpha/wit/provider-live provider "$TMP/provider"
build tests/marbles-alpha/consumer-live.soil tests/marbles-alpha/wit/consumer-live consumer "$TMP/consumer"
"$LOAM" plugin compose "$TMP/consumer.wasm" "$TMP/provider.wasm" \
  marbles:facade/facets@0.1.0 "$TMP/runtime.wasm" >/dev/null
"$WASM_TOOLS" validate "$TMP/runtime.wasm"
"$WASM_TOOLS" component wit "$TMP/runtime.wasm" > "$TMP/runtime.wit"
grep -F 'import soil:records/records@0.1.0;' "$TMP/runtime.wit" >/dev/null
grep -F 'import loam:image/handler@0.1.0;' "$TMP/runtime.wit" >/dev/null
grep -F 'export probe: func() -> u32;' "$TMP/runtime.wit" >/dev/null
printf '  composed live image: records + handler, exports probe\n'

pack "$TMP/image" tests/marbles-alpha/live-image.spore.toml "$TMP/runtime.wasm"
seed_records "$TMP/records"
mkdir -p "$TMP/vfs" "$TMP/contexts" "$TMP/roots"
cat > "$TMP/contexts/alpha.toml" <<TOML
id = "alpha"
vfs_root = "$TMP/vfs"
records_root = "$TMP/records"
records_book = "test/soil-alpha"
records_collection = "tasks"
principal_actor = "person@example.test"
principal_kind = "human"
image_scopes = ["call", "patch", "activate", "rollback"]
TOML

LOAM_CONTEXTS_DIR="$TMP/contexts" "$LOAMD" serve --socket "$SOCK" \
  --root "$TMP/roots" --no-publish-leases >"$TMP/daemon.log" 2>&1 &
DAEMON_PID=$!
for _ in $(seq 1 50); do [ -S "$SOCK" ] && break; sleep 0.1; done
[ -S "$SOCK" ] || { cat "$TMP/daemon.log" >&2; exit 1; }

set +e
"$LOAMD" image start "$TMP/image" --id alpha-live --context alpha --socket "$SOCK" \
  > "$TMP/start.json"
START_RC=$?
set -e
cat "$TMP/start.json"
[ "$START_RC" -eq 0 ] || { cat "$TMP/daemon.log" >&2; exit 1; }
START_PID=$(jq -r '.data.view.pid // .data.pid // .pid' "$TMP/start.json")
[ "$START_PID" != "null" ]
[ "$(jq -r '.data.view.generation // .data.generation // .generation' "$TMP/start.json")" = "1" ]

CALL1=$("$LOAMD" image eval alpha-live '(call)' --actor person@example.test --socket "$SOCK")
printf '  call before patch: %s\n' "$CALL1"
[ "$(printf '%s' "$CALL1" | jq -r '.data.probe // .probe')" = "2" ]
[ "$(printf '%s' "$CALL1" | jq -r '.data.view.pid // .data.pid // .pid')" = "$START_PID" ]

PATCH=$("$LOAMD" image eval alpha-live '(patch record-count 7)' \
  --actor person@example.test --expect 1 --socket "$SOCK")
printf '  patch: %s\n' "$PATCH"
[ "$(printf '%s' "$PATCH" | jq -r '.data.view.generation // .data.generation // .generation')" = "2" ]

CALL2=$("$LOAMD" image eval alpha-live '(call)' --actor person@example.test --socket "$SOCK")
printf '  call after patch: %s\n' "$CALL2"
[ "$(printf '%s' "$CALL2" | jq -r '.data.probe // .probe')" = "7" ]
[ "$(printf '%s' "$CALL2" | jq -r '.data.view.pid // .data.pid // .pid')" = "$START_PID" ]
ROW=$("$SQLITE" -separator '|' "$TMP/records/records.sqlite3" \
  "SELECT fields FROM records WHERE entity_id='task/soil-alpha';")
printf '  records state preserved: %s\n' "$ROW"
printf '%s' "$ROW" | grep -F '"state":"closed"' >/dev/null

CLEAR=$("$LOAMD" image eval alpha-live '(clear)' \
  --actor person@example.test --expect 2 --socket "$SOCK")
printf '  clear: %s\n' "$CLEAR"
[ "$(printf '%s' "$CLEAR" | jq -r '.data.view.generation // .data.generation // .generation')" = "3" ]
CALL3=$("$LOAMD" image eval alpha-live '(call)' --actor person@example.test --socket "$SOCK")
[ "$(printf '%s' "$CALL3" | jq -r '.data.probe // .probe')" = "2" ]
printf '  call after clear: %s\n' "$CALL3"

# Durable patch: patch again, stop, start the same image/context, and observe
# the activation replay from the context VFS before rolling it back.
"$LOAMD" image eval alpha-live '(patch record-count 9)' \
  --actor person@example.test --expect 3 --socket "$SOCK" >/dev/null
"$LOAMD" image stop alpha-live --socket "$SOCK" >/dev/null
"$LOAMD" image start "$TMP/image" --id alpha-live --context alpha --socket "$SOCK" \
  > "$TMP/restart.json"
printf '  restart: %s\n' "$(cat "$TMP/restart.json")"
RESTART_PID=$(jq -r '.data.view.pid // .data.pid // .pid' "$TMP/restart.json")
[ "$RESTART_PID" != "null" ]
[ "$(jq -r '.data.view.generation // .data.generation // .generation' "$TMP/restart.json")" = "4" ]
CALL4=$("$LOAMD" image eval alpha-live '(call)' --actor person@example.test --socket "$SOCK")
printf '  call after restart: %s\n' "$CALL4"
[ "$(printf '%s' "$CALL4" | jq -r '.data.probe // .probe')" = "9" ]

ROLLBACK=$("$LOAMD" image eval alpha-live '(rollback)' \
  --actor person@example.test --expect 4 --socket "$SOCK")
printf '  rollback: %s\n' "$ROLLBACK"
[ "$(printf '%s' "$ROLLBACK" | jq -r '.data.view.generation // .data.generation // .generation')" = "5" ]
CALL5=$("$LOAMD" image eval alpha-live '(call)' --actor person@example.test --socket "$SOCK")
printf '  call after rollback: %s\n' "$CALL5"
[ "$(printf '%s' "$CALL5" | jq -r '.data.probe // .probe')" = "2" ]

# Unauthorized patch must be refused and must not change the generation.
if "$LOAMD" image eval alpha-live '(patch record-count 11)' \
  --actor intruder@example.test --expect 5 --socket "$SOCK" >"$TMP/unauth.out" 2>&1; then
  echo 'unauthorized patch: expected refusal' >&2; exit 1
fi
printf '  unauthorized actor refused\n'

printf 'marbles-alpha-live: ok\n'
