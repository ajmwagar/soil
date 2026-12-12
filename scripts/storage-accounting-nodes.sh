#!/bin/sh
# Read-only per-node storage projection. Agora runs locally; Batty/Pris use SSH.
# Studio is recorded as unreachable/APFS-expected with unknown physical attribution.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
OUT=${1:?"usage: storage-accounting-nodes.sh OUT_DIR"}
mkdir -p "$OUT"
NODE=${NODE:-agora-one}
node "$HERE/tools/storage-accounting.mjs" --node "$NODE" \
  --root "$HOME/work" --root "$HOME/src" \
  --inventory "$HERE/receipts/dirty-burndown-1211/final-inventory.json" \
  --cas "$HOME/.local/share/fungos-vfs" \
  --vfs-root "$HOME/.local/share/fungos/worktree-backups" \
  --out "$OUT/agora-after.json"
for host in batty pris; do
  ssh -o BatchMode=yes -o ConnectTimeout=8 "$host" \
    'node - --node '"$host"' --root $HOME/work --root $HOME/src --cas $HOME/.local/share/fungos-vfs --out -' \
    < "$HERE/tools/storage-accounting.mjs" > "$OUT/$host-after.json"
done
node "$HERE/tools/storage-accounting.mjs" --node studio --unreachable \
  --expected-filesystem apfs --out "$OUT/studio-before.json"
