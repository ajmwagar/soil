#!/usr/bin/env bash
# Existing Pulse invokes this wrapper; this file does not register a scheduler.
# Example (owner action, not automatic):
#   mycelium pulse add --schedule '*/5 * * * *' --id worktree-lifecycle \
#     --command "$PWD/scripts/worktree-lifecycle-pulse.sh" --write
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STATE="${WORKTREE_LIFECYCLE_STATE:?set WORKTREE_LIFECYCLE_STATE}"
INVENTORY="${WORKTREE_INVENTORY:?set WORKTREE_INVENTORY}"
OUT="${WORKTREE_LIFECYCLE_OUT:-$STATE.decision.json}"
exec node "$ROOT/tools/worktree-lifecycle.mjs" reconcile --state "$STATE" --inventory "$INVENTORY" ${WORKTREE_RECORDS_DB:+--records-db "$WORKTREE_RECORDS_DB"} ${WORKTREE_RECORDS_BOOK:+--book "$WORKTREE_RECORDS_BOOK"} --out "$OUT"
