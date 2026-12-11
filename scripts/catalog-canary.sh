#!/usr/bin/env bash
# Disposable Loki provider-catalog canary: real fungos-vfs, mock Bifrost only.
set -euo pipefail
ROOT_DIR=$(cd "$(dirname "$0")/.." && pwd)
OUT="$ROOT_DIR/receipts/catalog-canary"
VFS=${FPL_VFS:-$HOME/.local/bin/fungos-vfs}
BASE=$(mktemp -d /tmp/fpl-catalog-canary.XXXXXX)
PORT=${CATALOG_FIXTURE_PORT:-48941}
mkdir -p "$OUT" "$BASE/cas" "$BASE/alpha/vfs" "$BASE/specs"
cleanup() { [ -f "$BASE/fixture.pid" ] && kill "$(cat "$BASE/fixture.pid")" 2>/dev/null || true; }
trap cleanup EXIT
rm -f "$OUT"/*.json "$OUT"/*.txt "$OUT"/*.err "$OUT"/*.status 2>/dev/null || true
echo "$BASE" > "$OUT/base-path.txt"

CATALOG="node $ROOT_DIR/tools/provider-catalog.mjs"
profile_dir="$ROOT_DIR/profiles"
run_catalog() {
  local cmd="$1"; shift
  FUNGOS_VFS_CAS="$BASE/cas" $CATALOG "$cmd" --vfs "$VFS" --root "$BASE/alpha/vfs" --desktop-id alpha --profile-dir "$profile_dir" "$@"
}

node "$ROOT_DIR/fixtures/catalog-bifrost.mjs" > "$OUT/fixture.out" 2> "$OUT/fixture.err" &
echo $! > "$BASE/fixture.pid"
for _ in $(seq 1 50); do curl -fsS "http://127.0.0.1:$PORT/v1/models" > "$OUT/fixture-models.json" 2>/dev/null && break; sleep 0.1; done

cat > "$BASE/specs/openrouter.json" <<'JSON'
{
  "id": "openrouter",
  "display_name": "OpenRouter",
  "kind": "api-key",
  "protocol": "openai-chat",
  "base_url": "https://1.1.1.1/v1",
  "trust": { "allowed_hosts": ["1.1.1.1"] },
  "credential": { "handle": "geode://providers/openrouter", "kind": "host-mediated", "exportable": false, "replayable": false },
  "models": [{ "id": "openrouter/coder", "protocol": "openai-chat", "context_window": 128000, "max_output_tokens": 8192 }]
}
JSON
cat > "$BASE/specs/opencode-go.json" <<'JSON'
{
  "id": "opencode-go",
  "display_name": "OpenCode Go",
  "kind": "api-key",
  "protocol": "openai-chat",
  "base_url": "https://1.1.1.1/v1",
  "trust": { "allowed_hosts": ["1.1.1.1"] },
  "credential": { "handle": "geode://providers/opencode-go", "kind": "host-mediated", "exportable": false, "replayable": false },
  "models": [{ "id": "opencode-go/coder", "protocol": "openai-chat", "context_window": 128000 }]
}
JSON
cat > "$BASE/specs/custom-responses.json" <<'JSON'
{
  "id": "custom-responses",
  "display_name": "Custom Responses",
  "kind": "api-key",
  "protocol": "openai-responses",
  "base_url": "https://1.1.1.1/v1",
  "trust": { "allowed_hosts": ["1.1.1.1"] },
  "credential": { "handle": "geode://providers/custom-responses", "kind": "host-mediated", "exportable": false, "replayable": false },
  "models": [{ "id": "custom/agent", "protocol": "openai-responses", "context_window": 200000 }]
}
JSON
cat > "$BASE/specs/bifrost.json" <<JSON
{
  "id": "bifrost",
  "display_name": "Bifrost self-hosted",
  "kind": "self-hosted-bifrost",
  "protocol": "openai-chat",
  "base_url": "http://127.0.0.1:$PORT/v1",
  "trust": { "allow_private": true, "allowed_hosts": ["127.0.0.1"] },
  "credential": { "handle": "geode://fungos/bifrost/local-key", "kind": "host-mediated", "exportable": false, "replayable": false },
  "discovery": { "url": "http://127.0.0.1:$PORT/v1/models" },
  "models": [{ "id": "floor", "protocol": "openai-chat" }]
}
JSON

for spec in openrouter opencode-go custom-responses bifrost; do
  run_catalog add --spec "$BASE/specs/$spec.json" > "$OUT/add-$spec.json" 2> "$OUT/add-$spec.err"
done
run_catalog refresh --discover > "$OUT/projection-initial.json" 2> "$OUT/projection-initial.err"
run_catalog status > "$OUT/catalog-status.json" 2> "$OUT/catalog-status.err"

set +e
cat > "$BASE/specs/bad-http.json" <<'JSON'
{
  "id": "bad-http",
  "kind": "api-key",
  "protocol": "openai-chat",
  "base_url": "http://1.1.1.1/v1",
  "trust": { "allowed_hosts": ["1.1.1.1"] },
  "credential": { "handle": "geode://providers/bad", "kind": "host-mediated" },
  "models": [{ "id": "bad/chat", "protocol": "openai-chat" }]
}
JSON
run_catalog add --spec "$BASE/specs/bad-http.json" > "$OUT/trust-denied.out" 2> "$OUT/trust-denied.err"
echo $? > "$OUT/trust-denied.status"
set -e

cat > "$BASE/specs/custom-responses-v2.json" <<'JSON'
{
  "id": "custom-responses",
  "display_name": "Custom Responses v2",
  "kind": "api-key",
  "protocol": "openai-responses",
  "base_url": "https://1.1.1.1/v1",
  "trust": { "allowed_hosts": ["1.1.1.1"] },
  "credential": { "handle": "geode://providers/custom-responses", "kind": "host-mediated", "exportable": false, "replayable": false },
  "models": [{ "id": "custom/agent-v2", "protocol": "openai-responses", "context_window": 262144 }]
}
JSON
run_catalog add --spec "$BASE/specs/custom-responses-v2.json" > "$OUT/add-custom-v2.json" 2> "$OUT/add-custom-v2.err"
run_catalog refresh > "$OUT/projection-updated.json" 2> "$OUT/projection-updated.err"
run_catalog revoke --provider openrouter > "$OUT/revoke-openrouter.json" 2> "$OUT/revoke-openrouter.err"
run_catalog status > "$OUT/catalog-status-final.json" 2> "$OUT/catalog-status-final.err"

python3 - "$OUT" <<'PY'
import json, pathlib, sys
out=pathlib.Path(sys.argv[1])
def load(name, default=None):
    try: return json.load(open(out/name))
    except Exception: return default
initial=load("projection-initial.json",{})
updated=load("projection-updated.json",{})
final=load("revoke-openrouter.json",{}).get("projection",{})
status=load("catalog-status-final.json",{})
assert initial.get("schema")=="fpl.provider.projection.v1"
assert sorted(initial["harnesses"]["codex"]["models"]) == sorted(["custom/agent", "fpl/coder"]), initial["harnesses"]["codex"]["models"]
assert "fpl/local-chat" in initial["harnesses"]["opencode"]["models"]
assert "openrouter/coder" in initial["harnesses"]["opencode"]["models"]
assert "fpl/down" not in initial["harnesses"]["opencode"]["models"]
assert initial["harnesses"]["pi"]["entries"] == []
assert initial["harnesses"]["claude-code"]["entries"] == []
assert updated["catalog_revision"] > initial["catalog_revision"]
assert updated["digest"] != initial["digest"]
assert "custom/agent-v2" in updated["harnesses"]["codex"]["models"]
assert "custom/agent" not in updated["harnesses"]["codex"]["models"]
assert final["catalog_revision"] > updated["catalog_revision"]
assert not any(p.get("id")=="openrouter" for p in final["providers"])
assert "openrouter/coder" not in final["harnesses"]["opencode"]["models"]
assert open(out/"trust-denied.status").read().strip() != "0"
blob=json.dumps(initial)
assert "api_key" not in blob.lower() and "secret" not in blob.lower()
assert "geode://providers/openrouter" in blob
summary={
 "schema":"fpl.provider-catalog-canary@1",
 "initial":{
   "catalog_revision":initial.get("catalog_revision"),
   "digest":initial.get("digest"),
   "codex_models":initial["harnesses"]["codex"]["models"],
   "opencode_models":initial["harnesses"]["opencode"]["models"],
   "pi_denied":initial["harnesses"]["pi"]["denied_reason"],
   "claude_denied":initial["harnesses"]["claude-code"]["denied_reason"],
   "bifrost_metadata": next((e for e in initial["harnesses"]["codex"]["entries"] if e["model"]=="fpl/coder"), None),
 },
 "update":{
   "catalog_revision":updated.get("catalog_revision"),
   "digest":updated.get("digest"),
   "codex_models":updated["harnesses"]["codex"]["models"],
 },
 "revoke":{
   "catalog_revision":final.get("catalog_revision"),
   "providers":[p["id"] for p in final.get("providers",[])],
   "opencode_models":final["harnesses"]["opencode"]["models"],
 },
 "trust_negative_status":open(out/"trust-denied.status").read().strip(),
 "providers":status.get("providers"),
 "secret_material":"absent; only opaque handles",
}
(out/"summary.json").write_text(json.dumps(summary,indent=2)+"\n")
print(json.dumps(summary,indent=2))
PY
