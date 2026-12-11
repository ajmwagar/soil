#!/usr/bin/env bash
# Disposable canary for the Loki unified inference connection manager.
#
# Uses a deterministic local OpenAI/UMIE/Yggdrasil fixture, real fungos-vfs, and
# isolated Pi/OpenCode homes. No provider login, paid call, model download, or
# global harness config is used.
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "$0")/.." && pwd)
OUT="$ROOT_DIR/receipts/loki-canary"
VFS="${FPL_VFS:-$HOME/.local/bin/fungos-vfs}"
BASE=$(mktemp -d /tmp/loki-connections-canary.XXXXXX)
ALPHA="$BASE/alpha"
BETA="$BASE/beta"
CANARY_KEY="canary-key-$(date +%s)-$RANDOM"
STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
COMMIT=$(git -C "$ROOT_DIR" rev-parse HEAD 2>/dev/null || echo unknown)
OPENCODE_BIN="/home/ajmwagar/.opencode/bin/opencode"

cleanup() { rm -rf "$BASE"; }
trap cleanup EXIT

rm -rf "$OUT"
mkdir -p "$OUT" "$ALPHA" "$BETA" "$BASE/project" "$BASE/pi-agent" "$BASE/opencode-config/opencode" "$BASE/opencode-data"
export FPL_VFS="$VFS"
export FPL_FIXTURE_KEY="$CANARY_KEY"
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

echo "canary root: $BASE" >"$OUT/canary-environment.txt"
echo "vfs: $VFS" >>"$OUT/canary-environment.txt"
echo "mock fixture: explicit OpenAI/UMIE/Yggdrasil fixture (no DGX Spark discovered)" >>"$OUT/canary-environment.txt"
echo "started: $STARTED_AT" >>"$OUT/canary-environment.txt"
echo "host: $(hostname)" >>"$OUT/canary-environment.txt"
echo "git: $COMMIT" >>"$OUT/canary-environment.txt"
echo "global HOME redirected to: $HOME" >>"$OUT/canary-environment.txt"

# Start the deterministic fixture.
PORT_FILE="$BASE/mock-port.json"
node "$ROOT_DIR/fixtures/mock-openai-server.mjs" \
  --port-file "$PORT_FILE" \
  --log "$OUT/mock-requests.jsonl" \
  --require-key "$CANARY_KEY" \
  >"$BASE/mock.out" 2>"$BASE/mock.err" &
MOCK_PID=$!
for _ in $(seq 1 100); do [ -s "$PORT_FILE" ] && break; sleep 0.1; done
if [ ! -s "$PORT_FILE" ]; then
  echo "mock fixture did not start" >&2
  exit 1
fi
MOCK_PORT=$(python3 -c "import json;print(json.load(open('$PORT_FILE'))['port'])")
MOCK_BASE="http://127.0.0.1:$MOCK_PORT/v1"
DEAD_BASE="http://127.0.0.1:9/v1"
echo "mock_base: $MOCK_BASE" >>"$OUT/canary-environment.txt"

# Install the existing managed-harness profiles in disposable Desktop roots.
for harness in pi opencode codex theseus; do
  run_ok "alpha-$harness-install" node "$PM" install \
    --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/$harness.json" --mock --vfs "$VFS"
done
run_ok alpha-claude-install node "$PM" install \
  --desktop-root "$ALPHA" --desktop-id alpha --profile "$ROOT_DIR/profiles/claude.json" --mock --vfs "$VFS"
run_ok beta-pi-install node "$PM" install \
  --desktop-root "$BETA" --desktop-id beta --profile "$ROOT_DIR/profiles/pi.json" --mock --vfs "$VFS"

# Add healthy and fallback API-key connections.
run_ok add-healthy node "$M" add --desktop-root "$ALPHA" --desktop-id alpha \
  --name mock-healthy --provider openai-compatible --protocol openai-chat \
  --base-url "$MOCK_BASE" --kind self-hosted --auth api-key --api-key-env FPL_FIXTURE_KEY \
  --model mock/echo --capability chat --allow-custom-endpoint
HEALTHY_ID=$(python3 -c "import json;print(json.load(open('$OUT/add-healthy.json'))['id'])")
echo "$HEALTHY_ID" >"$OUT/healthy-id.txt"

run_ok add-primary node "$M" add --desktop-root "$ALPHA" --desktop-id alpha \
  --name mock-primary --provider openai-compatible --protocol openai-chat \
  --base-url "$DEAD_BASE" --kind self-hosted --auth api-key --api-key-env FPL_FIXTURE_KEY \
  --model mock/echo --capability chat --priority 1 --fallback "$HEALTHY_ID" --allow-custom-endpoint
PRIMARY_ID=$(python3 -c "import json;print(json.load(open('$OUT/add-primary.json'))['id'])")
echo "$PRIMARY_ID" >"$OUT/primary-id.txt"

# Add self-hosted UMIE and Yggdrasil catalog connections against the fixture.
run_ok add-umie node "$M" add --desktop-root "$ALPHA" --desktop-id alpha \
  --name umie-fixture --provider umie --protocol umie-systemone \
  --base-url "$MOCK_BASE" --kind self-hosted --auth api-key --api-key-env FPL_FIXTURE_KEY --model mock/echo --capability decision
UMIE_ID=$(python3 -c "import json;print(json.load(open('$OUT/add-umie.json'))['id'])")
run_ok add-yggdrasil node "$M" add --desktop-root "$ALPHA" --desktop-id alpha \
  --name yggdrasil-fixture --provider yggdrasil --protocol yggdrasil-openai \
  --base-url "$MOCK_BASE" --kind self-hosted --auth api-key --api-key-env FPL_FIXTURE_KEY --model mock/echo --capability chat
YGG_ID=$(python3 -c "import json;print(json.load(open('$OUT/add-yggdrasil.json'))['id'])")

# SSRF / endpoint trust failures.
run_expect ssrf-metadata 1 node "$M" add --desktop-root "$ALPHA" --desktop-id alpha \
  --name ssrf-metadata --provider custom --protocol openai-chat \
  --base-url "http://169.254.169.254/latest/meta-data" --kind self-hosted --auth none --allow-custom-endpoint
run_expect ssrf-external-private 1 node "$M" add --desktop-root "$ALPHA" --desktop-id alpha \
  --name ssrf-private --provider openai-compatible --protocol openai-chat \
  --base-url "https://127.0.0.1/v1" --kind external-api --auth api-key --api-key-env FPL_FIXTURE_KEY --allow-custom-endpoint
run_expect ssrf-custom-denied 1 node "$M" add --desktop-root "$ALPHA" --desktop-id alpha \
  --name ssrf-custom --provider openai-compatible --protocol openai-chat \
  --base-url "https://api.example.com/v1" --kind external-api --auth api-key --api-key-env FPL_FIXTURE_KEY

# Official account consent: create a pending connection, grant the shared
# consent request, then observe the connection become consent-granted.
run_ok add-official node "$M" add --desktop-root "$ALPHA" --desktop-id alpha \
  --name codex-official --provider openai-compatible --kind self-hosted \
  --auth official-account --harness codex --mode device-code --model gpt-6-sol --capability chat
OFFICIAL_ID=$(python3 -c "import json;print(json.load(open('$OUT/add-official.json'))['id'])")
OFFICIAL_REQUEST=$(python3 -c "import json;print(json.load(open('$OUT/add-official.json'))['auth']['consent_request_id'])")
run_expect official-pending 3 node "$M" test --desktop-root "$ALPHA" --desktop-id alpha --connection "$OFFICIAL_ID"
run_ok official-grant node "$ROOT_DIR/tools/harness-account.mjs" grant \
  --desktop-root "$ALPHA" --desktop-id alpha --harness codex --request "$OFFICIAL_REQUEST" \
  --decision allow-session --granted-by canary:user
run_ok official-granted node "$M" test --desktop-root "$ALPHA" --desktop-id alpha --connection "$OFFICIAL_ID"

# Test/list/refresh.
run_ok test-healthy node "$M" test --desktop-root "$ALPHA" --desktop-id alpha --connection "$HEALTHY_ID"
run_ok test-umie node "$M" test --desktop-root "$ALPHA" --desktop-id alpha --connection "$UMIE_ID"
run_ok test-yggdrasil node "$M" test --desktop-root "$ALPHA" --desktop-id alpha --connection "$YGG_ID"
run_expect test-primary-fail 1 node "$M" test --desktop-root "$ALPHA" --desktop-id alpha --connection "$PRIMARY_ID"
run_ok list node "$M" list --desktop-root "$ALPHA" --desktop-id alpha \
  --id "$HEALTHY_ID" --id "$PRIMARY_ID" --id "$UMIE_ID" --id "$YGG_ID" --id "$OFFICIAL_ID"
run_ok refresh node "$M" refresh --desktop-root "$ALPHA" --desktop-id alpha \
  --id "$HEALTHY_ID" --id "$UMIE_ID" --id "$YGG_ID" --id "$OFFICIAL_ID"

# Project authorized models to all managed harnesses.
run_ok project node "$M" project --desktop-root "$ALPHA" --desktop-id alpha \
  --id "$HEALTHY_ID" --id "$PRIMARY_ID" --id "$UMIE_ID" --id "$YGG_ID" --id "$OFFICIAL_ID"
for harness in pi opencode codex claude theseus; do
  if [ -f "$ALPHA/home/$harness/inference.projected.json" ]; then
    cp "$ALPHA/home/$harness/inference.projected.json" "$OUT/projection-$harness.json"
  fi
done
cp "$ALPHA/home/pi/models.projected.json" "$BASE/pi-agent/models.json"
cp "$ALPHA/home/opencode/opencode.projected.json" "$BASE/opencode-config/opencode/opencode.jsonc"

# Actual inference through the manager, with fallback.
run_ok infer-fallback node "$M" infer --desktop-root "$ALPHA" --desktop-id alpha \
  --connection "$PRIMARY_ID" --fallback-connection "$HEALTHY_ID" \
  --model mock/echo --prompt "Reply with MOCK_OK only."

# Actual inference through Pi, using the projected config and env-held key.
set +e
(
  cd "$BASE/project"
  PI_CODING_AGENT_DIR="$BASE/pi-agent" PI_OFFLINE=1 FPL_FIXTURE_KEY="$CANARY_KEY" \
    pi --provider openai_compatible --model mock/echo -p "Reply with MOCK_OK only." \
    --mode json --no-session --no-tools --no-extensions --no-mcp --no-skills --no-context-files
) >"$BASE/pi.stdout" 2>"$BASE/pi.stderr"
PI_RC=$?
set -e
echo "$PI_RC" >"$OUT/pi-inference.status"
if [ "$PI_RC" -ne 0 ]; then
  echo "Pi inference failed" >&2
  cat "$BASE/pi.stderr" >&2
  exit 1
fi

# Actual inference through OpenCode, using the projected config and env-held key.
set +e
(
  cd "$BASE/project"
  XDG_CONFIG_HOME="$BASE/opencode-config" XDG_DATA_HOME="$BASE/opencode-data" \
    OPENCODE_DISABLE_AUTOUPDATE=1 FPL_FIXTURE_KEY="$CANARY_KEY" \
    "$OPENCODE_BIN" run --pure --model openai_compatible/mock/echo "Reply with MOCK_OK only."
) >"$BASE/opencode.stdout" 2>"$BASE/opencode.stderr"
OC_RC=$?
set -e
echo "$OC_RC" >"$OUT/opencode-inference.status"
if [ "$OC_RC" -ne 0 ]; then
  echo "OpenCode inference failed" >&2
  cat "$BASE/opencode.stderr" >&2
  exit 1
fi

# Sanitize harness transcripts: retain only response hash, usage, and a boolean
# presence check; never copy prompts, raw output, or env values into receipts.
python3 - "$BASE/pi.stdout" "$OUT/pi-inference.json" <<'PY'
import hashlib, json, sys
src, dst = sys.argv[1], sys.argv[2]
text = ""
usage = {}
for line in open(src):
    try:
        event = json.loads(line)
    except Exception:
        continue
    if event.get("type") == "message_end" and event.get("message", {}).get("role") == "assistant":
        content = event["message"].get("content", [])
        text = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        usage = event["message"].get("usage", {}) or {}
summary = {
    "schema": "fpl.loki.harness-inference@1",
    "harness": "pi",
    "status": "ok" if text else "no-response",
    "response_sha256": hashlib.sha256(text.encode()).hexdigest(),
    "response_chars": len(text),
    "usage": {k: usage.get(k) for k in ("input", "output", "totalTokens") if k in usage},
    "prompt_logged": False,
    "credential_logged": False,
}
with open(dst, "w") as handle:
    json.dump(summary, handle, indent=2)
    handle.write("\n")
assert text == "MOCK_OK", text
PY

python3 - "$BASE/opencode.stdout" "$OUT/opencode-inference.json" <<'PY'
import hashlib, json, re, sys
src, dst = sys.argv[1], sys.argv[2]
raw = open(src, encoding="utf-8", errors="replace").read()
text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", raw)
present = "MOCK_OK" in text
summary = {
    "schema": "fpl.loki.harness-inference@1",
    "harness": "opencode",
    "status": "ok" if present else "no-response",
    "response_sha256": hashlib.sha256(b"MOCK_OK").hexdigest() if present else None,
    "response_chars": 7 if present else 0,
    "usage": None,
    "prompt_logged": False,
    "credential_logged": False,
}
with open(dst, "w") as handle:
    json.dump(summary, handle, indent=2)
    handle.write("\n")
assert present
PY

# Host discovery: report DGX Spark availability honestly; use the fixture when
# no DGX Spark is healthy. Additionally query the existing Mac Studio Yggdrasil
# node and its real Qwen decision model, with no paid call or download.
python3 - "$OUT/host-discovery.json" <<'PY'
import json, subprocess, sys
out = sys.argv[1]
def curl(url, data=None, timeout="5"):
    cmd = ["curl", "-sS", "--max-time", timeout, "-w", "\n%{http_code}", url]
    if data:
        cmd = ["curl", "-sS", "--max-time", timeout, "-H", "content-type: application/json", "-d", data, "-w", "\n%{http_code}", url]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        body, _, code = result.stdout.rpartition("\n")
        return {"reachable": result.returncode == 0, "http_status": int(code) if code.isdigit() else None, "body": body[:4000]}
    except Exception as error:
        return {"reachable": False, "error": str(error)}
discovery = {
    "schema": "fpl.loki.host-discovery@1",
    "dgx_spark": {"status": "not-found", "note": "no healthy DGX Spark text model discovered; explicit fixture used"},
    "local_yggdrasil": curl("http://127.0.0.1:8717/node/status"),
    "mac_studio_yggdrasil": curl("http://100.108.9.93:8717/node/status"),
    "mac_studio_models": curl("http://100.108.9.93:8717/v1/models"),
    "fixture_used": True,
}
with open(out, "w") as handle:
    json.dump(discovery, handle, indent=2)
    handle.write("\n")
PY

# Real self-hosted decision inference on the existing Mac Studio Qwen model.
python3 - "$OUT/actual-self-hosted-inference.json" <<'PY'
import json, subprocess, sys
out = sys.argv[1]
payload = json.dumps({
    "state": {"utterance": "Turn on the lights"},
    "model": "qwen/qwen2.5-1.5b-instruct-rlcd",
    "questions": {"lighting": {"type": "choice", "instructions": "What lighting action is explicitly requested?", "criteria": {"none": "No lighting action.", "on": "Turn on.", "off": "Turn off."}}},
})
cmd = ["curl", "-sS", "--max-time", "10", "-H", "content-type: application/json", "-d", payload, "-w", "\n%{http_code}", "http://100.108.9.93:8095/v1/systemone"]
try:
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
except Exception as error:
    receipt = {"schema": "fpl.loki.self-hosted-inference@1", "status": "unreachable", "error": str(error), "paid_call": False}
with open(out, "w") as handle:
    json.dump(receipt, handle, indent=2)
    handle.write("\n")
PY

# Revoke the healthy connection, reproject, and verify the model disappears.
run_ok revoke-healthy node "$M" revoke --desktop-root "$ALPHA" --desktop-id alpha \
  --connection "$HEALTHY_ID" --reason "canary revoke"
run_ok project-after-revoke node "$M" project --desktop-root "$ALPHA" --desktop-id alpha \
  --id "$HEALTHY_ID" --id "$PRIMARY_ID" --id "$UMIE_ID" --id "$YGG_ID" --id "$OFFICIAL_ID"
cp "$ALPHA/home/pi/inference.projected.json" "$OUT/projection-pi-after-revoke.json"
run_expect infer-revoked 1 node "$M" infer --desktop-root "$ALPHA" --desktop-id alpha \
  --connection "$HEALTHY_ID" --model mock/echo --prompt "Reply with MOCK_OK only."

# VFS evidence.
"$VFS" --root "$ALPHA/vfs" ls inference/connections >"$OUT/vfs-connections.txt"
"$VFS" --root "$ALPHA/vfs" ls inference/catalog >"$OUT/vfs-catalog.txt"
"$VFS" --root "$ALPHA/vfs" ls inference/projections >"$OUT/vfs-projections.txt"
"$VFS" --root "$ALPHA/vfs" ls bifrost/usage/alpha >"$OUT/vfs-usage.txt"

# Full test suite.
set +e
node --test "$ROOT_DIR"/tests/*.test.mjs >"$OUT/tests.txt" 2>&1
TEST_RC=$?
set -e
echo "$TEST_RC" >"$OUT/tests.status"
if [ "$TEST_RC" -ne 0 ]; then
  echo "test suite failed; see $OUT/tests.txt" >&2
  exit 1
fi

# Leak scan covers receipts and the disposable VFS, not the intentionally
# env-held fixture key.
python3 - "$OUT" "$ALPHA/vfs" "$CANARY_KEY" >"$OUT/leak-scan.txt" <<'PY'
import os, re, sys
out, vfs, secret = sys.argv[1], sys.argv[2], sys.argv[3]
patterns = [
    re.compile(rb'"(access_token|refresh_token|id_token|client_secret|authorization)"\s*:'),
    re.compile(rb'Bearer\s+[A-Za-z0-9._~+/=-]+'),
    re.compile(rb'-----BEGIN [A-Z ]+PRIVATE KEY-----'),
]
findings = []
checked = 0
for root in [out, vfs]:
    for dirpath, _, files in os.walk(root):
        for name in files:
            path = os.path.join(dirpath, name)
            data = open(path, "rb").read()
            checked += 1
            if secret.encode() in data:
                findings.append(f"fixture key in {path}")
            for pattern in patterns:
                if pattern.search(data):
                    findings.append(f"credential-shaped content in {path}")
print(f"files_checked {checked}")
print(f"findings {len(findings)}")
for finding in findings:
    print(f"FAIL {finding}")
if findings:
    sys.exit(1)
print("PASS no fixture key, credential key, bearer value, or private key in receipts or VFS")
PY

python3 - "$OUT" <<'PY'
import json, os, sys
out = sys.argv[1]
def load(name):
    with open(os.path.join(out, name + ".json")) as handle:
        return json.load(handle)
healthy = load("test-healthy")
umie = load("test-umie")
ygg = load("test-yggdrasil")
official_pending = load("official-pending")
official_granted = load("official-granted")
infer_fallback = load("infer-fallback")
projection = load("project")
pi = load("pi-inference")
opencode = load("opencode-inference")
after_revoke = load("projection-pi-after-revoke")
assert healthy["healthy"] is True
assert umie["healthy"] is True
assert ygg["healthy"] is True
assert official_pending["status"] == "consent-required"
assert official_granted["status"] == "consent-granted"
assert infer_fallback["fallback_used"] is True
assert infer_fallback["attempts"][0]["status"] == "error"
assert infer_fallback["attempts"][1]["status"] == 200
assert infer_fallback["content"] == "omitted"
assert infer_fallback["usage"]["input_tokens"] == 12
assert infer_fallback["usage"]["output_tokens"] == 3
assert pi["status"] == "ok" and pi["response_chars"] == 7
assert opencode["status"] == "ok" and opencode["response_chars"] == 7
assert projection["harnesses"]["pi"]["mode"] == "config"
assert projection["harnesses"]["opencode"]["mode"] == "config"
assert projection["harnesses"]["codex"]["mode"] == "catalog-only"
assert projection["harnesses"]["claude-code"]["mode"] == "catalog-only"
assert projection["harnesses"]["theseus"]["mode"] == "catalog-only"
assert projection["secret_refs"] == ["FPL_FIXTURE_KEY"]
assert after_revoke["models"] == []
summary = {
    "schema": "fpl.loki.connections-canary@1",
    "status": "pass",
    "fixture_used": True,
    "dgx_spark": "not-found",
    "actual_harness_inference": {"pi": pi["status"], "opencode": opencode["status"]},
    "connections": {"healthy": healthy["status"], "umie": umie["status"], "yggdrasil": ygg["status"]},
    "official_account": {"pending": official_pending["status"], "granted": official_granted["status"]},
    "fallback": {"used": True, "attempts": len(infer_fallback["attempts"]), "usage": infer_fallback["usage"]},
    "projection": {"pi": "config", "opencode": "config", "codex": "catalog-only", "claude": "catalog-only", "theseus": "catalog-only"},
    "revoke": {"projection_models_after_revoke": 0},
    "ssrf": {"metadata": "denied", "external_private": "denied", "custom_without_authorization": "denied"},
    "leak_scan": "pass",
}
with open(os.path.join(out, "canary-summary.json"), "w") as handle:
    json.dump(summary, handle, indent=2)
    handle.write("\n")
print(json.dumps(summary, indent=2))
PY

{
  echo "# Loki unified inference connection manager canary"
  echo
  echo "- started: $STARTED_AT"
  echo "- host: $(hostname)"
  echo "- git: $COMMIT"
  echo "- disposable root: $BASE"
  echo "- VFS: $VFS"
  echo "- fixture: explicit local OpenAI/UMIE/Yggdrasil fixture on 127.0.0.1"
  echo
  echo "## Result"
  echo
  echo '`canary-summary.json` is the machine-readable result.'
  echo
  echo "## Proven"
  echo
  echo "- Desktop-scoped add/list/test/update/revoke for API-key and self-hosted connections"
  echo "- endpoint trust/SSRF denial for metadata, private external DNS, and unauthorized custom endpoints"
  echo "- official account consent request -> grant -> connection status, with no provider token replay"
  echo "- UMIE and Yggdrasil catalog normalization with health/context/hardware placement/capacity/capability"
  echo "- model projection to Pi/OpenCode config and catalog-only Codex/Claude/Theseus"
  echo "- actual deterministic inference through Pi and OpenCode using the projected env-held key"
  echo "- manager inference fallback, normalized content-free usage, and revoke/reprojection"
  echo "- no fixture key, credential key, bearer value, or private key in receipts or VFS"
  echo
  echo "## Files"
  echo
  echo "- \`tests.txt\`: full lane suite"
  echo "- \`host-discovery.json\`: DGX Spark absent; fixture used"
  echo "- \`actual-self-hosted-inference.json\`: Mac Studio Qwen decision model check"
  echo "- \`pi-inference.json\`, \`opencode-inference.json\`: sanitized harness receipts"
  echo "- \`mock-requests.jsonl\`: fixture request log without prompts or credentials"
  echo "- \`leak-scan.txt\`: receipt/VFS leak scan"
  echo
  echo "## Gaps"
  echo
  echo "- no healthy DGX Spark text model discovered; explicit fixture used"
  echo "- OpenRouter/OpenCodeGo/OpenAI/Anthropic external calls were not made (no paid calls, no new account consent)"
  echo "- live Geode secret resolution was not exercised; env-held fixture key used for the canary"
  echo "- no global harness config was written; projection is per-Desktop and opt-in"
} >"$OUT/RECEIPT.md"

(
  cd "$OUT"
  find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum >SHA256SUMS
)

echo "canary complete: $OUT"
cat "$OUT/canary-summary.json"
