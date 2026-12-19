#!/usr/bin/env bash
# Acceptance for Mu as a Tend git library plus the live-site renderer.
#
# Builds a standalone git repo from the canonical Mu package sources, resolves
# it through Tend's explicit cache with a subdirectory dependency, prepares and
# builds the example site, and executes the server-rendered Mu HTML/SVG output.
# No network, daemon, or released kit is required.
set -euo pipefail

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
WASM=${SOIL_WASM:-"$ROOT/../soil-rust/target/wasm32-wasip2/release/soil-wasm.wasm"}
WASMTIME=${WASMTIME:-$(command -v wasmtime || true)}
if [ -z "$WASMTIME" ]; then
  WASMTIME="$HOME/.local/opt/wasmtime-v48/wasmtime"
fi
for file in "$WASM" "$WASMTIME"; do
  [ -e "$file" ] || { echo "test-tend-mu-site: missing $file" >&2; exit 2; }
done
command -v git >/dev/null 2>&1 || { echo "test-tend-mu-site: git required" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "test-tend-mu-site: python3 required" >&2; exit 2; }

TMP=$(mktemp -d /tmp/tend-mu-site.XXXXXX)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM

# 1. A standalone git package carrying Mu and its presentation dependencies.
GITREPO="$TMP/mu-repo"
mkdir -p "$GITREPO/packages/mu" "$GITREPO/lib" "$GITREPO/tools/devex"
cp "$ROOT/packages/mu/tend.soil" "$GITREPO/packages/mu/tend.soil"
cp "$ROOT/lib/tend.soil" "$ROOT/lib/presentation.soil" \
   "$ROOT/lib/mu.soil" "$ROOT/lib/mu_html.soil" "$GITREPO/lib/"
cp "$ROOT/tools/devex/tend.soil" "$ROOT/tools/devex/audio.soil" \
   "$ROOT/tools/devex/presentation.soil" "$GITREPO/tools/devex/"
git -C "$GITREPO" init -q
git -C "$GITREPO" config user.email test@example.invalid
git -C "$GITREPO" config user.name Tend-Test
git -C "$GITREPO" add .
git -C "$GITREPO" commit -qm "mu package fixture"
REV=$(git -C "$GITREPO" rev-parse HEAD)
URL="file://$GITREPO"

# 2. Project uses the git dependency subdirectory, not a copied library body.
PROJ="$TMP/mu-site"
mkdir -p "$PROJ/src"
cp "$ROOT/examples/mu-site/spore.soil" "$PROJ/spore.soil"
cp "$ROOT/examples/mu-site/src/main.soil" "$PROJ/src/main.soil"
cat > "$PROJ/tend.soil" <<MANIFEST
(tend
  (version 1)
  (members "src/*.soil")
  (dependency "mu@0.3.0" (git "$URL" "$REV" "packages/mu"))
  (spore
    (id "dev.soil.mu-site")
    (name "mu-site")
    (version "0.1.0")))
MANIFEST

cat > "$TMP/hash-file.soil" <<'SOIL'
(defun main ()
  (let ((read (fs/read (first (argv)))))
    (if (ok? read)
        (println (blake3 (value read)))
        (begin (println (str read)) (exit 1)))))
SOIL
printf '%s' "$URL" > "$TMP/url.txt"
HASH=$(cd "$TMP" && "$WASMTIME" run --dir . --dir "$ROOT" "$WASM" \
  --prelude "$ROOT/core/prelude.soil" --call main \
  "$ROOT/std/bindings/wasi-io.generated.soil" \
  "$ROOT/std/bindings/wasi-cli.generated.soil" \
  "$ROOT/std/wasi/stdio.soil" "$ROOT/std/wasi/fs.soil" \
  "$ROOT/std/bindings/soil-digest.soil" "$ROOT/tools/tend/digest.soil" \
  hash-file.soil --arg url.txt | tail -n 1)
case "$HASH" in
  *[!0-9a-f]*|"") echo "FAIL: BLAKE3 helper returned '$HASH'" >&2; exit 1 ;;
esac
test "${#HASH}" = 64 || { echo "FAIL: BLAKE3 helper length ${#HASH}" >&2; exit 1; }

CACHE="$PROJ/.tend/cache/git/$HASH/$REV"
mkdir -p "$CACHE"
git -C "$GITREPO" archive "$REV" | tar -x -C "$CACHE"

run_tend() {
  (
    cd "$PROJ"
    "$WASMTIME" run --dir . --dir "$ROOT" \
      --env TEND_MANIFEST=tend.soil --env TEND_CACHE=.tend/cache \
      "$WASM" --prelude "$ROOT/core/prelude.soil" --call main \
      "$ROOT/std/bindings/wasi-io.generated.soil" \
      "$ROOT/std/bindings/wasi-cli.generated.soil" \
      "$ROOT/std/wasi/stdio.soil" "$ROOT/std/wasi/fs.soil" \
      "$ROOT/std/bindings/soil-digest.soil" \
      "$ROOT/tools/tend/digest.soil" \
      "$ROOT/tools/tend/manifest.soil" \
      "$ROOT/tools/tend/dispatch.soil" \
      "$ROOT/tools/tend/lock.soil" \
      "$ROOT/tools/tend/context.soil" \
      "$ROOT/tools/tend/api.soil" \
      "$ROOT/tools/tend/run.soil" \
      "$ROOT/tools/tend/init.soil" \
      "$ROOT/tools/tend/build.soil" \
      "$ROOT/tools/tend/preview.soil" \
      "$ROOT/tools/tend/main.soil" "$@"
  )
}

echo "[1/4] lock and verify a git dependency with subdir"
run_tend --arg lock | tee "$TMP/lock.out"
grep -q '(:packages 3)' "$TMP/lock.out"
run_tend --arg context --arg --check >/dev/null
python3 - "$PROJ/tend.lock.json" <<'PY'
import json,sys
lock=json.load(open(sys.argv[1]))
mu=[p for p in lock["packages"] if p["name"]=="mu@0.3.0"]
assert len(mu)==1, lock["packages"]
mu=mu[0]
assert mu["kind"]=="git", mu
assert mu["url"] and mu["rev"] and mu["subdir"]=="packages/mu", mu
assert mu["path"].endswith("/packages/mu"), mu["path"]
assert mu["dependencies"]==["presentation@0.3.0"], mu["dependencies"]
print(f"git-dep subdir={mu['subdir']} packages={len(lock['packages'])}")
PY

echo "[2/4] prepare stages verified dependency sources in live-image order"
run_tend --arg prepare >/dev/null
for needle in 'defun mu/time-series-spec' 'defun mu/render-html' 'defun tend-app/render'; do
  grep -q "$needle" "$PROJ/.tend/image/app.soil" || {
    echo "FAIL: prepared image missing $needle" >&2; exit 1;
  }
done

echo "[3/4] build packages the same dependency-backed source"
run_tend --arg build | tee "$TMP/build.out"
grep -q '(:kind "image-spore")' "$TMP/build.out"
for file in spore.soil app.soil app.html spore.lock; do
  test -f "$PROJ/build/spore/$file" || { echo "FAIL: missing build/spore/$file" >&2; exit 1; }
done
grep -q 'defun mu/render-html' "$PROJ/build/spore/app.soil"

echo "[4/5] server-rendered Mu HTML/SVG responds to state"
cat > "$PROJ/render-check.soil" <<'SOIL'
(defun main ()
  (println (tend-app/render 1))
  (println (tend-app/render 3)))
SOIL
(
  cd "$PROJ"
  "$WASMTIME" run --dir . --dir "$ROOT" "$WASM" \
    --prelude "$ROOT/core/prelude.soil" --call main \
    .tend/image/app.soil render-check.soil
) > "$TMP/render.out"
grep -q '<svg' "$TMP/render.out"
grep -q 'class="mu-plot-svg"' "$TMP/render.out"
grep -q 'Mu in Soil · live · 125 Hz' "$TMP/render.out"
grep -q 'Mu in Soil · live · 175 Hz' "$TMP/render.out"
grep -q 'data-series="mixed signal"' "$TMP/render.out"
grep -q 'data-preview-op="inc"' "$TMP/render.out"
grep -q 'class="mu-legend-item"' "$TMP/render.out"
echo "[5/5] the Tend edit seam (used by tend repl) changes the rendered site"
run_tend --arg edit --arg src/main.soil --arg '(defun tend-app/title () "Mu live edit")' >/dev/null
run_tend --arg prepare >/dev/null
(
  cd "$PROJ"
  "$WASMTIME" run --dir . --dir "$ROOT" "$WASM" \
    --prelude "$ROOT/core/prelude.soil" --call main \
    .tend/image/app.soil render-check.soil
) > "$TMP/render-edited.out"
grep -q 'Mu live edit · 125 Hz' "$TMP/render-edited.out"
echo "TEND-MU-SITE-OK bytes=$(wc -c < "$TMP/render.out" | tr -d ' ') git-dep=packages/mu edit=live"
