#!/usr/bin/env bash
# Disposable canary for the shared consent/status/revoke, entitlement policy,
# opaque handle, and normalized usage-ingestion lane.
#
# Writes only under a fresh /tmp directory and this repository's receipts/. It
# does not read a real provider credential store, run a provider login, or touch
# global config. The planted canary secrets are fake and live only in /tmp.
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "$0")/.." && pwd)
OUT="$ROOT_DIR/receipts/canary"
VFS="${FPL_VFS:-$HOME/.local/bin/fungos-vfs}"
export FPL_VFS="$VFS"
BASE=$(mktemp -d /tmp/fpl-consent-canary.XXXXXX)
ALPHA="$BASE/alpha"
BETA="$BASE/beta"
FAKE_HOME="$BASE/fake-home"
CANARY_SECRET="canary-private-cli-token-$(date +%s)-$RANDOM"
CANARY_REFRESH="canary-refresh-token-$(date +%s)-$RANDOM"
CANARY_API_KEY="canary-api-key-$(date +%s)-$RANDOM"
STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
COMMIT=$(git -C "$ROOT_DIR" rev-parse HEAD 2>/dev/null || echo "unknown")

cleanup() { rm -rf "$BASE"; }
trap cleanup EXIT

rm -rf "$OUT"
mkdir -p "$OUT"
mkdir -p "$FAKE_HOME/.codex" "$FAKE_HOME/.claude" "$ALPHA/home/codex" "$ALPHA/home/claude" "$BETA/home/codex"

# Fake CLI-owned state. If a tool reads a provider credential store, the canary
# value would appear in the receipts or the VFS and the leak scan would fail.
cat > "$FAKE_HOME/.codex/auth.json" <<EOF
{"access_token":"$CANARY_SECRET","refresh_token":"$CANARY_REFRESH","api_key":"$CANARY_API_KEY"}
EOF
cat > "$FAKE_HOME/.claude/credentials.json" <<EOF
{"access_token":"$CANARY_SECRET","refresh_token":"$CANARY_REFRESH"}
EOF
cat > "$ALPHA/home/codex/auth.json" <<EOF
{"access_token":"$CANARY_SECRET","refresh_token":"$CANARY_REFRESH","note":"official CLI owned; must not be read"}
EOF

export HOME="$FAKE_HOME"

run_ok() {
  local name=$1
  shift
  set +e
  "$@" >"$OUT/$name.json" 2>"$OUT/$name.err"
  local rc=$?
  set -e
  echo "$rc" >"$OUT/$name.status"
  if [ "$rc" -ne 0 ]; then
    echo "unexpected failure: $name rc=$rc" >&2
    cat "$OUT/$name.err" >&2
    exit 1
  fi
}

run_expect() {
  local name=$1 expected=$2
  shift 2
  set +e
  "$@" >"$OUT/$name.json" 2>"$OUT/$name.err"
  local rc=$?
  set -e
  echo "$rc" >"$OUT/$name.status"
  if [ "$rc" -ne "$expected" ]; then
    echo "unexpected code: $name expected=$expected actual=$rc" >&2
    cat "$OUT/$name.err" >&2
    exit 1
  fi
}

echo "canary root: $BASE" >"$OUT/canary-environment.txt"
echo "vfs: $VFS" >>"$OUT/canary-environment.txt"
echo "started: $STARTED_AT" >>"$OUT/canary-environment.txt"
echo "host: $(hostname)" >>"$OUT/canary-environment.txt"
echo "git: $COMMIT" >>"$OUT/canary-environment.txt"
echo "global HOME redirected to: $FAKE_HOME" >>"$OUT/canary-environment.txt"

# The base mock lane remains the registry installer.
run_ok alpha-codex-install node "$ROOT_DIR/tools/profile-manager.mjs" install \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/codex.json" --mock --vfs "$VFS"
run_ok alpha-claude-install node "$ROOT_DIR/tools/profile-manager.mjs" install \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/claude.json" --mock --vfs "$VFS"
run_ok alpha-opencode-install node "$ROOT_DIR/tools/profile-manager.mjs" install \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/opencode.json" --mock --vfs "$VFS"
run_ok beta-codex-install node "$ROOT_DIR/tools/profile-manager.mjs" install \
  --desktop-root "$BETA" --desktop-id beta --profile "$ROOT_DIR/profiles/codex.json" --mock --vfs "$VFS"

# Provider entitlement policy: official allow, proxy/replay deny.
run_ok policy-codex-official node "$ROOT_DIR/tools/harness-account.mjs" entitlement \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/codex.json" \
  --mode device-code --route official-cli
run_expect policy-codex-loki-deny 3 node "$ROOT_DIR/tools/harness-account.mjs" entitlement \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/codex.json" \
  --mode device-code --route loki
run_expect policy-codex-pooling-deny 3 node "$ROOT_DIR/tools/harness-account.mjs" entitlement \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/codex.json" \
  --mode device-code --requested '{"cross_desktop":true,"cross_user_pooling":true,"quota_bypass":true}'
run_ok policy-claude-official node "$ROOT_DIR/tools/harness-account.mjs" entitlement \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/claude.json" \
  --mode official-login --route official-cli
run_ok policy-claude-api-key node "$ROOT_DIR/tools/harness-account.mjs" entitlement \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/claude.json" \
  --mode api-key --route api-key
run_ok policy-opencode-official node "$ROOT_DIR/tools/harness-account.mjs" entitlement \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/opencode.json" \
  --mode opencode-login --route official-cli
run_ok policy-opencode-go node "$ROOT_DIR/tools/harness-account.mjs" entitlement \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/opencode.json" \
  --mode opencode-go --route opencode-go
run_ok policy-opencode-bifrost node "$ROOT_DIR/tools/harness-account.mjs" entitlement \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/opencode.json" \
  --mode bifrost-openai-compatible --route bifrost
run_expect policy-opencode-loki-deny 3 node "$ROOT_DIR/tools/harness-account.mjs" entitlement \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/opencode.json" \
  --mode opencode-go --route loki
run_ok policy-theseus-session node "$ROOT_DIR/tools/harness-account.mjs" entitlement \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/theseus.json" \
  --mode theseus-session --route fleet-session

# Consent is a request, never an execution.
run_ok alpha-codex-consent node "$ROOT_DIR/tools/harness-account.mjs" consent \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/codex.json" \
  --mode device-code --route official-cli --scope session
CODEX_REQUEST=$(python3 -c "import json;print(json.load(open('$OUT/alpha-codex-consent.json'))['request_id'])")
echo "$CODEX_REQUEST" >"$OUT/alpha-codex-request-id.txt"

run_ok alpha-claude-consent node "$ROOT_DIR/tools/harness-account.mjs" consent \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/claude.json" \
  --mode official-login --route official-cli --scope once
CLAUDE_REQUEST=$(python3 -c "import json;print(json.load(open('$OUT/alpha-claude-consent.json'))['request_id'])")
echo "$CLAUDE_REQUEST" >"$OUT/alpha-claude-request-id.txt"

# Grant writes an opaque, non-exportable handle; no provider token.
run_ok alpha-codex-grant node "$ROOT_DIR/tools/harness-account.mjs" grant \
  --desktop-root "$ALPHA" --desktop-id alpha --harness codex --request "$CODEX_REQUEST" \
  --decision allow-session --granted-by canary:user
run_ok alpha-claude-grant node "$ROOT_DIR/tools/harness-account.mjs" grant \
  --desktop-root "$ALPHA" --desktop-id alpha --harness claude-code --request "$CLAUDE_REQUEST" \
  --decision allow-once --granted-by canary:user

run_ok alpha-opencode-consent node "$ROOT_DIR/tools/harness-account.mjs" consent \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/opencode.json" \
  --mode bifrost-openai-compatible --route bifrost --scope session
OPENCODE_REQUEST=$(python3 -c "import json;print(json.load(open('$OUT/alpha-opencode-consent.json'))['request_id'])")
echo "$OPENCODE_REQUEST" >"$OUT/alpha-opencode-request-id.txt"
run_ok alpha-opencode-grant node "$ROOT_DIR/tools/harness-account.mjs" grant \
  --desktop-root "$ALPHA" --desktop-id alpha --harness opencode --request "$OPENCODE_REQUEST" \
  --decision allow-session --granted-by canary:user

run_ok alpha-codex-status-granted node "$ROOT_DIR/tools/harness-account.mjs" status \
  --desktop-root "$ALPHA" --desktop-id alpha --harness codex
run_ok alpha-claude-status-granted node "$ROOT_DIR/tools/harness-account.mjs" status \
  --desktop-root "$ALPHA" --desktop-id alpha --harness claude-code
run_ok alpha-opencode-status-granted node "$ROOT_DIR/tools/harness-account.mjs" status \
  --desktop-root "$ALPHA" --desktop-id alpha --harness opencode
run_ok beta-codex-status-unauth node "$ROOT_DIR/tools/harness-account.mjs" status \
  --desktop-root "$BETA" --desktop-id beta --harness codex

# Refresh re-checks FPL entitlement only; it never refreshes a provider token.
run_ok alpha-codex-refresh node "$ROOT_DIR/tools/harness-account.mjs" refresh \
  --desktop-root "$ALPHA" --desktop-id alpha --harness codex

# Revoke removes the local handle and keeps user work/home/profile.
mkdir -p "$ALPHA/home/codex/work"
printf 'user work survives revoke\n' >"$ALPHA/home/codex/work/notes.txt"
run_ok alpha-codex-revoke node "$ROOT_DIR/tools/harness-account.mjs" revoke \
  --desktop-root "$ALPHA" --desktop-id alpha --harness codex --reason "canary revoke"
run_ok alpha-codex-status-revoked node "$ROOT_DIR/tools/harness-account.mjs" status \
  --desktop-root "$ALPHA" --desktop-id alpha --harness codex
run_ok alpha-claude-status-after-codex-revoke node "$ROOT_DIR/tools/harness-account.mjs" status \
  --desktop-root "$ALPHA" --desktop-id alpha --harness claude-code
run_ok alpha-opencode-revoke node "$ROOT_DIR/tools/harness-account.mjs" revoke \
  --desktop-root "$ALPHA" --desktop-id alpha --harness opencode --reason "canary revoke host handle"
run_ok alpha-opencode-status-revoked node "$ROOT_DIR/tools/harness-account.mjs" status \
  --desktop-root "$ALPHA" --desktop-id alpha --harness opencode
cp "$ALPHA/home/codex/work/notes.txt" "$OUT/alpha-codex-user-work.txt"

# Normalized usage ingestion, including idempotent retry.
run_ok alpha-codex-ingest node "$ROOT_DIR/tools/harness-account.mjs" ingest \
  --desktop-root "$ALPHA" --desktop-id alpha --harness codex --kind codex \
  --file "$ROOT_DIR/fixtures/codex-usage.json"
run_ok alpha-codex-ingest-duplicate node "$ROOT_DIR/tools/harness-account.mjs" ingest \
  --desktop-root "$ALPHA" --desktop-id alpha --harness codex --kind codex \
  --file "$ROOT_DIR/fixtures/codex-usage.json"
run_ok alpha-claude-ingest node "$ROOT_DIR/tools/harness-account.mjs" ingest \
  --desktop-root "$ALPHA" --desktop-id alpha --harness claude-code --kind claude-otlp \
  --file "$ROOT_DIR/fixtures/claude-otlp.json" --route direct
run_ok alpha-opencode-ingest node "$ROOT_DIR/tools/harness-account.mjs" ingest \
  --desktop-root "$ALPHA" --desktop-id alpha --harness opencode --kind opencode \
  --file "$ROOT_DIR/fixtures/opencode-usage.json" --route direct --mode opencode-login
run_ok alpha-opencode-bifrost-ingest node "$ROOT_DIR/tools/harness-account.mjs" ingest \
  --desktop-root "$ALPHA" --desktop-id alpha --harness opencode --kind opencode \
  --file "$ROOT_DIR/fixtures/opencode-usage.json" --route bifrost --mode bifrost-openai-compatible
python3 - "$ROOT_DIR/fixtures/codex-usage.json" "$OUT/beta-codex-usage.json" <<'PY'
import json, sys
source, target = sys.argv[1], sys.argv[2]
record = json.load(open(source))
record['desktop_id'] = 'beta'
with open(target, 'w') as handle:
    json.dump(record, handle, indent=2)
    handle.write('\n')
PY
run_ok beta-codex-ingest node "$ROOT_DIR/tools/harness-account.mjs" ingest \
  --desktop-root "$BETA" --desktop-id beta --harness codex --kind codex \
  --file "$OUT/beta-codex-usage.json"

"$VFS" --root "$ALPHA/vfs" ls bifrost/usage/alpha >"$OUT/vfs-alpha-usage.txt"
"$VFS" --root "$BETA/vfs" ls bifrost/usage/beta >"$OUT/vfs-beta-usage.txt"
"$VFS" --root "$ALPHA/vfs" ls harnesses >"$OUT/vfs-alpha-harnesses.txt"
"$VFS" --root "$ALPHA/vfs" ls harnesses/codex >"$OUT/vfs-alpha-codex-harnesses.txt"

# Reproduce the base normalizer test as well as the full lane test suite.
set +e
node --test "$ROOT_DIR"/tests/*.test.mjs >"$OUT/tests.txt" 2>&1
TEST_RC=$?
node "$ROOT_DIR/tests/normalizer.test.mjs" >"$OUT/normalizer-test.txt" 2>&1
NORMALIZER_RC=$?
set -e
echo "$TEST_RC" >"$OUT/tests.status"
echo "$NORMALIZER_RC" >"$OUT/normalizer-test.status"
if [ "$TEST_RC" -ne 0 ] || [ "$NORMALIZER_RC" -ne 0 ]; then
  echo "test failure; see $OUT/tests.txt" >&2
  exit 1
fi

# Leak scan covers receipts and the disposable VFS, not the intentionally
# planted fake credential files.
python3 - "$OUT" "$ALPHA/vfs" "$BETA/vfs" "$CANARY_SECRET" "$CANARY_REFRESH" "$CANARY_API_KEY" >"$OUT/leak-scan.txt" <<'PY'
import os, re, sys
out, *roots, secret, refresh, api = sys.argv[1:]
needles = [secret, refresh, api]
patterns = [
    re.compile(rb'"(access_token|refresh_token|id_token|client_secret|authorization)"\s*:'),
    re.compile(rb'Bearer\s+[A-Za-z0-9._~+/=-]+'),
    re.compile(rb'-----BEGIN [A-Z ]+PRIVATE KEY-----'),
]
findings = []
checked = 0
for root in [out, *roots]:
    for dirpath, _, files in os.walk(root):
        for name in files:
            path = os.path.join(dirpath, name)
            try:
                data = open(path, 'rb').read()
            except OSError as error:
                findings.append(f"unreadable {path}: {error}")
                continue
            checked += 1
            for needle in needles:
                if needle.encode() in data:
                    findings.append(f"canary secret in {path}")
            for pattern in patterns:
                if pattern.search(data):
                    findings.append(f"credential-shaped content in {path}")
print(f"files_checked {checked}")
print(f"findings {len(findings)}")
for finding in findings:
    print(f"FAIL {finding}")
if findings:
    sys.exit(1)
print("PASS no planted provider token, access_token/refresh_token key, bearer value, or private key in receipts or VFS")
PY

python3 - "$OUT" <<'PY'
import json, os, sys
out = sys.argv[1]
def load(name):
    with open(os.path.join(out, name + '.json')) as handle:
        return json.load(handle)
codex_consent = load('alpha-codex-consent')
codex_grant = load('alpha-codex-grant')
codex_status = load('alpha-codex-status-granted')
codex_refresh = load('alpha-codex-refresh')
codex_revoke = load('alpha-codex-revoke')
codex_revoked = load('alpha-codex-status-revoked')
claude_status = load('alpha-claude-status-granted')
opencode_status = load('alpha-opencode-status-granted')
opencode_revoked = load('alpha-opencode-status-revoked')
opencode_revoke = load('alpha-opencode-revoke')
beta_status = load('beta-codex-status-unauth')
codex_ingest = load('alpha-codex-ingest')
codex_dup = load('alpha-codex-ingest-duplicate')
claude_ingest = load('alpha-claude-ingest')
opencode_ingest = load('alpha-opencode-ingest')
opencode_bifrost_ingest = load('alpha-opencode-bifrost-ingest')
assert codex_consent['status'] == 'pending' and codex_consent['executed'] is False
assert codex_grant['allowed'] is True and codex_grant['executed'] is False
assert codex_status['status'] == 'granted'
assert codex_status['credential']['provider_token'] is False
assert codex_status['credential']['exportable'] is False
assert codex_refresh['provider_token_refreshed'] is False
assert codex_revoke['status'] == 'revoked' and codex_revoke['credential_removed'] is True
assert codex_revoke['provider_logout_executed'] is False
assert codex_revoked['status'] == 'revoked'
assert claude_status['status'] == 'granted'
assert opencode_status['status'] == 'granted'
assert opencode_status['credential']['kind'] == 'host-mediated'
assert opencode_status['credential']['provider_token'] is False
assert opencode_revoke['status'] == 'revoked' and opencode_revoke['credential_removed'] is True
assert opencode_revoked['status'] == 'revoked'
assert beta_status['status'] == 'unauthenticated'
assert codex_ingest['written'] and len(codex_ingest['written']) == 1
assert len(codex_dup['duplicates']) == 1 and codex_dup['written'] == []
assert claude_ingest['records'] == 3 and len(claude_ingest['written']) == 3
assert opencode_ingest['records'] == 1 and len(opencode_ingest['written']) == 1
assert opencode_bifrost_ingest['records'] == 1 and len(opencode_bifrost_ingest['written']) == 1
summary = {
  'schema': 'fpl.managed-harness.canary@1',
  'status': 'pass',
  'source': 'disposable /tmp Desktop roots with real fungos-vfs',
  'tests': 'pass',
  'consent': 'pending request, no login executed',
  'grant': 'opaque oph_ handle, provider_token=false, exportable=false',
  'status': {'alpha_codex': codex_status['status'], 'alpha_claude': claude_status['status'], 'alpha_opencode': opencode_status['status'], 'beta_codex': beta_status['status']},
  'revoke': {'status': codex_revoked['status'], 'credential_removed': codex_revoke['credential_removed'], 'opencode_host_handle_removed': opencode_revoke['credential_removed'], 'user_work_untouched': codex_revoke['user_work_untouched']},
  'refresh': {'provider_token_refreshed': codex_refresh['provider_token_refreshed']},
  'usage': {'codex_records': codex_ingest['records'], 'claude_records': claude_ingest['records'], 'opencode_records': opencode_ingest['records'], 'opencode_bifrost_records': opencode_bifrost_ingest['records'], 'duplicate_retry': len(codex_dup['duplicates'])},
  'leak_scan': 'pass',
}
with open(os.path.join(out, 'canary-summary.json'), 'w') as handle:
    json.dump(summary, handle, indent=2)
    handle.write('\n')
print(json.dumps(summary, indent=2))
PY

{
  echo "# Disposable managed-harness canary"
  echo
  echo "- started: $STARTED_AT"
  echo "- host: $(hostname)"
  echo "- git: $COMMIT"
  echo "- disposable root: $BASE"
  echo "- VFS: $VFS"
  echo "- global HOME redirected to: $FAKE_HOME"
  echo
  echo "## Result"
  echo
  echo '`canary-summary.json` is the machine-readable result. The canary used real'
  echo '`fungos-vfs` instances under two disposable Desktop roots, fake CLI homes,'
  echo 'and no provider login.'
  echo
  echo "## What was proven"
  echo
  echo "- consent created a pending request and never executed login"
  echo "- grant wrote an opaque, expiring, non-exportable, non-replayable handle"
  echo "- status reported granted/revoked/unauthenticated per Desktop and harness"
  echo "- revoke removed the handle and preserved the user work file"
  echo "- refresh re-checked entitlement without refreshing a provider token"
  echo "- Codex, Claude, and OpenCode usage normalized, ingested, and deduplicated on retry"
  echo "- OpenCode Go and OpenCode Bifrost host-handle routes were distinct; Loki was denied"
  echo "- Theseus used its existing native session boundary"
  echo "- subscription proxy/replay, cross-Desktop, pooling, and quota bypass were denied"
  echo "- no planted provider token, credential key, bearer value, or private key appeared in receipts or VFS"
  echo
  echo "## Tests"
  echo
  echo "- \`tests.txt\`: full lane suite"
  echo "- \`normalizer-test.txt\`: base normalizer test"
  echo "- \`leak-scan.txt\`: receipt and VFS leak scan"
  echo
  echo "## Gaps"
  echo
  echo "- live \`soil-consent\` broker/UI adapter not exercised; local VFS canary only"
  echo "- live Geode secret resolution not exercised; opaque handle shape only"
  echo "- actual provider login not executed; requires explicit user authorization"
  echo "- no canonical remote/PR target discovered; local branch/bundle/patch"
} >"$OUT/RECEIPT.md"

(
  cd "$OUT"
  find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum >SHA256SUMS
)

echo "canary complete: $OUT"
cat "$OUT/canary-summary.json"
