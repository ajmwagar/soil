#!/bin/sh
# Compose a Soil provider and a Soil consumer through Loam's normal linker.
#
# The provider imports soil:records and exports marbles:facade/facets. The
# consumer imports the facade and exports wasi:cli/run. Loam verifies both
# manifests, composes the provider into the consumer, and the command succeeds
# only when the provider's real scan sees exactly one record.
#
# Negative gates: no records binding, no provider grant, a provider that does
# not declare its own records import, a version mismatch, and duplicate
# providers. Every refusal is asserted, not printed and ignored.
set -eu
cd "$(dirname "$0")/.."

WASM_TOOLS=${WASM_TOOLS:-wasm-tools}
LOAM=${LOAM:-loam}
SQLITE=${SQLITE:-sqlite3}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/soil-compose.XXXXXX")
trap 'rm -rf "$TMP"' EXIT

build() {
  src=$1
  wit=$2
  world=$3
  out=$4
  SOURCE=$(cat "$src")
  ./scripts/soil-run.sh core/prelude.soil "$SOURCE" \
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
INSERT OR REPLACE INTO records
  (book_id, entity_id, schema_id, schema_version, revision, fields, updated_hlc, deleted, origin)
VALUES
  ('test/facade', 'issue/one', 'marbles/issue', 1, '1', '{"title":"one"}', 1, 0, '');
SQL
}

expect_refusal() {
  label=$1
  shift
  if "$@" >"$TMP/$label.out" 2>"$TMP/$label.err"; then
    printf '%s: expected refusal, command succeeded\n' "$label" >&2
    cat "$TMP/$label.out" >&2
    exit 1
  fi
  printf '  refused: %s\n' "$label"
}

printf 'soil component composition\n'
build tests/component-compose-provider.soil \
  tests/wit/composition/provider provider "$TMP/provider"
build tests/component-compose-consumer.soil \
  tests/wit/composition/consumer consumer "$TMP/consumer"

pack "$TMP/src/provider" tests/composition/provider/spore.toml "$TMP/provider.wasm"
pack "$TMP/src/consumer" tests/composition/consumer/spore.toml "$TMP/consumer.wasm"
mkdir -p "$TMP/providers" "$TMP/commands"

"$LOAM" install "$TMP/src/provider" --root "$TMP/providers" \
  --allow-unsigned-dev >/dev/null
"$LOAM" install "$TMP/src/consumer" --root "$TMP/commands" \
  --provider-root "$TMP/providers" --allow-unsigned-dev \
  --compose-cache "$TMP/cache" >/dev/null

seed_records "$TMP/records"
"$LOAM" run --root "$TMP/commands" --records-root "$TMP/records" \
  --book test/facade --collection records marbles-compose
printf '  composed call: record-count == 1\n'

# The consumer has no native sidecar and no HTTP surface. The composed runtime
# imports only the provider's records capability and exports the WASI command.
"$WASM_TOOLS" component wit "$TMP/commands/marbles-consumer/runtime.wasm" \
  > "$TMP/runtime.wit"
grep -F 'import soil:records/records@0.1.0;' "$TMP/runtime.wit" >/dev/null
grep -F 'export wasi:cli/run@0.2.0;' "$TMP/runtime.wit" >/dev/null
! grep -F 'wasi:http' "$TMP/runtime.wit" >/dev/null
! grep -F '[plugin]' "$TMP/src/provider/spore.toml" >/dev/null
! grep -F '[plugin]' "$TMP/src/consumer/spore.toml" >/dev/null
printf '  composed runtime: no sidecar, no HTTP, records only\n'

# 1. No ambient records binding: the composed provider cannot get its import.
expect_refusal no-records-host \
  "$LOAM" run --root "$TMP/commands" marbles-compose
grep -F 'soil:records' "$TMP/no-records-host.err" >/dev/null
printf '  no records binding is a linker refusal\n'

# 2. The consumer may not silently call a provider it did not grant. The
#    manifest check refuses the import before composition.
grep -v '"marbles:facade"' tests/composition/consumer/spore.toml \
  > "$TMP/no-grant.toml"
pack "$TMP/src/no-grant" "$TMP/no-grant.toml" "$TMP/consumer.wasm"
expect_refusal no-provider-grant \
  "$LOAM" install "$TMP/src/no-grant" --root "$TMP/no-grant-root" \
  --provider-root "$TMP/providers" --allow-unsigned-dev
grep -F 'marbles:facade' "$TMP/no-provider-grant.err" >/dev/null
printf '  consumer import without a grant is refused\n'

# 3. A provider's own imports are checked too. Exporting a facade does not
#    grant it records.
grep -v '"soil:records"' tests/composition/provider/spore.toml \
  > "$TMP/no-provider-grant.toml"
pack "$TMP/src/no-provider-grant" "$TMP/no-provider-grant.toml" "$TMP/provider.wasm"
expect_refusal no-provider-records-grant \
  "$LOAM" install "$TMP/src/no-provider-grant" --root "$TMP/no-provider-root" \
  --allow-unsigned-dev
grep -F 'soil:records' "$TMP/no-provider-records-grant.err" >/dev/null
printf '  provider records import without its own grant is refused\n'

# 4. A consumer at 0.2.0 does not match a provider at 0.1.0.
mkdir -p "$TMP/v2/consumer/deps/facade" "$TMP/v2/consumer/deps/wasi-cli-0.2.0"
sed 's/marbles:facade@0.1.0/marbles:facade@0.2.0/g; s/marbles:facade\/facets@0.1.0/marbles:facade\/facets@0.2.0/g' \
  tests/wit/composition/consumer/world.wit > "$TMP/v2/consumer/world.wit"
sed 's/marbles:facade@0.1.0/marbles:facade@0.2.0/g' \
  tests/wit/composition/consumer/deps/facade/facade.wit \
  > "$TMP/v2/consumer/deps/facade/facade.wit"
cp tests/wit/composition/consumer/deps/wasi-cli-0.2.0/cli.wit \
  "$TMP/v2/consumer/deps/wasi-cli-0.2.0/cli.wit"
sed 's/marbles:facade\/facets@0.1.0/marbles:facade\/facets@0.2.0/g' \
  tests/component-compose-consumer.soil > "$TMP/consumer-v2.soil"
build "$TMP/consumer-v2.soil" "$TMP/v2/consumer" consumer "$TMP/consumer-v2"
pack "$TMP/src/consumer-v2" tests/composition/consumer/spore.toml "$TMP/consumer-v2.wasm"
expect_refusal provider-version-mismatch \
  "$LOAM" install "$TMP/src/consumer-v2" --root "$TMP/v2-root" \
  --provider-root "$TMP/providers" --allow-unsigned-dev
grep -F 'marbles:facade/facets@0.2.0' "$TMP/provider-version-mismatch.err" >/dev/null
printf '  provider version mismatch is a missing binding\n'

# 5. Two installed packages cannot claim the same interface.
cp -R "$TMP/src/provider" "$TMP/src/provider-duplicate"
sed 's/marbles.facade/marbles.facade.duplicate/; s/marbles-facade/marbles-facade-duplicate/' \
  tests/composition/provider/spore.toml > "$TMP/src/provider-duplicate/spore.toml"
"$LOAM" plugin pack "$TMP/src/provider-duplicate" >/dev/null
"$LOAM" install "$TMP/src/provider-duplicate" --root "$TMP/providers" \
  --allow-unsigned-dev >/dev/null
expect_refusal duplicate-provider "$LOAM" plugin verify --root "$TMP/providers" \
  --allow-unsigned-dev
grep -F 'already provided' "$TMP/duplicate-provider.err" >/dev/null
printf '  duplicate provider is refused\n'

printf 'component-composition: ok (Soil provider + Soil consumer through Loam)\n'
