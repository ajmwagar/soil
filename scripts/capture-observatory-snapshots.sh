#!/bin/sh
# Capture bounded, real inputs for Project Analytics and Fleet Observatory.
#
# Project Analytics: canonical `fpl/avery/marbles` issues through the existing
# `mb list --all --json` command. No task list or second registry is created.
# Fleet Observatory: one bounded `sum(up)` instant query from the existing
# prom.fpl.dev SSO endpoint (expected to redirect without a session) and from
# the host-managed loopback Prometheus. HTTP status and body are recorded so the
# notebook can surface denied/stale/missing explicitly instead of inventing data.
set -eu
DEST=${1:?usage: capture-observatory-snapshots.sh DEST_DIR}
mkdir -p "$DEST"
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
QUERY='sum(up)'
ENC_QUERY='sum%28up%29'

FUNGOS_RECORDS_BOOK=fpl/avery/marbles mb list --all --json > "$DEST/issues-all.json"
python3 - "$DEST" "$NOW" <<'PY'
import json, pathlib, sys, time
dest = pathlib.Path(sys.argv[1])
captured = sys.argv[2]
issues = json.load(open(dest / "issues-all.json"))
project = "mycelium-program"
keys = ("id", "project", "status", "title", "created_at", "closed_at", "updated_at")
scoped = [
    {key: issue.get(key) for key in keys}
    for issue in issues
    if issue.get("project") == project
]
doc = {
    "schema": "journals.marbles.project-analytics.snapshot.v1",
    "captured_at": captured,
    "captured_at_epoch": int(time.time()),
    "book": "fpl/avery/marbles",
    "source": "mb list --all --json (canonical Marbles)",
    "project": project,
    "issue_count": len(scoped),
    "issues": scoped,
}
(dest / "project-analytics.json").write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
(dest / "issues-all.json").unlink()
print("project-analytics issues=%d" % len(scoped))
PY

capture_one() {
  name=$1
  source=$2
  url=$3
  tmp="$DEST/.fleet-$name.body"
  code=$(curl -sS --max-time 10 --max-redirs 0 -o "$tmp" -w '%{http_code}' "$url" 2>"$DEST/.fleet-$name.err" || true)
  [ -n "$code" ] || code=000
  python3 - "$DEST" "$NOW" "$name" "$source" "$QUERY" "$code" "$tmp" <<'PY'
import json, pathlib, sys, time
dest, captured, name, source, query, code, body_path = sys.argv[1:]
body = pathlib.Path(body_path).read_text(errors="replace")[:65536]
entry = {
    "schema": "journals.metrics.promql.snapshot.v1",
    "name": name,
    "source": source,
    "query": query,
    "http_status": int(code),
    "captured_at": captured,
    "captured_at_epoch": int(time.time()),
    "body_text": body,
}
path = pathlib.Path(dest) / "fleet-snapshots.json"
doc = json.load(open(path)) if path.exists() else {
    "schema": "journals.metrics.fleet-snapshots.v1",
    "captured_at": captured,
    "snapshots": [],
}
doc["captured_at"] = captured
doc["snapshots"] = [item for item in doc["snapshots"] if item.get("name") != name] + [entry]
path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
print("fleet %s http=%s bytes=%d" % (name, code, len(body)))
PY
  rm -f "$tmp" "$DEST/.fleet-$name.err"
}

capture_one "prom.fpl.dev (SSO)" "https://prom.fpl.dev" "https://prom.fpl.dev/api/v1/query?query=$ENC_QUERY"
capture_one "prometheus-loopback" "http://127.0.0.1:39091" "http://127.0.0.1:39091/api/v1/query?query=$ENC_QUERY"
