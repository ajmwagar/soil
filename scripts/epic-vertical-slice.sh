#!/usr/bin/env bash
# Epic mcp-ec200d692faf15ba vertical slice:
# Desktop install -> provider registration/discovery -> Bifrost -> managed Pi
# -> real task -> usage -> revocation/isolation.
#
# Local authorized route: disposable local Bifrost replica + deterministic local
# model fixture. Hosted route: existing Pi/opencode-go credential already
# authorized for this session; only a tiny real coding task is executed.
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "$0")/.." && pwd)
OUT="$ROOT_DIR/receipts/epic-mcp-ec200d692faf15ba"
VFS="${FPL_VFS:-$HOME/.local/bin/fungos-vfs}"
BASE=$(mktemp -d /tmp/fpl-epic-vertical.XXXXXX)
ALPHA="$BASE/alpha"
BETA="$BASE/beta"
CANARY_KEY="canary-fixture-$(date +%s)-$RANDOM"
BIFROST_USER_KEY="canary-bifrost-user-$(date +%s)-$RANDOM"
STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
COMMIT=$(git -C "$ROOT_DIR" rev-parse HEAD 2>/dev/null || echo unknown)
OPENCODE_BIN="/home/ajmwagar/.opencode/bin/opencode"
BIFROST_BIN="/home/ajmwagar/.local/bin/bifrost-replica"

cleanup() {
  kill "${BIFROST_PID:-}" "${MOCK_PID:-}" 2>/dev/null || true
  rm -rf "$BASE"
}
trap cleanup EXIT

rm -rf "$OUT"
mkdir -p "$OUT" "$ALPHA" "$BETA" "$BASE/project" "$BASE/real-task" "$BASE/pi-agent" "$BASE/opencode-config/opencode" "$BASE/opencode-data"
export FPL_VFS="$VFS"
export HOME="$BASE/fake-home"
mkdir -p "$HOME"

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

M="$ROOT_DIR/tools/loki-connections.mjs"
PM="$ROOT_DIR/tools/profile-manager.mjs"

echo "epic: mcp-ec200d692faf15ba" >"$OUT/epic-environment.txt"
echo "disposable root: $BASE" >>"$OUT/epic-environment.txt"
echo "VFS: $VFS" >>"$OUT/epic-environment.txt"
echo "started: $STARTED_AT" >>"$OUT/epic-environment.txt"
echo "host: $(hostname)" >>"$OUT/epic-environment.txt"
echo "git: $COMMIT" >>"$OUT/epic-environment.txt"
echo "global HOME redirected to: $HOME" >>"$OUT/epic-environment.txt"

# Start deterministic local model fixture.
PORT_FILE="$BASE/mock-port.json"
node "$ROOT_DIR/fixtures/mock-openai-server.mjs" \
  --port-file "$PORT_FILE" --log "$OUT/fixture-requests.jsonl" \
  --require-key "$CANARY_KEY" >"$BASE/mock.out" 2>"$BASE/mock.err" &
MOCK_PID=$!
for _ in $(seq 1 100); do [ -s "$PORT_FILE" ] && break; sleep 0.1; done
[ -s "$PORT_FILE" ] || { echo "fixture did not start" >&2; exit 1; }
MOCK_PORT=$(python3 -c "import json;print(json.load(open('$PORT_FILE'))['port'])")
MOCK_BASE="http://127.0.0.1:$MOCK_PORT/v1"

# Start disposable local Bifrost replica in front of the local fixture.
BIFROST_PORT=$(python3 - <<'PY'
import socket
s=socket.socket(); s.bind(('127.0.0.1',0)); print(s.getsockname()[1]); s.close()
PY
)
BIFROST_BASE="http://127.0.0.1:$BIFROST_PORT/v1"
cat >"$BASE/bifrost.toml" <<EOF
listen = "127.0.0.1:$BIFROST_PORT"
upstream_timeout_secs = 30
usage_log_path = "$BASE/bifrost-usage.jsonl"
[[backend]]
name = "fixture"
base_url = "$MOCK_BASE"
api_key_env = "FIXTURE_BACKEND_KEY"
models = ["mock/echo"]
timeout_secs = 30
[[user]]
name = "canary"
key = "$BIFROST_USER_KEY"
tokens_per_sec = 1000
burst = 100000
EOF
FIXTURE_BACKEND_KEY="$CANARY_KEY" "$BIFROST_BIN" "$BASE/bifrost.toml" >"$BASE/bifrost.out" 2>"$BASE/bifrost.err" &
BIFROST_PID=$!
for _ in $(seq 1 100); do
  if curl -fsS --max-time 1 "http://127.0.0.1:$BIFROST_PORT/health" >/dev/null 2>&1; then break; fi
  sleep 0.1
done
curl -fsS --max-time 3 "http://127.0.0.1:$BIFROST_PORT/health" >"$OUT/bifrost-health.json"
echo "mock_base: $MOCK_BASE" >>"$OUT/epic-environment.txt"
echo "bifrost_base: $BIFROST_BASE" >>"$OUT/epic-environment.txt"

# 1. Desktop install.
for harness in pi opencode codex theseus; do
  run_ok "alpha-$harness-install" node "$PM" install \
    --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/$harness.json" --mock --vfs "$VFS"
done
run_ok alpha-claude-install node "$PM" install \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/claude.json" --mock --vfs "$VFS"
run_ok beta-pi-install node "$PM" install \
  --desktop-root "$BETA" --desktop-id beta --profile "$ROOT_DIR/profiles/pi.json" --mock --vfs "$VFS"

# 2. Provider registration/discovery through Bifrost and real local Yggdrasil.
run_ok add-bifrost node "$M" add --desktop-root "$ALPHA" --desktop-id alpha \
  --name local-bifrost --provider bifrost --protocol openai-chat \
  --base-url "$BIFROST_BASE" --kind self-hosted --auth api-key --api-key-env BIFROST_USER_KEY \
  --model mock/echo --capability chat --allow-custom-endpoint
BIFROST_CONN=$(python3 -c "import json;print(json.load(open('$OUT/add-bifrost.json'))['id'])")
export BIFROST_USER_KEY
run_ok test-bifrost node "$M" test --desktop-root "$ALPHA" --desktop-id alpha --connection "$BIFROST_CONN"

run_ok add-yggdrasil-real node "$M" add --desktop-root "$ALPHA" --desktop-id alpha \
  --name yggdrasil-mac-studio --provider yggdrasil --protocol yggdrasil-openai \
  --base-url "http://100.108.9.93:8717/v1" --kind self-hosted --auth none \
  --model "qwen/qwen2.5-1.5b-instruct-rlcd" --capability decision
YGG_CONN=$(python3 -c "import json;print(json.load(open('$OUT/add-yggdrasil-real.json'))['id'])")
run_ok test-yggdrasil-real node "$M" test --desktop-root "$ALPHA" --desktop-id alpha --connection "$YGG_CONN"

# Hosted Bifrost discovery: health is public; model catalog needs an authorized
# key. Geode has the bifrost-client profile, but this host's store has no secret.
curl -sS --max-time 5 "http://100.70.187.127:4040/health" >"$OUT/hosted-bifrost-health.json" 2>"$OUT/hosted-bifrost-health.err" || true
set +e
curl -sS --max-time 5 -o "$OUT/hosted-bifrost-models.json" -w '%{http_code}' "http://100.70.187.127:4040/v1/models" >"$OUT/hosted-bifrost-models.status" 2>"$OUT/hosted-bifrost-models.err"
set -e
set +e
HOME=/home/ajmwagar /home/ajmwagar/.local/bin/geode exec --profile bifrost-client -- sh -c 'test -n "$BIFROST_CLIENT_KEY"' >"$OUT/geode-bifrost-client.out" 2>"$OUT/geode-bifrost-client.err"
GEODE_RC=$?
set -e
echo "$GEODE_RC" >"$OUT/geode-bifrost-client.status"

# 3. Project authorized catalog to managed harnesses.
run_ok project-before node "$M" project --desktop-root "$ALPHA" --desktop-id alpha \
  --id "$BIFROST_CONN" --id "$YGG_CONN"
cp "$ALPHA/home/pi/models.projected.json" "$BASE/pi-agent/models.json"
cp "$ALPHA/home/opencode/opencode.projected.json" "$BASE/opencode-config/opencode/opencode.jsonc"
cp "$ALPHA/home/pi/inference.projected.json" "$OUT/projection-pi-before.json"
cp "$ALPHA/home/theseus/inference.projected.json" "$OUT/projection-theseus-before.json"

# 4. Actual inference through Bifrost -> managed Pi.
set +e
(
  cd "$BASE/project"
  PI_CODING_AGENT_DIR="$BASE/pi-agent" PI_OFFLINE=1 BIFROST_USER_KEY="$BIFROST_USER_KEY" \
    pi --provider bifrost --model mock/echo -p "Reply with MOCK_OK only." \
    --mode json --no-session --no-tools --no-extensions --no-mcp --no-skills --no-context-files
) >"$BASE/pi-bifrost.stdout" 2>"$BASE/pi-bifrost.stderr"
PI_BIFROST_RC=$?
set -e
echo "$PI_BIFROST_RC" >"$OUT/pi-bifrost.status"
if [ "$PI_BIFROST_RC" -ne 0 ]; then
  echo "Pi through Bifrost failed" >&2
  cat "$BASE/pi-bifrost.stderr" >&2
  exit 1
fi

# 5. Actual inference through OpenCode -> local Bifrost.
set +e
(
  cd "$BASE/project"
  XDG_CONFIG_HOME="$BASE/opencode-config" XDG_DATA_HOME="$BASE/opencode-data" \
    OPENCODE_DISABLE_AUTOUPDATE=1 BIFROST_USER_KEY="$BIFROST_USER_KEY" \
    "$OPENCODE_BIN" run --pure --model bifrost/mock/echo "Reply with MOCK_OK only."
) >"$BASE/opencode-bifrost.stdout" 2>"$BASE/opencode-bifrost.stderr"
OC_RC=$?
set -e
echo "$OC_RC" >"$OUT/opencode-bifrost.status"
if [ "$OC_RC" -ne 0 ]; then
  echo "OpenCode through Bifrost failed" >&2
  cat "$BASE/opencode-bifrost.stderr" >&2
  exit 1
fi

# 6. Real coding task through the existing authorized Pi/opencode-go route.
# The credential stays in the existing Pi agent directory; it is not copied,
# printed, or written to a receipt.
set +e
(
  cd "$BASE/real-task"
  PI_CODING_AGENT_DIR=/home/ajmwagar/.pi/agent PI_OFFLINE=1 \
    pi --provider opencode-go --model deepseek-v4.1-flash \
    -p "Create a file named ROUTE_OK.txt in the current directory containing exactly ROUTE_OK on a single line. Do not do anything else." \
    --mode json --no-session --no-extensions --no-mcp --no-skills --no-context-files --approve
) >"$BASE/hosted-pi.stdout" 2>"$BASE/hosted-pi.stderr"
HOSTED_PI_RC=$?
set -e
echo "$HOSTED_PI_RC" >"$OUT/hosted-pi-real-task.status"
if [ "$HOSTED_PI_RC" -ne 0 ]; then
  echo "hosted Pi real task failed" >&2
  cat "$BASE/hosted-pi.stderr" >&2
  exit 1
fi
[ -f "$BASE/real-task/ROUTE_OK.txt" ] || { echo "real task did not create ROUTE_OK.txt" >&2; exit 1; }
cp "$BASE/real-task/ROUTE_OK.txt" "$OUT/hosted-pi-route-ok.txt"

# 7. Manager inference through Bifrost, with usage.
run_ok infer-bifrost node "$M" infer --desktop-root "$ALPHA" --desktop-id alpha \
  --connection "$BIFROST_CONN" --model mock/echo --prompt "Reply with MOCK_OK only."

# 8. Actual local self-hosted decision inference (Mac Studio Qwen).
python3 - "$OUT/actual-self-hosted-inference.json" <<'PY'
import json, subprocess, sys
out = sys.argv[1]
payload = json.dumps({
    "state": {"utterance": "Turn on the lights"},
    "model": "qwen/qwen2.5-1.5b-instruct-rlcd",
    "questions": {"lighting": {"type": "choice", "instructions": "What lighting action is explicitly requested?", "criteria": {"none": "No lighting action.", "on": "Turn on.", "off": "Turn off."}}},
})
cmd = ["curl", "-sS", "--max-time", "10", "-H", "content-type: application/json", "-d", payload, "-w", "\n%{http_code}", "http://100.108.9.93:8095/v1/systemone"]
result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
body, _, code = result.stdout.rpartition("\n")
parsed = json.loads(body) if body.strip().startswith("{") else None
receipt = {
    "schema": "fpl.loki.self-hosted-inference@1",
    "node": "averys-mac-studio",
    "model": "qwen/qwen2.5-1.5b-instruct-rlcd",
    "capability": "decision",
    "http_status": int(code) if code.isdigit() else None,
    "answer": parsed.get("answers") if parsed else None,
    "usage": parsed.get("usage") if parsed else None,
    "paid_call": False,
    "download": False,
    "prompt_logged": False,
}
with open(out, "w") as handle:
    json.dump(receipt, handle, indent=2)
    handle.write("\n")
PY

# 9. Usage receipts: sanitized harness inference + Bifrost usage log summary.
python3 - "$BASE/pi-bifrost.stdout" "$BASE/opencode-bifrost.stdout" "$BASE/hosted-pi.stdout" "$OUT/pi-bifrost-inference.json" "$OUT/opencode-bifrost-inference.json" "$OUT/hosted-pi-real-task.json" "$OUT/hosted-pi-route-ok.txt" <<'PY'
import hashlib, json, re, sys
pi_src, oc_src, hosted_src, pi_dst, oc_dst, hosted_dst, route_file = sys.argv[1:]
def pi_summary(src, dst, harness):
    text = ""
    usage = {}
    for line in open(src):
        try: event = json.loads(line)
        except Exception: continue
        if event.get("type") == "message_end" and event.get("message", {}).get("role") == "assistant":
            content = event["message"].get("content", [])
            part = "".join(p.get("text", "") for p in content if isinstance(p, dict))
            if part: text = part
            usage = event["message"].get("usage", {}) or {}
    summary = {
        "schema": "fpl.loki.harness-inference@1",
        "harness": harness,
        "route": "bifrost -> fixture" if harness == "pi" else "opencode -> bifrost -> fixture",
        "status": "ok" if text else "no-response",
        "response_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "response_chars": len(text),
        "usage": {k: usage.get(k) for k in ("input", "output", "totalTokens", "cacheRead", "cacheWrite") if k in usage},
        "prompt_logged": False,
        "credential_logged": False,
    }
    with open(dst, "w") as handle:
        json.dump(summary, handle, indent=2); handle.write("\n")
    assert text == "MOCK_OK", text
pi_summary(pi_src, pi_dst, "pi")
raw = open(oc_src, encoding="utf-8", errors="replace").read()
clean = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", raw)
present = "MOCK_OK" in clean
with open(oc_dst, "w") as handle:
    json.dump({
        "schema": "fpl.loki.harness-inference@1",
        "harness": "opencode",
        "route": "opencode -> bifrost -> fixture",
        "status": "ok" if present else "no-response",
        "response_sha256": hashlib.sha256(b"MOCK_OK").hexdigest() if present else None,
        "response_chars": 7 if present else 0,
        "usage": None,
        "prompt_logged": False,
        "credential_logged": False,
    }, handle, indent=2); handle.write("\n")
assert present

# Hosted Pi: aggregate usage only; no raw transcript, prompt, or response text.
total = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "cost_usd": 0.0}
last_text = ""
for line in open(hosted_src):
    try: event = json.loads(line)
    except Exception: continue
    message = event.get("message", {})
    if event.get("type") == "message_end" and message.get("role") == "assistant":
        usage = message.get("usage", {}) or {}
        for key in ("input", "output", "cacheRead", "cacheWrite"):
            total[key] += int(usage.get(key, 0) or 0)
        cost = usage.get("cost", {}) or {}
        total["cost_usd"] += float(cost.get("total", 0) or 0)
        content = message.get("content", [])
        text = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        if text: last_text = text
receipt = {
    "schema": "fpl.loki.harness-inference@1",
    "harness": "pi",
    "route": "existing-pi -> opencode-go",
    "task": "create ROUTE_OK.txt containing ROUTE_OK",
    "status": "ok",
    "file_created": True,
    "file_content": open(route_file).read().strip(),
    "response_sha256": hashlib.sha256(last_text.encode()).hexdigest(),
    "response_chars": len(last_text),
    "usage": total,
    "paid_call": True,
    "new_account_consent": False,
    "credential_source": "existing Pi agent auth (not copied or printed)",
    "prompt_logged": False,
    "credential_logged": False,
}
with open(hosted_dst, "w") as handle:
    json.dump(receipt, handle, indent=2); handle.write("\n")
PY

python3 - "$BASE/bifrost-usage.jsonl" "$OUT/bifrost-usage-summary.json" <<'PY'
import json, os, sys
src, dst = sys.argv[1], sys.argv[2]
events = 0
models = {}
tokens_in = 0
tokens_out = 0
if os.path.exists(src):
    for line in open(src):
        try: row = json.loads(line)
        except Exception: continue
        events += 1
        model = row.get("model") or row.get("model_id") or "unknown"
        models[model] = models.get(model, 0) + 1
        tokens_in += int(row.get("prompt_tokens", row.get("input_tokens", 0)) or 0)
        tokens_out += int(row.get("completion_tokens", row.get("output_tokens", 0)) or 0)
with open(dst, "w") as handle:
    json.dump({"schema":"fpl.bifrost.usage-summary@1","events":events,"models":models,"prompt_tokens":tokens_in,"completion_tokens":tokens_out,"content":"omitted"}, handle, indent=2); handle.write("\n")
PY

# 10. Revocation and reprojection.
run_ok revoke-bifrost node "$M" revoke --desktop-root "$ALPHA" --desktop-id alpha \
  --connection "$BIFROST_CONN" --reason "epic canary revoke"
run_ok project-after-revoke node "$M" project --desktop-root "$ALPHA" --desktop-id alpha \
  --id "$BIFROST_CONN" --id "$YGG_CONN"
cp "$ALPHA/home/pi/inference.projected.json" "$OUT/projection-pi-after-revoke.json"
run_expect infer-revoked 1 node "$M" infer --desktop-root "$ALPHA" --desktop-id alpha \
  --connection "$BIFROST_CONN" --model mock/echo --prompt "Reply with MOCK_OK only."

# 11. Desktop isolation: beta has no alpha connection and no projected model.
run_ok list-beta node "$M" list --desktop-root "$BETA" --desktop-id beta
run_ok project-beta node "$M" project --desktop-root "$BETA" --desktop-id beta
cp "$BETA/home/pi/inference.projected.json" "$OUT/projection-pi-beta.json"

# 12. Evidence listings and full tests.
"$VFS" --root "$ALPHA/vfs" ls inference/connections >"$OUT/vfs-alpha-connections.txt"
"$VFS" --root "$ALPHA/vfs" ls inference/catalog >"$OUT/vfs-alpha-catalog.txt"
"$VFS" --root "$ALPHA/vfs" ls bifrost/usage/alpha >"$OUT/vfs-alpha-usage.txt"
set +e
node --test "$ROOT_DIR"/tests/*.test.mjs >"$OUT/tests.txt" 2>&1
TEST_RC=$?
set -e
echo "$TEST_RC" >"$OUT/tests.status"
if [ "$TEST_RC" -ne 0 ]; then echo "tests failed" >&2; exit 1; fi

# 13. Leak scan over receipts and VFS; excludes the env-only keys.
python3 - "$OUT" "$ALPHA/vfs" "$BETA/vfs" "$CANARY_KEY" "$BIFROST_USER_KEY" >"$OUT/leak-scan.txt" <<'PY'
import os, re, sys
out, avfs, bvfs, fixture_key, bifrost_key = sys.argv[1:]
patterns = [
    re.compile(rb'"(access_token|refresh_token|id_token|client_secret|authorization)"\s*:'),
    re.compile(rb'Bearer\s+[A-Za-z0-9._~+/=-]+'),
    re.compile(rb'-----BEGIN [A-Z ]+PRIVATE KEY-----'),
]
findings=[]; checked=0
for root in [out, avfs, bvfs]:
    for dirpath, _, files in os.walk(root):
        for name in files:
            path=os.path.join(dirpath,name); data=open(path,'rb').read(); checked+=1
            for secret in (fixture_key, bifrost_key):
                if secret.encode() in data: findings.append(f"canary key in {path}")
            for pattern in patterns:
                if pattern.search(data): findings.append(f"credential-shaped content in {path}")
print(f"files_checked {checked}")
print(f"findings {len(findings)}")
for finding in findings: print("FAIL", finding)
if findings: sys.exit(1)
print("PASS no canary key, credential key, bearer value, or private key in receipts or VFS")
PY

# 14. Summary.
python3 - "$OUT" <<'PY'
import json, os, sys
out = sys.argv[1]
def load(name):
    with open(os.path.join(out, name + '.json')) as handle: return json.load(handle)
bifrost = load('test-bifrost')
ygg = load('test-yggdrasil-real')
pi_bifrost = load('pi-bifrost-inference')
opencode_bifrost = load('opencode-bifrost-inference')
hosted = load('hosted-pi-real-task')
infer = load('infer-bifrost')
after = load('projection-pi-after-revoke')
beta = load('projection-pi-beta')
beta_list = load('list-beta')
hosted_health = load('hosted-bifrost-health')
hosted_status = int(open(os.path.join(out, 'hosted-bifrost-models.status')).read().strip())
geode_status = int(open(os.path.join(out, 'geode-bifrost-client.status')).read().strip())
assert bifrost['healthy'] is True
assert ygg['healthy'] is True
assert pi_bifrost['status'] == 'ok' and pi_bifrost['response_chars'] == 7
assert opencode_bifrost['status'] == 'ok' and opencode_bifrost['response_chars'] == 7
assert hosted['status'] == 'ok' and hosted['file_content'] == 'ROUTE_OK'
assert infer['content'] == 'omitted' and infer['usage']['input_tokens'] == 12
assert after['models'] == []
assert beta['models'] == []
assert beta_list['connections'] == []
assert hosted_health.get('status') == 'ok'
assert hosted_status == 401
assert geode_status != 0
summary = {
    'schema': 'fpl.epic.vertical-slice@1',
    'epic': 'mcp-ec200d692faf15ba',
    'status': 'pass',
    'desktop_install': 'pass',
    'provider_registration_discovery': {'bifrost_local': bifrost['status'], 'yggdrasil_real': ygg['status']},
    'bifrost_local_route': 'pass',
    'managed_pi_bifrost': pi_bifrost['status'],
    'managed_opencode_bifrost': opencode_bifrost['status'],
    'real_task': {'route': hosted['route'], 'file': hosted['file_content'], 'status': hosted['status'], 'usage': hosted['usage']},
    'usage': {'manager_ingest': infer['usage']['ingest_id'], 'bifrost_summary': 'receipt'},
    'revocation': {'bifrost_projection_models_after_revoke': 0},
    'isolation': {'beta_connections': 0, 'beta_projection_models': 0},
    'hosted_bifrost': {'health': hosted_health.get('status'), 'models_http': hosted_status, 'authorized_key_via_geode': geode_status == 0},
    'leak_scan': 'pass',
    'tests': 'pass',
}
with open(os.path.join(out, 'epic-summary.json'), 'w') as handle:
    json.dump(summary, handle, indent=2); handle.write('\n')
print(json.dumps(summary, indent=2))
PY

{
  echo "# Epic mcp-ec200d692faf15ba vertical slice"
  echo
  echo "- started: $STARTED_AT"
  echo "- host: $(hostname)"
  echo "- git: $COMMIT"
  echo "- disposable root: $BASE"
  echo
  echo "## Chain"
  echo
  echo "Desktop install -> provider registration/discovery -> local Bifrost -> managed Pi -> real task -> usage -> revocation/isolation."
  echo
  echo "## Evidence"
  echo
  echo "- \`epic-summary.json\`: machine result"
  echo "- \`bifrost-health.json\`, \`test-bifrost.json\`: local Bifrost route"
  echo "- \`test-yggdrasil-real.json\`: real Mac Studio Yggdrasil discovery"
  echo "- \`pi-bifrost-inference.json\`, \`opencode-bifrost-inference.json\`: actual harness inference through Bifrost"
  echo "- \`hosted-pi-real-task.json\`, \`hosted-pi-route-ok.txt\`: real coding task through existing authorized Pi/opencode-go credential"
  echo "- \`infer-bifrost.json\`, \`bifrost-usage-summary.json\`: usage"
  echo "- \`projection-pi-after-revoke.json\`, \`list-beta.json\`: revocation/isolation"
  echo "- \`hosted-bifrost-*\`, \`geode-bifrost-client.*\`: hosted Bifrost/Geode blocker evidence"
  echo "- \`tests.txt\`, \`leak-scan.txt\`"
  echo
  echo "## Blockers"
  echo
  echo "- Hosted Bifrost model catalog returned 401; Geode bifrost-client lease is unavailable on this host."
  echo "- No DGX Spark text model was discovered; local fixture/Mac Studio models used."
  echo "- No new account consent; the real task used the already-authorized Pi/opencode-go credential."
} >"$OUT/RECEIPT.md"

(
  cd "$OUT"
  find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum >SHA256SUMS
)

echo "epic canary complete: $OUT"
cat "$OUT/epic-summary.json"
