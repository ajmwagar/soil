#!/usr/bin/env bash
# Real Bifrost discovery canary using the existing authorized local Bifrost key.
# The key is read from its owner-controlled file, passed only through an env var
# to the discovery fetch, and never written to a receipt or command transcript.
set -euo pipefail
ROOT_DIR=$(cd "$(dirname "$0")/.." && pwd)
CODEX_WT=${FPL_CODEX_WORKTREE:-/home/ajmwagar/work/fpl-codex-spore-1209}
OUT="$ROOT_DIR/receipts/real-bifrost-canary"
VFS=${FPL_VFS:-$HOME/.local/bin/fungos-vfs}
LOAM=${FPL_LOAM:-/home/ajmwagar/loam-live-activation/target/release/loam}
KEY_FILE=${FPL_BIFROST_KEY_FILE:-$HOME/.jarvis/bifrost-key}
ACP=${FPL_CODEX_ACP:-/home/ajmwagar/.cache/agora-tmp-relocated/20261208/sqs/opt/acp/node_modules/.bin/codex-acp}
CODEX=${FPL_CODEX_CLI:-/home/ajmwagar/.cache/agora-tmp-relocated/20261208/sqs/opt/acp/node_modules/.bin/codex}
BASE=$(mktemp -d /tmp/fpl-real-bifrost.XXXXXX)
PORT=${FPL_CODEX_BRIDGE_PORT:-47953}
mkdir -p "$OUT" "$BASE/cas" "$BASE/alpha/vfs" "$BASE/specs"
cleanup() { [ -f "$BASE/bridge.pid" ] && kill "$(cat "$BASE/bridge.pid")" 2>/dev/null || true; }
trap cleanup EXIT
rm -f "$OUT"/*.json "$OUT"/*.txt "$OUT"/*.err "$OUT"/*.status "$OUT"/*.out 2>/dev/null || true
echo "$BASE" > "$OUT/base-path.txt"
[ -f "$KEY_FILE" ] || { echo '{"skipped":"no authorized Bifrost key file"}' > "$OUT/summary.json"; exit 0; }
KEY=$(cat "$KEY_FILE")

cat > "$BASE/specs/bifrost-real.json" <<'JSON'
{
  "id": "bifrost-real",
  "display_name": "Bifrost production/local",
  "kind": "self-hosted-bifrost",
  "protocol": "openai-chat",
  "base_url": "https://ai.fpl.dev/v1",
  "trust": { "allowed_hosts": ["ai.fpl.dev"] },
  "credential": { "handle": "geode://providers/bifrost-real", "kind": "host-mediated", "exportable": false, "replayable": false },
  "discovery": {
    "url": "https://ai.fpl.dev/v1/models",
    "token_env": "BIFROST_CANARY_TOKEN",
    "include_backends": ["yggdrasil/"],
    "include_protocols": ["openai-chat", "openai-responses"]
  },
  "models": [{ "id": "floor", "protocol": "openai-chat" }]
}
JSON

FUNGOS_VFS_CAS="$BASE/cas" node "$ROOT_DIR/tools/provider-catalog.mjs" add --vfs "$VFS" --root "$BASE/alpha/vfs" --desktop-id alpha --profile-dir "$ROOT_DIR/profiles" --spec "$BASE/specs/bifrost-real.json" > "$OUT/add.json" 2> "$OUT/add.err"
BIFROST_CANARY_TOKEN="$KEY" FUNGOS_VFS_CAS="$BASE/cas" node "$ROOT_DIR/tools/provider-catalog.mjs" discover --vfs "$VFS" --root "$BASE/alpha/vfs" --desktop-id alpha --profile-dir "$ROOT_DIR/profiles" --provider bifrost-real > "$OUT/discovery.json" 2> "$OUT/discovery.err"
FUNGOS_VFS_CAS="$BASE/cas" node "$ROOT_DIR/tools/provider-catalog.mjs" refresh --vfs "$VFS" --root "$BASE/alpha/vfs" --desktop-id alpha --profile-dir "$ROOT_DIR/profiles" > "$OUT/projection.json" 2> "$OUT/projection.err"
FUNGOS_VFS_CAS="$BASE/cas" "$VFS" --root "$BASE/alpha/vfs" get providers/alpha/projection.json > "$OUT/projection-vfs.json"
FUNGOS_VFS_CAS="$BASE/cas" node "$ROOT_DIR/tools/provider-catalog.mjs" status --vfs "$VFS" --root "$BASE/alpha/vfs" --desktop-id alpha --profile-dir "$ROOT_DIR/profiles" > "$OUT/status.json" 2> "$OUT/status.err"

# Install the Codex Spore into the same disposable Desktop with the real
# projection binding. This does not log in or start a provider.
node "$CODEX_WT/tools/codex-spore/fpl-codex-spore.mjs" install \
  --desktop-root "$BASE/alpha" --desktop-id alpha --cas "$BASE/cas" \
  --loam "$LOAM" --vfs "$VFS" --codex-acp "$ACP" --codex-cli "$CODEX" \
  --port "$PORT" --provider-projection "$OUT/projection-vfs.json" \
  --provider-projection-auto-restart > "$OUT/codex-install.json" 2> "$OUT/codex-install.err"

# Start the official adapter with the real projection. Because Bifrost currently
# advertises no Responses-capable local model, Codex must fail closed.
node "$CODEX_WT/tools/codex-spore/codex-acp-bridge.mjs" \
  --agent "$ACP" --codex-home "$BASE/alpha/home/codex" --port "$PORT" \
  --desktop-id alpha --receipts "$BASE/alpha/receipts/codex" \
  --projection "$OUT/projection-vfs.json" --projection-refresh-ms 200 \
  --projection-auto-restart > "$OUT/codex-bridge.out" 2> "$OUT/codex-bridge.err" &
echo $! > "$BASE/bridge.pid"
for _ in $(seq 1 120); do curl -fsS "http://127.0.0.1:$PORT/health" > "$OUT/codex-health.json" 2>/dev/null && break; sleep 0.1; done
kill "$(cat "$BASE/bridge.pid")" 2>/dev/null || true

python3 - "$OUT" <<'PY'
import json, pathlib, sys
out=pathlib.Path(sys.argv[1])
def load(name, default=None):
    try: return json.load(open(out/name))
    except Exception: return default
status=load('status.json',{})
projection=load('projection-vfs.json',{})
discovery=load('discovery.json',{})
health=load('codex-health.json',{})
codex=projection.get('harnesses',{}).get('codex',{})
opencode=projection.get('harnesses',{}).get('opencode',{})
providers=status.get('providers',[])
provider=providers[0] if providers else {}
summary={
  'schema':'fpl.real-bifrost-catalog-canary@1',
  'bifrost':{
    'provider':provider.get('id'),
    'health':provider.get('health'),
    'models_discovered':len(discovery.get('models',[])) if isinstance(discovery,dict) else None,
    'catalog_revision':projection.get('catalog_revision'),
    'projection_digest':projection.get('digest'),
  },
  'projection':{
    'codex_models':codex.get('models',[]),
    'codex_denied_reason':codex.get('denied_reason'),
    'opencode_models':opencode.get('models',[])[:20],
    'pi_denied_reason':projection.get('harnesses',{}).get('pi',{}).get('denied_reason'),
    'claude_denied_reason':projection.get('harnesses',{}).get('claude-code',{}).get('denied_reason'),
  },
  'codex':{
    'projection_status':health.get('projection',{}).get('status'),
    'projection_reason':health.get('projection',{}).get('reason'),
    'model':health.get('projection',{}).get('model'),
    'expected':'fail closed: Bifrost advertises chat/decision local models but no Responses-capable model',
  },
  'secret_material':'absent; key passed only through env to discovery, never stored',
}
(out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print(json.dumps(summary,indent=2))
PY
