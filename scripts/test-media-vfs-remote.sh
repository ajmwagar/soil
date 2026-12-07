#!/bin/sh
# Actual remote-fleet VFS image roundtrip.
#
# The only remote writes are under /tmp/soil-media-* on the named test node.
# No existing VFS root, service, grant, or production file is modified.
set -eu
cd "$(dirname "$0")/.."
REMOTE=${REMOTE:-agora-one}
REMOTE_VFS=${REMOTE_VFS:-/home/ajmwagar/.local/bin/fungos-vfs}
VFS_BIN=${VFS_BIN:-fungos-vfs}
WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"}
if ! ssh -o BatchMode=yes -o ConnectTimeout=5 "$REMOTE" true 2>/dev/null; then
  echo "test-media-vfs-remote: skip ($REMOTE not reachable)" >&2
  exit 0
fi
TMP=$(mktemp -d "${TMPDIR:-/tmp}/soil-media-remote.XXXXXX")
cleanup() {
  ssh -o BatchMode=yes -o ConnectTimeout=5 "$REMOTE" "rm -rf /tmp/soil-media-vfs /tmp/soil-media-src" 2>/dev/null || true
  rm -rf "$TMP"
}
trap cleanup EXIT HUP INT TERM
REMOTE_ROOT=/tmp/soil-media-vfs
REMOTE_SRC=/tmp/soil-media-src
LOCAL_ROOT="$TMP/local-vfs"
ASSET="$TMP/fetched.png"
DESCRIPTOR="$TMP/result.sexp"

ssh -o BatchMode=yes "$REMOTE" "rm -rf $REMOTE_ROOT $REMOTE_SRC; mkdir -p $REMOTE_ROOT $REMOTE_SRC"
scp -q site/og.png "$REMOTE:$REMOTE_SRC/soil-og.png"
ssh -o BatchMode=yes "$REMOTE" "set -e; '$REMOTE_VFS' --root $REMOTE_ROOT put $REMOTE_SRC/soil-og.png media/soil-og.png; '$REMOTE_VFS' --root $REMOTE_ROOT stat --json media/soil-og.png" > "$TMP/remote-stat.json"
"$VFS_BIN" --root "$LOCAL_ROOT" sync pull --remote "$REMOTE" --remote-root "$REMOTE_ROOT" --remote-bin "$REMOTE_VFS" > "$TMP/pull.json"
python3 tools/devex/media_fetch.py \
  --vfs-bin "$VFS_BIN" --vfs-root "$LOCAL_ROOT" --path media/soil-og.png \
  --source-node "$REMOTE" --asset-out "$ASSET" --descriptor "$DESCRIPTOR" \
  --alt "Soil OG from $REMOTE VFS" --generation 1 > "$TMP/fetch.json"
python3 tools/devex/kitty_present.py --descriptor "$DESCRIPTOR" --asset "$ASSET" --validate-only
cat "$TMP/remote-stat.json"
cat "$TMP/pull.json"
cat "$TMP/fetch.json"
echo "remote VFS media: ok ($REMOTE -> local VFS -> native repl-result)"
if [ -x "${KITTY_BIN:-/Applications/kitty.app/Contents/MacOS/kitty}" ]; then
  PRESENTATION_DESCRIPTOR="$DESCRIPTOR" PRESENTATION_ASSET="$ASSET" \
    ./scripts/test-presentation-kitty.sh
fi
