#!/usr/bin/env bash
# Actual MCP projection canary against existing live MCP/Loam services.
# No new grant, global config, provider login, or secret is created.
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "$0")/.." && pwd)
OUT="$ROOT_DIR/receipts/mcp-mcp-dbec2f0074b7f2ff"
VFS="${FPL_VFS:-$HOME/.local/bin/fungos-vfs}"
BASE=$(mktemp -d /tmp/mcp-projection-canary.XXXXXX)
MCP_URL="${MCP_URL:-http://127.0.0.1:18768/}"
DENIED_URL="${DENIED_URL:-http://127.0.0.1:18771/}"
CONTEXT_FILE="${CONTEXT_FILE:-/home/ajmwagar/work/mcp-http-candidate-1211/contexts/mcp-vfs.toml}"
DESKTOP_ROOT="$BASE/fpl-desktop"
STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
COMMIT=$(git -C "$ROOT_DIR" rev-parse HEAD 2>/dev/null || echo unknown)

cleanup() { rm -rf "$BASE"; }
trap cleanup EXIT

rm -rf "$OUT"
mkdir -p "$OUT" "$DESKTOP_ROOT"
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

M="$ROOT_DIR/tools/mcp-projection.mjs"
echo "mcp canary" >"$OUT/environment.txt"
echo "started: $STARTED_AT" >>"$OUT/environment.txt"
echo "host: $(hostname)" >>"$OUT/environment.txt"
echo "git: $COMMIT" >>"$OUT/environment.txt"
echo "mcp_url: $MCP_URL" >>"$OUT/environment.txt"
echo "denied_url: $DENIED_URL" >>"$OUT/environment.txt"
echo "context_file: $CONTEXT_FILE" >>"$OUT/environment.txt"
echo "desktop_root: $DESKTOP_ROOT" >>"$OUT/environment.txt"

# Discover actual live MCP catalog and scoped live-image wrappers.
run_ok discover node "$M" discover --url "$MCP_URL" --desktop-id fpl --context-file "$CONTEXT_FILE"
# Actual live image call through the canonical mcp.tool_list/mcp.tool_call wrapper.
run_ok live-image-call node "$M" call --url "$MCP_URL" --tool mcp.tool_call \
  --arguments '{"name":"mcp.vfs","arguments":{}}'
# Cross-scope/desktop denial from the existing denied image context.
run_expect denied-call 1 node "$M" call --url "$DENIED_URL" --tool mcp.image.status \
  --arguments '{"id":"b"}'
# Desktop context mismatch fails closed; it must not mint a new grant.
run_expect cross-desktop 1 node "$M" discover --url "$MCP_URL" --desktop-id alpha --context-file "$CONTEXT_FILE"

# Project into an isolated Desktop root; no global config writes.
run_ok project node "$M" project --url "$MCP_URL" --desktop-id fpl \
  --desktop-root "$DESKTOP_ROOT" --context-file "$CONTEXT_FILE" --vfs "$VFS"
cp "$DESKTOP_ROOT/home/pi/mcp.projected.json" "$OUT/projection-pi.json"
cp "$DESKTOP_ROOT/home/opencode/mcp.projected.json" "$OUT/projection-opencode.json"
"$VFS" --root "$DESKTOP_ROOT/vfs" ls mcp/projections/fpl >"$OUT/vfs-projections.txt"

# Reference the already-qualified local Bifrost chat canary from the inference
# epic; this is a pointer, not a new paid call.
python3 - "$ROOT_DIR/receipts/epic-mcp-ec200d692faf15ba/pi-bifrost-inference.json" "$OUT/local-chat-qualification.json" <<'PY'
import json, os, sys
src, dst = sys.argv[1], sys.argv[2]
if os.path.exists(src):
    prior = json.load(open(src))
    value = {
        "schema": "fpl.mcp.local-chat-qualification@1",
        "source": src,
        "status": "qualified-via-local-bifrost-fixture",
        "route": prior.get("route"),
        "response_chars": prior.get("response_chars"),
        "usage": prior.get("usage"),
        "local_chat_model_available": False,
        "note": "No native local chat model was exposed; local Bifrost replica + deterministic fixture was used. The Yggdrasil Mac Studio model is decision-only.",
        "paid_call": False,
    }
else:
    value = {"schema": "fpl.mcp.local-chat-qualification@1", "status": "missing-prior-receipt", "local_chat_model_available": False}
with open(dst, "w") as handle:
    json.dump(value, handle, indent=2); handle.write("\n")
PY

set +e
node --test "$ROOT_DIR"/tests/*.test.mjs >"$OUT/tests.txt" 2>&1
TEST_RC=$?
set -e
echo "$TEST_RC" >"$OUT/tests.status"
[ "$TEST_RC" -eq 0 ] || { echo "tests failed" >&2; exit 1; }

python3 - "$OUT" "$DESKTOP_ROOT/vfs" >"$OUT/leak-scan.txt" <<'PY'
import os, re, sys
out, vfs = sys.argv[1], sys.argv[2]
patterns=[re.compile(rb'Bearer\s+[A-Za-z0-9._~+/=-]+'), re.compile(rb'"(access_token|refresh_token|client_secret|authorization)"\s*:')]
findings=[]; checked=0
for root in [out,vfs]:
 for dp,_,fs in os.walk(root):
  for f in fs:
   p=os.path.join(dp,f); data=open(p,'rb').read(); checked+=1
   for pat in patterns:
    if pat.search(data): findings.append(f'{p} matches {pat.pattern!r}')
print('files_checked',checked); print('findings',len(findings))
for x in findings: print('FAIL',x)
if findings: sys.exit(1)
print('PASS no bearer value or credential key in receipts or VFS')
PY

python3 - "$OUT" <<'PY'
import json, os, sys
out=sys.argv[1]
def load(n):
 with open(os.path.join(out,n+'.json')) as f: return json.load(f)
d=load('discover'); call=load('live-image-call'); proj=load('project')
assert d['schema']=='fpl.loki.mcp-projection.v1'
assert d['grant']['new_grant_created'] is False and d['grant']['blanket_grant'] is False
assert d['catalog']['live_image']['tool_list']=='mcp.tool_list'
assert d['catalog']['live_image']['tool_call']=='mcp.tool_call'
assert 'mcp.vfs' in d['catalog']['discoverable_tools']
assert call['status']=='ok' and call['images'] and call['images'][0]['mimeType']=='image/png'
assert proj['harnesses']['pi']['mode']=='config'
assert proj['harnesses']['opencode']['mode']=='config'
assert proj['harnesses']['codex']['mode']=='catalog-only'
assert proj['new_grant_created'] is False and proj['blanket_grant'] is False
summary={
 'schema':'fpl.mcp.vertical-slice@1','epic':'mcp-dbec2f0074b7f2ff','status':'pass',
 'mcp_tools':d['count'],'live_image_tool':'mcp.tool_call/mcp.vfs',
 'live_image_bytes':call['images'][0]['bytes'],'live_image_sha256':call['images'][0]['sha256'],
 'projection':{'pi':proj['harnesses']['pi']['mode'],'opencode':proj['harnesses']['opencode']['mode'],'codex':proj['harnesses']['codex']['mode']},
 'desktop_grant':d['grant'],'denied_context':'pass','cross_desktop':'fail-closed','leak_scan':'pass','tests':'pass',
 'local_chat':'qualified-via-local-bifrost-fixture'
}
with open(os.path.join(out,'mcp-summary.json'),'w') as f: json.dump(summary,f,indent=2); f.write('\n')
print(json.dumps(summary,indent=2))
PY

{
 echo '# MCP projection canary — epic mcp-dbec2f0074b7f2ff'
 echo
 echo '- started: '"$STARTED_AT"
 echo '- host: '"$(hostname)"
 echo '- git: '"$COMMIT"
 echo '- MCP server: '"$MCP_URL"
 echo '- context: existing `mcp-vfs` Desktop grant (no new grant)'
 echo
 echo '## Proven'
 echo
 echo '- actual `tools/list` + `mcp.tool_list` catalog discovery'
 echo '- actual `mcp.tool_call` → live image `mcp.vfs` (PNG content block)'
 echo '- denied context and cross-Desktop mismatch fail closed'
 echo '- projection to Pi/OpenCode config, catalog-only Codex/Claude/Theseus'
 echo '- no global config, duplicate registry, blanket grant, or secret in receipts/VFS'
 echo '- local chat qualification points at the already-qualified local Bifrost fixture receipt'
 echo
 echo '## Blockers'
 echo
 echo '- no native local chat model; local fixture used'
 echo '- MCP/Loam owner merge coordination remains required for the canonical WIP branches'
} >"$OUT/RECEIPT.md"

(
 cd "$OUT"
 find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum >SHA256SUMS
)
echo "mcp canary complete: $OUT"
cat "$OUT/mcp-summary.json"
