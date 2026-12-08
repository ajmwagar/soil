#!/bin/sh
# Soil Framework Alpha: real Marbles task provider/consumer over soil:records.
#
# The component is built by the canonical Soil compiler source
# (compiler/core.soil) running on the checked-in bootstrap runtime
# (soil-wasm.wasm). This is the canonical Soil path, but it is NOT the fixed
# point: label it "bootstrap runtime" in receipts, not "self-hosted compiler
# binary".
set -eu
cd "$(dirname "$0")/.."

WASM_TOOLS=${WASM_TOOLS:-wasm-tools}
LOAM=${LOAM:-loam}
SQLITE=${SQLITE:-sqlite3}
SOIL_WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/marbles-alpha.XXXXXX")
trap 'rm -rf "$TMP"' EXIT

[ -f "$SOIL_WASM" ] || { echo "missing soil-wasm: $SOIL_WASM" >&2; exit 2; }
BOOTSTRAP_SHA=$(shasum -a 256 "$SOIL_WASM" | awk '{print $1}')
printf 'bootstrap runtime sha256: %s\n' "$BOOTSTRAP_SHA"
printf 'wasm-tools: %s\n' "$("$WASM_TOOLS" --version)"
printf 'loam: %s\n' "$("$LOAM" --version 2>/dev/null || echo unknown)"

build() {
  src=$1
  wit=$2
  world=$3
  out=$4
  SOURCE=$(cat "$src")
  SOIL_WASM="$SOIL_WASM" ./scripts/soil-run.sh core/prelude.soil "$SOURCE" \
    compiler/core.soil compiler/component-main.soil > "$out.wat"
  "$WASM_TOOLS" component embed "$wit" --world "$world" "$out.wat" \
    -o "$out.embed.wasm"
  "$WASM_TOOLS" component new "$out.embed.wasm" -o "$out.wasm"
  "$WASM_TOOLS" validate "$out.wasm"
}

pack() {
  dir=$1
  manifest=$2
  module=$3
  rm -rf "$dir"
  mkdir -p "$dir/signatures"
  cp "$manifest" "$dir/spore.toml"
  cp "$module" "$dir/module.wasm"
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
SQL
}

printf 'soil marbles alpha\n'
build tests/marbles-alpha/provider.soil \
  tests/marbles-alpha/wit/provider provider "$TMP/provider"
build tests/marbles-alpha/consumer.soil \
  tests/marbles-alpha/wit/consumer consumer "$TMP/consumer"

"$WASM_TOOLS" component wit "$TMP/provider.wasm" > "$TMP/provider.wit"
grep -F 'export marbles:facade/facets@0.1.0;' "$TMP/provider.wit" >/dev/null
grep -F 'import soil:records/records@0.1.0;' "$TMP/provider.wit" >/dev/null
grep -F 'task-create: func() -> u32;' "$TMP/provider.wit" >/dev/null
grep -F 'task-read: func() -> u32;' "$TMP/provider.wit" >/dev/null
grep -F 'task-transition: func() -> u32;' "$TMP/provider.wit" >/dev/null
printf '  provider WIT: records import, task exports\n'

# Current Loam validates Spore grants against a closed capability namespace.
# Compose the provider into the command first, then the runtime imports only
# soil:records; the command manifest declares that host grant, not a package
# name the validator would reject.
"$LOAM" plugin compose "$TMP/consumer.wasm" "$TMP/provider.wasm" \
  marbles:facade/facets@0.1.0 "$TMP/runtime.wasm" >/dev/null
"$WASM_TOOLS" validate "$TMP/runtime.wasm"
sed '/"marbles:facade"/d' tests/marbles-alpha/consumer.spore.toml > "$TMP/consumer-command.toml"
pack "$TMP/src/provider" tests/marbles-alpha/provider.spore.toml "$TMP/provider.wasm"
pack "$TMP/src/consumer" "$TMP/consumer-command.toml" "$TMP/runtime.wasm"
mkdir -p "$TMP/providers" "$TMP/commands"

"$LOAM" install "$TMP/src/provider" --root "$TMP/providers" \
  --allow-unsigned-dev >/dev/null
"$LOAM" install "$TMP/src/consumer" --root "$TMP/commands" \
  --allow-unsigned-dev >/dev/null

"$WASM_TOOLS" component wit "$TMP/runtime.wasm" > "$TMP/runtime.wit"
grep -F 'import soil:records/records@0.1.0;' "$TMP/runtime.wit" >/dev/null
grep -F 'export wasi:cli/run@0.2.0;' "$TMP/runtime.wit" >/dev/null
! grep -F 'wasi:http' "$TMP/runtime.wit" >/dev/null
printf '  composed runtime: records only, no HTTP/sidecar\n'

seed_records "$TMP/records"
set +e
"$LOAM" run --root "$TMP/commands" --records-root "$TMP/records" \
  --book test/soil-alpha --collection tasks marbles-alpha
RC=$?
set -e
printf '  first run exit: %s\n' "$RC"
[ "$RC" -eq 0 ] || exit 1
printf '  first run: missing -> create -> close (exit 0)\n'

ROW=$("$SQLITE" -separator '|' "$TMP/records/records.sqlite3" \
  "SELECT entity_id,schema_id,fields,revision,origin,deleted FROM records WHERE book_id='test/soil-alpha' AND entity_id='task/soil-alpha';")
printf '  row: %s\n' "$ROW"
[ "$(printf '%s' "$ROW" | cut -d'|' -f1)" = "task/soil-alpha" ]
[ "$(printf '%s' "$ROW" | cut -d'|' -f2)" = "marbles/task" ]
printf '%s' "$ROW" | grep -F '"state":"closed"' >/dev/null
REV1=$(printf '%s' "$ROW" | cut -d'|' -f4)
printf '  real create/read/transition: task/soil-alpha revision %s closed\n' "$REV1"

# Rerun on the same durable records root. The consumer must see closed and must
# not write again; this is restart idempotency, not a fresh task.
"$LOAM" run --root "$TMP/commands" --records-root "$TMP/records" \
  --book test/soil-alpha --collection tasks marbles-alpha
printf '  second run: already closed, no rewrite (exit 0)\n'
REV2=$("$SQLITE" "$TMP/records/records.sqlite3" \
  "SELECT revision FROM records WHERE book_id='test/soil-alpha' AND entity_id='task/soil-alpha';")
[ "$REV1" = "$REV2" ]
printf '  revision stable across restart: %s\n' "$REV2"

# A second writer's newer state must not be overwritten by a stale create or
# transition. Seed a closed body with a newer revision, then rerun: the consumer
# reads closed and performs no write.
"$SQLITE" "$TMP/records/records.sqlite3" <<'SQL'
UPDATE records SET fields='{"state":"closed","writer":"peer-b"}', revision='99', origin='peer-b'
WHERE book_id='test/soil-alpha' AND entity_id='task/soil-alpha';
SQL
"$LOAM" run --root "$TMP/commands" --records-root "$TMP/records" \
  --book test/soil-alpha --collection tasks marbles-alpha
REV3=$("$SQLITE" "$TMP/records/records.sqlite3" \
  "SELECT revision FROM records WHERE book_id='test/soil-alpha' AND entity_id='task/soil-alpha';")
[ "$REV3" = "99" ]
printf '  newer writer revision 99 preserved; no destructive overwrite\n'

# Negative: the provider must not be able to import records without its own
# grant, and the consumer must not be able to call an ungranted facade.
grep -v '"soil:records"' tests/marbles-alpha/provider.spore.toml > "$TMP/provider-no-grant.toml"
pack "$TMP/src/provider-no-grant" "$TMP/provider-no-grant.toml" "$TMP/provider.wasm"
if "$LOAM" install "$TMP/src/provider-no-grant" --root "$TMP/no-grant" \
  --allow-unsigned-dev >/dev/null 2>"$TMP/no-grant.err"; then
  echo 'provider without records grant: expected refusal' >&2
  exit 1
fi
grep -F 'soil:records' "$TMP/no-grant.err" >/dev/null
printf '  provider records grant is mandatory\n'

printf 'marbles-alpha: ok\n'
