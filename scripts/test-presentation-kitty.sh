#!/bin/sh
# Actual Kitty window test. This is separate from the headless protocol test.
# It uses the real Kitty graphics negotiation/placement/cleanup path.
set -eu
cd "$(dirname "$0")/.."
KITTY=${KITTY_BIN:-/Applications/kitty.app/Contents/MacOS/kitty}
if [ ! -x "$KITTY" ]; then
  echo "test-presentation-kitty: skip (Kitty not installed)" >&2
  exit 0
fi
WASM=${SOIL_WASM:-"$HOME/.local/share/soil/current/bin/soil-wasm.wasm"}
if [ ! -f "$WASM" ]; then
  echo "test-presentation-kitty: missing soil-wasm.wasm; set SOIL_WASM" >&2
  exit 2
fi
TMP=$(mktemp -d "${TMPDIR:-/tmp}/soil-kitty-present.XXXXXX")
trap 'kill "${KITTY_PID:-}" 2>/dev/null || true; rm -rf "$TMP"' EXIT HUP INT TERM
ASSET=${PRESENTATION_ASSET:-$PWD/site/og.png}
if [ -n "${PRESENTATION_DESCRIPTOR:-}" ]; then
  cp "$PRESENTATION_DESCRIPTOR" "$TMP/repl.out"
else
  SHA=$(shasum -a 256 "$ASSET" | cut -d' ' -f1)
  BYTES=$(wc -c < "$ASSET" | tr -d ' ')
  SOURCE="(presentation/image-result 'image \"$SHA\" \"image/png\" $BYTES 1200 630 \"Soil OG\" (presentation/inspect-ref \"repl\" 1 \"inspect:1:0\"))"
  printf '%s\n:quit\n' "$SOURCE" |
    wasmtime run --dir . "$WASM" --prelude core/prelude.soil --call main \
      std/bindings/wasi-io.generated.soil std/bindings/wasi-cli.generated.soil \
      std/wasi/stdio.soil core/repl.soil tools/devex/presentation.soil tools/repl/main.soil \
      > "$TMP/repl.out" 2> "$TMP/repl.err"
fi
cat > "$TMP/run.sh" <<RUN
#!/bin/sh
cd "$PWD"
unset TMUX TMUX_PANE
python3 tools/devex/kitty_present.py --descriptor "$TMP/repl.out" \
  --asset "$ASSET" --place 60x20@2x2 --hold 3 >"$TMP/adapter.out" 2>"$TMP/adapter.err"
printf '%s\n' "\$?" > "$TMP/status"
sleep 8
RUN
chmod +x "$TMP/run.sh"
env -u TMUX -u TMUX_PANE "$KITTY" --config NONE --title soil-presentation-test --hold "$TMP/run.sh" >"$TMP/kitty.out" 2>"$TMP/kitty.err" &
KITTY_PID=$!
for i in 1 2 3 4 5 6 7 8 9 10; do
  [ -f "$TMP/status" ] && break
  sleep 1
done
[ -f "$TMP/status" ] || { echo "kitty adapter did not finish" >&2; cat "$TMP/adapter.err" >&2; exit 1; }
RC=$(cat "$TMP/status")
WINDOW_ID=$(python3 - <<'PY'
import Quartz
for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly|Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID):
    if w.get('kCGWindowName') == 'soil-presentation-test':
        print(w.get('kCGWindowNumber')); break
PY
)
if [ -n "$WINDOW_ID" ]; then
  screencapture -x -l"$WINDOW_ID" "$TMP/kitty.png" || true
fi
kill "$KITTY_PID" 2>/dev/null || true
wait "$KITTY_PID" 2>/dev/null || true
cat "$TMP/adapter.out" >&2 || true
cat "$TMP/adapter.err" >&2 || true
if [ "$RC" -ne 0 ]; then
  echo "test-presentation-kitty: adapter failed rc=$RC" >&2
  exit "$RC"
fi
grep -F 'placed and cleared' "$TMP/adapter.err" >/dev/null
echo "presentation Kitty: ok (actual graphics negotiated, placed, cleared)"
if [ -n "$WINDOW_ID" ] && [ -f "$TMP/kitty.png" ]; then
  cp "$TMP/kitty.png" /tmp/soil-presentation-kitty.png
  echo "presentation Kitty screenshot: /tmp/soil-presentation-kitty.png (window $WINDOW_ID)"
fi
