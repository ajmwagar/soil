#!/bin/sh
# Actual Kitty fixture-frame sequence test. Not a live H.264/media-stream test.
set -eu
cd "$(dirname "$0")/.."
KITTY=${KITTY_BIN:-/Applications/kitty.app/Contents/MacOS/kitty}
if [ ! -x "$KITTY" ]; then
  echo "test-frame-sequence-kitty: skip (Kitty not installed)" >&2
  exit 0
fi
TMP=$(mktemp -d "${TMPDIR:-/tmp}/soil-frame-sequence.XXXXXX")
trap 'kill "${KITTY_PID:-}" 2>/dev/null || true; rm -rf "$TMP"' EXIT HUP INT TERM
python3 - <<PY
from PIL import Image
from pathlib import Path
import json
src=Image.open('site/og.png').convert('RGB')
root=Path('$TMP/frames'); root.mkdir()
names=[]
for i,(x,y) in enumerate([(0,0),(180,80),(360,160)]):
    name=f'frame-{i}.png'; src.crop((x,y,x+320,y+180)).save(root/name); names.append(name)
json.dump({'stream_id':'soil-fixture','width':320,'height':180,'frame_rate_millihz':2000,'frames':names},open(root/'manifest.json','w'))
PY
cat > "$TMP/run.sh" <<RUN
#!/bin/sh
cd "$PWD"
unset TMUX TMUX_PANE
python3 tools/devex/frame_sequence.py --manifest "$TMP/frames/manifest.json" --frames-dir "$TMP/frames" > "$TMP/player.out" 2> "$TMP/player.err"
printf '%s\\n' "\$?" > "$TMP/status"
sleep 8
RUN
chmod +x "$TMP/run.sh"
env -u TMUX -u TMUX_PANE "$KITTY" --config NONE --title soil-frame-sequence --hold "$TMP/run.sh" >"$TMP/kitty.out" 2>"$TMP/kitty.err" &
KITTY_PID=$!
for i in 1 2 3 4 5 6 7 8 9 10; do [ -f "$TMP/status" ] && break; sleep 1; done
[ -f "$TMP/status" ] || { cat "$TMP/player.err" >&2; exit 1; }
RC=$(cat "$TMP/status")
cat "$TMP/player.err" >&2 || true
cat "$TMP/player.out" >&2 || true
kill "$KITTY_PID" 2>/dev/null || true
wait "$KITTY_PID" 2>/dev/null || true
[ "$RC" -eq 0 ] || { echo "test-frame-sequence-kitty: player failed rc=$RC" >&2; exit "$RC"; }
grep -F '"cleared":true' "$TMP/player.out" >/dev/null
echo "frame sequence Kitty: ok (3 bounded fixture frames, timed, cleared)"
