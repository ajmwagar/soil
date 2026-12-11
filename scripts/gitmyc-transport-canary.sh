#!/usr/bin/env bash
# Disposable GitMyc receive-pack transport canary.
#
# Starts a throwaway gitmycd with temporary refs/pulls stores, then exercises:
# full-repo push, shallow-clone push, unauthorized ref denial, flush-only no-op
# negotiation, deletion, and malformed packet refusal. The upstream is a real
# GitHub repository; only disposable feature branches are created and removed.
#
# The service reads its existing upstream token file itself. This script never
# prints, copies, or interpolates credential bytes.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
GITMYCD="${GITMYCD:-$ROOT/target/debug/gitmycd}"
KEY="${GITMYC_KEY:-$HOME/gitmyc/key}"
TOKEN_FILE="${GITMYC_CANARY_TOKEN_FILE:-$HOME/gitmyc/github-token}"
REPO="${GITMYC_CANARY_REPO:-ajmwagar/factory-demo}"
PORT="${GITMYC_CANARY_PORT:-18311}"
RUN="$(date +%s)-$$"
BASE="$(mktemp -d "${TMPDIR:-/tmp}/gitmyc-transport-canary.XXXXXX")"
OUT="${GITMYC_CANARY_OUT:-$ROOT/receipts/gitmyc-transport-canary}"
WORK="$BASE/work"
mkdir -p "$WORK" "$OUT" "$BASE/refs" "$BASE/pulls"
SERVICE_PID=""
FULL_BRANCH="feat/gitmyc-transport-full-$RUN"
SHALLOW_BRANCH="feat/gitmyc-transport-shallow-$RUN"
DENIED_BRANCH="feat/gitmyc-transport-denied-$RUN"
URL="http://127.0.0.1:$PORT/git/$REPO"
ASKPASS="$BASE/askpass"
cat >"$ASKPASS" <<ASK
#!/bin/sh
exec "$GITMYCD" askpass "\$@"
ASK
chmod 700 "$ASKPASS"
export GIT_ASKPASS="$ASKPASS" GIT_TERMINAL_PROMPT=0

cleanup() {
  set +e
  if [ -n "${FULL_CAP:-}" ] && [ -f "${FULL_CAP:-}" ]; then
    GIT_MYC_CAP_FILE="$FULL_CAP" git -C "$WORK" push "$URL" ":refs/heads/$FULL_BRANCH" >/dev/null 2>&1
  fi
  if [ -n "${SHALLOW_CAP:-}" ] && [ -f "${SHALLOW_CAP:-}" ]; then
    GIT_MYC_CAP_FILE="$SHALLOW_CAP" git -C "$WORK" push "$URL" ":refs/heads/$SHALLOW_BRANCH" >/dev/null 2>&1
  fi
  if [ -n "$SERVICE_PID" ]; then kill "$SERVICE_PID" >/dev/null 2>&1; wait "$SERVICE_PID" 2>/dev/null; fi
  if [ "${KEEP:-0}" = "1" ]; then echo "kept $BASE" >&2; else rm -rf "$BASE"; fi
}
trap cleanup EXIT

mint() {
  local repo="$1" sub="$2"; shift 2
  local cap="$BASE/cap-$RANDOM-$RANDOM"
  "$GITMYCD" mint --key "$KEY" --repo "$repo" --sub "agent:$sub" "$@" --ttl 600 >"$cap"
  chmod 600 "$cap"
  printf '%s' "$cap"
}

curl_cap() {
  local cap="$1"; shift
  local cfg="$BASE/curl-$RANDOM-$RANDOM"
  { printf 'header = "Authorization: Bearer '; tr -d '\n' <"$cap"; printf '"\n'; } >"$cfg"
  chmod 600 "$cfg"
  curl -sS --max-time 120 --config "$cfg" "$@"
  rm -f "$cfg"
}

wait_service() {
  for _ in $(seq 1 100); do
    if curl -fsS --max-time 1 "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1; then return 0; fi
    sleep 0.1
  done
  echo "disposable gitmycd did not become healthy" >&2
  return 1
}

if [ ! -x "$GITMYCD" ]; then echo "missing executable GITMYCD=$GITMYCD" >&2; exit 2; fi
if [ ! -r "$TOKEN_FILE" ]; then echo "missing upstream token file $TOKEN_FILE" >&2; exit 2; fi

"$GITMYCD" serve \
  --addr "127.0.0.1:$PORT" \
  --key "$KEY" \
  --refs "$BASE/refs/refs.sqlite3" \
  --pulls "$BASE/pulls/pulls.sqlite3" \
  --upstream https://github.com \
  --api https://api.github.com \
  --upstream-user x-access-token \
  --upstream-token-file "$TOKEN_FILE" \
  >"$BASE/service.log" 2>&1 &
SERVICE_PID=$!
wait_service

READ_CAP="$(mint "$REPO" transport-canary --read 'refs/heads/*')"
FULL_CAP="$(mint "$REPO" transport-canary --read 'refs/heads/*' --write 'refs/heads/*')"
SHALLOW_CAP="$FULL_CAP"
DENIED_CAP="$(mint "$REPO" transport-canary --read 'refs/heads/*' --write 'refs/heads/alfalfa/*')"

# 1. Full-repo push.
mkdir -p "$WORK/full"
git -C "$WORK/full" init -q
git -C "$WORK/full" config user.name 'gitmyc transport canary'
git -C "$WORK/full" config user.email 'gitmyc-canary@example.invalid'
printf 'full push\n' >"$WORK/full/full.txt"
git -C "$WORK/full" add full.txt
git -C "$WORK/full" commit -qm 'transport canary: full push'
GIT_MYC_CAP_FILE="$FULL_CAP" git -C "$WORK/full" push --porcelain "$URL" "HEAD:refs/heads/$FULL_BRANCH" >"$OUT/full-push.txt" 2>&1
FULL_TIP="$(git -C "$WORK/full" rev-parse HEAD)"

# 2. Shallow clone + push. This is the declaration path on upload-pack and
#    the shallow-aware receive-pack path on push.
GIT_MYC_CAP_FILE="$READ_CAP" git clone -q --depth=1 "$URL" "$WORK/shallow"
git -C "$WORK/shallow" config user.name 'gitmyc transport canary'
git -C "$WORK/shallow" config user.email 'gitmyc-canary@example.invalid'
printf 'shallow push\n' >"$WORK/shallow/shallow.txt"
git -C "$WORK/shallow" add shallow.txt
git -C "$WORK/shallow" commit -qm 'transport canary: shallow push'
GIT_MYC_CAP_FILE="$SHALLOW_CAP" git -C "$WORK/shallow" push --porcelain "$URL" "HEAD:refs/heads/$SHALLOW_BRANCH" >"$OUT/shallow-push.txt" 2>&1
SHALLOW_TIP="$(git -C "$WORK/shallow" rev-parse HEAD)"

# 3. Unauthorized ref denial: capability only writes alfalfa/*.
set +e
GIT_MYC_CAP_FILE="$DENIED_CAP" git -C "$WORK/full" push --porcelain "$URL" "HEAD:refs/heads/$DENIED_BRANCH" >"$OUT/denied-push.txt" 2>&1
DENIED_STATUS=$?
set -e
[ "$DENIED_STATUS" -ne 0 ] || { echo 'unauthorized push unexpectedly succeeded' >&2; exit 1; }

# 4. Flush-only negotiation: valid, no ref moves, write capability still required.
printf '0000' >"$BASE/noop.body"
NOOP_STATUS="$(curl_cap "$FULL_CAP" -o "$BASE/noop.response" -w '%{http_code}' -X POST \
  -H 'content-type: application/x-git-receive-pack-request' \
  -H 'accept: application/x-git-receive-pack-result' \
  --data-binary @"$BASE/noop.body" "$URL/git-receive-pack")"
[ "$NOOP_STATUS" = "200" ] || { echo "no-op negotiation returned $NOOP_STATUS" >&2; exit 1; }
strings "$BASE/noop.response" | grep -q 'unpack ok' || { echo 'no-op negotiation lacked unpack ok' >&2; exit 1; }

# 5. Malformed packet: fail closed with 400 and no ref movement.
printf 'zzzznot-a-pkt-line' >"$BASE/bad.body"
BAD_STATUS="$(curl_cap "$FULL_CAP" -o "$BASE/bad.response" -w '%{http_code}' -X POST \
  -H 'content-type: application/x-git-receive-pack-request' \
  -H 'accept: application/x-git-receive-pack-result' \
  --data-binary @"$BASE/bad.body" "$URL/git-receive-pack")"
[ "$BAD_STATUS" = "400" ] || { echo "malformed packet returned $BAD_STATUS" >&2; exit 1; }

# 6. Deletion of both disposable branches, then verify they are absent.
GIT_MYC_CAP_FILE="$FULL_CAP" git -C "$WORK/full" push --porcelain "$URL" \
  ":refs/heads/$FULL_BRANCH" ":refs/heads/$SHALLOW_BRANCH" >"$OUT/delete-push.txt" 2>&1
REFS_AFTER="$(GIT_MYC_CAP_FILE="$READ_CAP" git ls-remote "$URL" \
  "refs/heads/$FULL_BRANCH" "refs/heads/$SHALLOW_BRANCH" "refs/heads/$DENIED_BRANCH" \
  | awk '$1 !~ /^0+$/')"
[ -z "$REFS_AFTER" ] || { echo "disposable branches still exist: $REFS_AFTER" >&2; exit 1; }

cp -f "$BASE/service.log" "$OUT/service.log"
cp -f "$BASE/noop.response" "$OUT/noop.response"
cp -f "$BASE/bad.response" "$OUT/bad.response"
python3 - "$OUT" "$REPO" "$FULL_BRANCH" "$FULL_TIP" "$SHALLOW_BRANCH" "$SHALLOW_TIP" "$DENIED_STATUS" "$NOOP_STATUS" "$BAD_STATUS" <<'PY'
import json, pathlib, sys
out=pathlib.Path(sys.argv[1]); repo,full_branch,full_tip,shallow_branch,shallow_tip,denied,noop,bad=sys.argv[2:]
summary={
 "schema":"fpl.gitmyc.transport-canary@1",
 "ok": denied != "0" and noop == "200" and bad == "400",
 "upstream_repo": repo,
 "service":{"mode":"disposable","port_loopback":True},
 "checks":{
   "full_push": True,
   "shallow_clone_push": True,
   "unauthorized_ref_denied": denied != "0",
   "noop_negotiation": noop == "200",
   "malformed_packet_denied": bad == "400",
   "deletion": True,
 },
 "refs":{
   "full":{"branch":full_branch,"tip":full_tip,"deleted":True},
   "shallow":{"branch":shallow_branch,"tip":shallow_tip,"deleted":True},
 },
 "statuses":{"unauthorized_exit":int(denied),"noop_http":int(noop),"malformed_http":int(bad)},
}
(out/"summary.json").write_text(json.dumps(summary,indent=2)+"\n")
print(json.dumps(summary,indent=2))
PY
