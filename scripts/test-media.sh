#!/bin/sh
# Headless media normalization tests. Actual remote VFS and Kitty are separate.
set -eu
cd "$(dirname "$0")/.."
TMP=$(mktemp -d "${TMPDIR:-/tmp}/soil-media.XXXXXX")
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
VFS_BIN=${VFS_BIN:-fungos-vfs}
if ! command -v "$VFS_BIN" >/dev/null 2>&1; then
  echo "test-media: skip VFS checks (fungos-vfs not installed)" >&2
else
  "$VFS_BIN" --root "$TMP/vfs" put site/og.png media/soil-og.png >/dev/null
  python3 tools/devex/media_fetch.py --vfs-bin "$VFS_BIN" --vfs-root "$TMP/vfs" \
    --path media/soil-og.png --source-node fixture-vfs \
    --asset-out "$TMP/vfs.png" --descriptor "$TMP/vfs.sexp" \
    --alt "VFS fixture" --generation 1 > "$TMP/vfs.json"
  python3 tools/devex/kitty_present.py --descriptor "$TMP/vfs.sexp" \
    --asset "$TMP/vfs.png" --validate-only
  grep -F 'blake3:' "$TMP/vfs.sexp" >/dev/null
  if "$VFS_BIN" --root "$TMP/vfs" stat --json ../escape.png >/dev/null 2>&1; then
    echo "test-media: VFS accepted an escaping path" >&2; exit 1
  fi
  echo "media VFS: ok"
fi

MCP_JSON="$TMP/mcp.json" MCP_RESOURCE_JSON="$TMP/mcp-resource.json" python3 - <<'PY'
import base64, json, os
b = open("site/og.png", "rb").read()
data = base64.b64encode(b).decode()
json.dump({"content":[{"type":"image","mimeType":"image/png","data":data}]},
          open(os.environ["MCP_JSON"], "w"))
json.dump({"content":[{"type":"resource","resource":{
    "mimeType":"image/png","blob":data}}]},
          open(os.environ["MCP_RESOURCE_JSON"], "w"))
PY
python3 tools/devex/mcp_media.py --result "$TMP/mcp.json" --server fixture \
  --asset-out "$TMP/mcp.png" --descriptor "$TMP/mcp.sexp" --alt "MCP fixture" --generation 1
python3 tools/devex/kitty_present.py --descriptor "$TMP/mcp.sexp" \
  --asset "$TMP/mcp.png" --validate-only
python3 tools/devex/mcp_media.py --result "$TMP/mcp-resource.json" --server fixture-resource \
  --asset-out "$TMP/mcp-resource.png" --descriptor "$TMP/mcp-resource.sexp" \
  --alt "MCP resource fixture" --generation 1 >/dev/null
python3 tools/devex/kitty_present.py --descriptor "$TMP/mcp-resource.sexp" \
  --asset "$TMP/mcp-resource.png" --validate-only
echo "media MCP inline image/resource: ok"

mkdir -p "$TMP/frames"
cp site/og.png "$TMP/frames/frame-0.png"
cp site/og.png "$TMP/frames/frame-1.png"
cp site/og.png "$TMP/frames/frame-2.png"
MANIFEST="$TMP/frames/manifest.json" python3 - <<'PY'
import json, os
json.dump({"stream_id":"soil-fixture","width":1200,"height":630,
  "frame_rate_millihz":4000,"frames":["frame-0.png","frame-1.png","frame-2.png"]},
  open(os.environ["MANIFEST"],"w"))
PY
python3 tools/devex/frame_sequence.py --manifest "$TMP/frames/manifest.json" \
  --frames-dir "$TMP/frames" --validate-only
echo "media frame fixture: ok"
echo "media: ok"
