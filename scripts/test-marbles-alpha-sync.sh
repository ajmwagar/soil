#!/bin/sh
# Soil Framework Alpha: two isolated devices over the existing soil-sync
# records transport. This is not the production book and not a synthetic
# host-only changes/apply fixture.
#
# A and B are separate records roots. A creates the task, B receives it and
# performs the CAS transition from the exact synced revision/origin, then B
# syncs back. A tombstones the task and B receives the tombstone. A replay is
# checked to be a no-op.
set -eu
cd "$(dirname "$0")/.."

WASM_TOOLS=${WASM_TOOLS:-wasm-tools}
LOAM=${LOAM:-loam}
SOILSYNC=${SOILSYNC:-soil-sync}
SQLITE=${SQLITE:-sqlite3}
SOIL_WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"}
ACCESS_KEY=${SOILSYNC_ACCESS_KEY:-"$HOME/.config/fungos/personal-sync/test-issuer.key"}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/marbles-alpha-sync.XXXXXX")
A="$TMP/a"; B="$TMP/b"; CFG="$TMP/config"
SOCK=none
A_SERVE=; B_SERVE=
cleanup() {
  [ -n "$A_SERVE" ] && kill "$A_SERVE" 2>/dev/null || true
  [ -n "$B_SERVE" ] && kill "$B_SERVE" 2>/dev/null || true
  [ -n "${KEEP:-}" ] || rm -rf "$TMP"
}
trap cleanup EXIT
[ -f "$SOIL_WASM" ] || { echo "missing soil-wasm: $SOIL_WASM" >&2; exit 2; }
[ -f "$ACCESS_KEY" ] || { echo "missing test issuer key: $ACCESS_KEY" >&2; exit 2; }
printf 'bootstrap runtime sha256: %s\n' "$(shasum -a 256 "$SOIL_WASM" | awk '{print $1}')"
printf 'soil-sync: %s\n' "$("$SOILSYNC" --version)"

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

wait_port() {
  port=$1
  for _ in $(seq 1 50); do
    if nc -z 127.0.0.1 "$port" >/dev/null 2>&1; then return 0; fi
    sleep 0.1
  done
  return 1
}

SERVE_PID=
start_serve() {
  which=$1; config=$2; log=$3; port=$4
  "$SOILSYNC" serve --config "$config" >"$log" 2>&1 & SERVE_PID=$!
  sleep 1
  kill -0 "$SERVE_PID" 2>/dev/null || { cat "$log" >&2; exit 1; }
}

printf 'soil marbles alpha two-device sync\n'
build tests/marbles-alpha/provider.soil tests/marbles-alpha/wit/provider provider "$TMP/provider"
for name in create close delete; do
  build "tests/marbles-alpha/consumer-$name.soil" tests/marbles-alpha/wit/consumer consumer "$TMP/consumer-$name"
  "$LOAM" plugin compose "$TMP/consumer-$name.wasm" "$TMP/provider.wasm" \
    marbles:facade/facets@0.1.0 "$TMP/runtime-$name.wasm" >/dev/null
  "$WASM_TOOLS" validate "$TMP/runtime-$name.wasm"
done
"$WASM_TOOLS" component wit "$TMP/provider.wasm" > "$TMP/provider.wit"
grep -F 'task-delete: func() -> u32;' "$TMP/provider.wit" >/dev/null

mkdir -p "$TMP/commands" "$A" "$B" "$CFG"
for name in create close delete; do
  # The composed runtime has no marbles facade import; only the host records
  # capability remains. The command manifest therefore declares soil:records,
  # not a package-name grant that current Loam correctly rejects.
  sed '/"marbles:facade"/d' "tests/marbles-alpha/consumer-$name.spore.toml" > "$TMP/manifest-$name.toml"
  pack "$TMP/src/consumer-$name" "$TMP/manifest-$name.toml" "$TMP/runtime-$name.wasm"
  "$LOAM" install "$TMP/src/consumer-$name" --root "$TMP/commands" --allow-unsigned-dev >/dev/null
done
printf '  app commands installed (create/close/delete) on current Loam\n'

"$SOILSYNC" keygen "$CFG/a.key" --write >/dev/null
"$SOILSYNC" keygen "$CFG/b.key" --write >/dev/null
AID=$("$SOILSYNC" endpoint-id "$CFG/a.key")
BID=$("$SOILSYNC" endpoint-id "$CFG/b.key")
"$SOILSYNC" permit --key "$ACCESS_KEY" --out "$CFG/trust.json" \
  --audience unibus:soil-alpha-test --installation alpha-test \
  --initiator-producer records.alpha --initiator-endpoint "$AID" \
  --responder-producer records.beta --responder-endpoint "$BID" \
  --grant-id soil-alpha-test --principal soil-alpha-test >/dev/null
ISSUER=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["grant"]["signer"])' "$CFG/trust.json")
mkconfig() {
  name=$1; key=$2; root=$3; port=$4; peer=$5; peerid=$6; peerport=$7
  cat > "$CFG/$name.json" <<JSON
{
  "endpoint_key_file": "$key",
  "bind_addr": "127.0.0.1:$port",
  "installation_id": "alpha-test",
  "local_producer": "records.$name",
  "audience": "unibus:soil-alpha-test",
  "trust_file": "$CFG/trust.json",
  "issuers": ["$ISSUER"],
  "records_root": "$root",
  "books": ["test/soil-alpha"],
  "sync_interval_secs": 1,
  "push_poll_ms": 100,
  "peers": [{"producer_id":"records.$peer","endpoint_id":"$peerid","direct_addresses":["127.0.0.1:$peerport"]}]
}
JSON
}
mkconfig alpha "$CFG/a.key" "$A" 18997 beta "$BID" 18998
mkconfig beta "$CFG/b.key" "$B" 18998 alpha "$AID" 18997

start_serve beta "$CFG/beta.json" "$TMP/b-serve.log" 18998; B_SERVE=$SERVE_PID
# Initialize A's records root through the real transport before the app writes.
"$SOILSYNC" sync --config "$CFG/alpha.json" --peer records.beta --book test/soil-alpha >/dev/null
"$LOAM" run --root "$TMP/commands" --records-root "$A" --book test/soil-alpha --collection tasks marbles-alpha-create
printf '  A create: \n'
ROW_A=$("$SQLITE" -separator '|' "$A/records.sqlite3" "SELECT entity_id,schema_id,fields,revision,updated_hlc,origin,deleted FROM records WHERE book_id='test/soil-alpha' AND entity_id='task/soil-alpha';")
printf '    %s\n' "$ROW_A"
printf '%s' "$ROW_A" | grep -F '"state":"open"' >/dev/null
"$SOILSYNC" sync --config "$CFG/alpha.json" --peer records.beta --book test/soil-alpha
ROW_B=$("$SQLITE" -separator '|' "$B/records.sqlite3" "SELECT entity_id,schema_id,fields,revision,updated_hlc,origin,deleted FROM records WHERE book_id='test/soil-alpha' AND entity_id='task/soil-alpha';")
printf '  B after A->B: %s\n' "$ROW_B"
[ "$(printf '%s' "$ROW_B" | cut -d'|' -f1)" = "task/soil-alpha" ]
printf '%s' "$ROW_B" | grep -F '"state":"open"' >/dev/null

# B closes from the exact revision/origin it received.
"$LOAM" run --root "$TMP/commands" --records-root "$B" --book test/soil-alpha --collection tasks marbles-alpha-close
ROW_B2=$("$SQLITE" -separator '|' "$B/records.sqlite3" "SELECT entity_id,schema_id,fields,revision,updated_hlc,origin,deleted FROM records WHERE book_id='test/soil-alpha' AND entity_id='task/soil-alpha';")
printf '  B close: %s\n' "$ROW_B2"
printf '%s' "$ROW_B2" | grep -F '"state":"closed"' >/dev/null
REV_B=$(printf '%s' "$ROW_B2" | cut -d'|' -f4)
ORIGIN_B=$(printf '%s' "$ROW_B2" | cut -d'|' -f6)

# B -> A requires A to be listening; B's client then binds its own port.
kill "$B_SERVE" 2>/dev/null || true; B_SERVE=; sleep 0.2
start_serve alpha "$CFG/alpha.json" "$TMP/a-serve.log" 18997; A_SERVE=$SERVE_PID
"$SOILSYNC" sync --config "$CFG/beta.json" --peer records.alpha --book test/soil-alpha
ROW_A2=$("$SQLITE" -separator '|' "$A/records.sqlite3" "SELECT entity_id,schema_id,fields,revision,updated_hlc,origin,deleted FROM records WHERE book_id='test/soil-alpha' AND entity_id='task/soil-alpha';")
printf '  A after B->A: %s\n' "$ROW_A2"
printf '%s' "$ROW_A2" | grep -F '"state":"closed"' >/dev/null
[ "$(printf '%s' "$ROW_A2" | cut -d'|' -f4)" = "$REV_B" ]
[ "$(printf '%s' "$ROW_A2" | cut -d'|' -f6)" = "$ORIGIN_B" ]
printf '  exact revision/origin converged: %s / %s\n' "$REV_B" "$ORIGIN_B"

# A tombstones the task; B receives the tombstone.
kill "$A_SERVE" 2>/dev/null || true; A_SERVE=; sleep 0.2
start_serve beta "$CFG/beta.json" "$TMP/b-serve2.log" 18998; B_SERVE=$SERVE_PID
"$LOAM" run --root "$TMP/commands" --records-root "$A" --book test/soil-alpha --collection tasks marbles-alpha-delete
ROW_A3=$("$SQLITE" -separator '|' "$A/records.sqlite3" "SELECT entity_id,revision,updated_hlc,origin,deleted FROM records WHERE book_id='test/soil-alpha' AND entity_id='task/soil-alpha';")
printf '  A tombstone: %s\n' "$ROW_A3"
[ "$(printf '%s' "$ROW_A3" | cut -d'|' -f5)" = "1" ]
"$SOILSYNC" sync --config "$CFG/alpha.json" --peer records.beta --book test/soil-alpha
ROW_B3=$("$SQLITE" -separator '|' "$B/records.sqlite3" "SELECT entity_id,revision,updated_hlc,origin,deleted FROM records WHERE book_id='test/soil-alpha' AND entity_id='task/soil-alpha';")
printf '  B tombstone: %s\n' "$ROW_B3"
[ "$(printf '%s' "$ROW_B3" | cut -d'|' -f5)" = "1" ]
[ "$(printf '%s' "$ROW_B3" | cut -d'|' -f2)" = "$(printf '%s' "$ROW_A3" | cut -d'|' -f2)" ]

# Replay the same direction. Tombstone/revision must not be replaced.
"$SOILSYNC" sync --config "$CFG/alpha.json" --peer records.beta --book test/soil-alpha >/dev/null
ROW_B4=$("$SQLITE" -separator '|' "$B/records.sqlite3" "SELECT entity_id,revision,updated_hlc,origin,deleted FROM records WHERE book_id='test/soil-alpha' AND entity_id='task/soil-alpha';")
[ "$ROW_B3" = "$ROW_B4" ]
printf '  replay is a no-op; tombstone preserved\n'
printf 'marbles-alpha-sync: ok\n'
