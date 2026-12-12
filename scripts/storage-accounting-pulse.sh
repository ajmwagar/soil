#!/usr/bin/env bash
# Existing Pulse invokes this wrapper; this file does not register a scheduler.
# Example (owner action, not automatic):
#   mycelium pulse add --schedule '*/30 * * * *' --id storage-accounting \
#     --command "$PWD/scripts/storage-accounting-pulse.sh" --write
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NODE="${STORAGE_NODE:-$(hostname)}"
CACHE="${STORAGE_ACCOUNTING_OUT:?set STORAGE_ACCOUNTING_OUT}"
CAS="${FUNGOS_VFS_CAS:-$HOME/.local/share/fungos-vfs}"
VFS_ROOT="${FUNGOS_VFS_ROOT:-$HOME/.local/share/fungos/worktree-backups}"
INVENTORY="${WORKTREE_INVENTORY:?set WORKTREE_INVENTORY}"
mkdir -p "$CACHE"
node "$ROOT/tools/storage-accounting.mjs" --node "$NODE" \
  --root "$HOME/work" --root "$HOME/src" --inventory "$INVENTORY" \
  --cas "$CAS" --vfs-root "$VFS_ROOT" --out "$CACHE/storage.json"
node "$ROOT/tools/root-audit.mjs" --node "$NODE" \
  --root-index "$CAS/roots" --cas "$CAS" --canonical-root "$VFS_ROOT" \
  --out "$CACHE/root-audit.json"
