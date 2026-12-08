#!/bin/sh
# Actual wasi:webgpu render through the existing Soil host, then a VFS artifact.
#
# This does not implement a GPU API. It runs the existing soil-webgpu host with
# a matching pinned wasi:webgpu component, writes the BGR24 frame, converts it
# to PNG, and optionally publishes it to the owner VFS for a Soil notebook cell.
set -eu
BIN=${SOIL_WEBGPU_BIN:?set SOIL_WEBGPU_BIN to an existing soil-webgpu host}
FIXTURE=${SOIL_WEBGPU_FIXTURE:?set SOIL_WEBGPU_FIXTURE to a matching wgpu component}
SIZE=${SOIL_GPU_SIZE:-480x640}
OUT_DIR=${SOIL_GPU_OUT:?set SOIL_GPU_OUT to a writable artifact directory}
VFS_ROOT=${SOIL_JUPYTER_VFS_ROOT:-}
VFS_BIN=${FUNGOS_VFS:-fungos-vfs}
mkdir -p "$OUT_DIR"
BGR="$OUT_DIR/soil-wgpu-canvas.bgr"
PNG="$OUT_DIR/soil-wgpu-canvas.png"
LOG="$OUT_DIR/soil-wgpu-canvas.log"
"$BIN" --frame "$BGR" --size "$SIZE" "$FIXTURE" >"$LOG" 2>&1
grep -F 'webgpu: ok' "$LOG" >/dev/null
python3 - "$BGR" "$PNG" <<'PY'
import sys
from PIL import Image
src, dst = sys.argv[1], sys.argv[2]
width, height = 480, 640
raw = open(src, 'rb').read()
if len(raw) != width * height * 3:
    raise SystemExit('unexpected BGR frame size %d' % len(raw))
image = Image.frombytes('RGB', (width, height), raw, 'raw', 'BGR')
image.save(dst, 'PNG')
PY
SHA=$(sha256sum "$PNG" | cut -d' ' -f1)
BYTES=$(stat -c%s "$PNG")
CID=null
if [ -n "$VFS_ROOT" ]; then
  VFS_REL="artifacts/soil-jupyter/gpu-playground-20261208/soil-wgpu-canvas.png"
  "$VFS_BIN" --root "$VFS_ROOT" --actor agora-one put "$PNG" "$VFS_REL" >/dev/null
  CID=$("$VFS_BIN" --root "$VFS_ROOT" stat "$VFS_REL" | awk -F'\t' '{print $NF}')
else
  VFS_REL=null
fi
python3 - "$BIN" "$FIXTURE" "$LOG" "$PNG" "$SHA" "$BYTES" "$VFS_REL" "$CID" <<'PY'
import hashlib, json, sys
bin, fixture, log, png, sha, size, vfs, cid = sys.argv[1:]
print(json.dumps({
    'renderer': 'existing soil-webgpu host + pinned wasi:webgpu component',
    'host': bin,
    'host_sha256': hashlib.sha256(open(bin, 'rb').read()).hexdigest(),
    'fixture': fixture,
    'fixture_sha256': hashlib.sha256(open(fixture, 'rb').read()).hexdigest(),
    'host_log': open(log).read().strip(),
    'png': png,
    'png_sha256': sha,
    'png_bytes': int(size),
    'width': 480, 'height': 640,
    'vfs_path': None if vfs == 'null' else vfs,
    'vfs_content_id': None if cid == 'null' else cid,
}, indent=2, sort_keys=True))
PY
