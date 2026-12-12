#!/bin/sh
# Read-only root audit on Agora/Batty/Pris. Studio is recorded as unreachable.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
OUT=${1:?"usage: root-audit-nodes.sh OUT_DIR"}
mkdir -p "$OUT"
node "$HERE/tools/root-audit.mjs" --node agora-one \
  --root-index "$HOME/.local/share/fungos-vfs/roots" \
  --cas "$HOME/.local/share/fungos-vfs" \
  --canonical-root "$HOME/.local/share/fungos/worktree-backups" \
  --out "$OUT/agora.json"
for host in batty pris; do
  ssh -o BatchMode=yes -o ConnectTimeout=8 "$host" \
    'node - --node '"$host"' --root-index $HOME/.local/share/fungos-vfs/roots --cas $HOME/.local/share/fungos-vfs --canonical-root $HOME/.local/share/fungos/worktree-backups --out -' \
    < "$HERE/tools/root-audit.mjs" > "$OUT/$host.json"
done
printf '%s\n' '{"schema":"fpl.vfs.root-audit@1","node":"studio","reachable":false,"expected_filesystem":"apfs","physical_attribution":"unknown"}' > "$OUT/studio.json"
