#!/bin/sh
# SPDX-License-Identifier: MIT OR Apache-2.0
# Real-notebook reattach verification against a disposable loamd image.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
SCRATCH=${LIVE_REATTACH_SCRATCH:-"$ROOT/.scratch/live-reattach"}
PYTHON=${PYTHON:-/home/ajmwagar/swiss-watch/jupyter-preview/venv/bin/python}
LOAMD=${LOAMD_BIN:-/tmp/loamd-live}
rm -rf "$SCRATCH"
mkdir -p "$SCRATCH/root/logs" "$SCRATCH/root/contexts" "$SCRATCH/kernels/live-reattach"
cp -a /tmp/image-picker-tests/marbles-live "$SCRATCH/spore"
cat > "$SCRATCH/soil-image" <<'PY'
#!/usr/bin/env python3
import os, sys
os.environ.setdefault("SOIL_CANONICAL_ROOT", "/home/ajmwagar/work/jupyter-soil-501257e2")
os.environ.setdefault("SOIL_WASM", "/home/ajmwagar/work/soil-rust-p0-output-1211/target/wasm32-wasip2/release/soil-wasm.wasm")
sys.path.insert(0, "/home/ajmwagar/work/journals-reattach-symbolic-1211/integrations/jupyter")
from loam_core_image_runtime import main
raise SystemExit(main())
PY
chmod 755 "$SCRATCH/soil-image"
cat > "$SCRATCH/kernels/live-reattach/kernel.json" <<JSON
{
 "argv": ["$PYTHON", "$ROOT/integrations/jupyter/loam_image_launch.py", "-f", "{connection_file}"],
 "display_name": "Soil live image reattach test",
 "language": "soil",
 "env": {
  "LOAM_IMAGE_NAME": "journals/reattach-test",
  "LOAM_IMAGE_SPORE": "$SCRATCH/spore",
  "LOAM_IMAGE_POLICY": "persistent",
  "LOAM_IMAGE_CREATE": "1",
  "LOAM_IMAGE_ACTOR": "avery@fpl.dev",
  "LOAM_IMAGE_CONTEXT": "live-dev",
  "LOAM_IMAGE_SOCKET": "$SCRATCH/loamd.sock",
  "LOAMD_BIN": "$LOAMD",
  "LOAM_IMAGE_DESKTOP": "fpl",
  "LOAM_IMAGE_PROJECT": "journals",
  "LOAM_IMAGE_ALLOW_MUTATION": "0"
 }
}
JSON
"$LOAMD" serve --socket "$SCRATCH/loamd.sock" --root "$SCRATCH/root" \
  --image-runtime "$SCRATCH/soil-image" --no-publish-leases \
  --log-dir "$SCRATCH/root/logs" >"$SCRATCH/loamd.out" 2>"$SCRATCH/loamd.err" &
PID=$!
trap 'kill "$PID" 2>/dev/null || true; wait "$PID" 2>/dev/null || true' EXIT INT TERM
for _ in $(seq 1 100); do
  [ -S "$SCRATCH/loamd.sock" ] && break
  sleep 0.1
done
[ -S "$SCRATCH/loamd.sock" ] || { cat "$SCRATCH/loamd.err" >&2; exit 1; }
JUPYTER_PATH="$SCRATCH" "$PYTHON" "$ROOT/scripts/verify-live-image-reattach.py" \
  "$SCRATCH" "$ROOT" live-reattach
