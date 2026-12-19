#!/usr/bin/env bash
# Clean-checkout acceptance for the generic Tend package/library path.
#
#   SOIL_WASM=/path/to/soil-wasm.wasm scripts/test-tend-package.sh
#
# The test uses the real Tend manifest grammar, real package-qualified source
# imports, a path dependency, a pinned git dependency resolved through a local
# content cache, a lock with source digests, offline replay, typed failures and
# generated API docs. It does not edit notebooks or start a service.
set -euo pipefail

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
WASM=${SOIL_WASM:-"$ROOT/../soil-rust/target/wasm32-wasip2/release/soil-wasm.wasm"}
WASMTIME=${WASMTIME:-$(command -v wasmtime || true)}
if [ -z "$WASMTIME" ]; then
  WASMTIME="$HOME/.local/opt/wasmtime-v48/wasmtime"
fi
for file in "$WASM" "$WASMTIME"; do
  [ -e "$file" ] || { echo "test-tend-package: missing $file" >&2; exit 2; }
done

TMP=$(mktemp -d "${TMPDIR:-/tmp}/tend-package.XXXXXX")
trap 'rm -rf "$TMP"' EXIT HUP INT TERM

cat > "$TMP/blake3-file.soil" <<'SOIL'
(defun main ()
  (let ((read (fs/read (first (argv)))))
    (if (ok? read)
        (println (blake3 (value read)))
        (begin (println (str read)) (exit 1)))))
SOIL

blake3_of_file() {
  local rel=$1
  (
    cd "$TMP"
    "$WASMTIME" run --dir . --dir "$ROOT" "$WASM" \
      --prelude "$ROOT/core/prelude.soil" --call main \
      "$ROOT/std/bindings/wasi-io.generated.soil" \
      "$ROOT/std/bindings/wasi-cli.generated.soil" \
      "$ROOT/std/wasi/stdio.soil" "$ROOT/std/wasi/fs.soil" \
      "$ROOT/std/bindings/soil-digest.soil" "$ROOT/tools/tend/digest.soil" \
      blake3-file.soil --arg "$rel" | tail -n 1
  )
}

APP="$TMP/app"
cp -R "$ROOT/tests/fixtures/tend-package/app" "$APP"
rm -rf "$APP/.tend" "$APP/tend.lock.json" "$APP/tend.context.soil" "$APP/API.generated.md"

# A real pinned git dependency in a local bare repository. The cache is keyed by
# URL digest and exact revision; no network is used by Tend.
BARE="$TMP/external.git"
git init --bare -q "$BARE"
WORK="$TMP/external-work"
git init -q "$WORK"
(
  cd "$WORK"
  git config user.email test@example.invalid
  git config user.name Tend-Test
  mkdir -p lib
  cat > tend.soil <<'INNER'
(tend
  (version 1)
  (members "lib/*.soil"))
INNER
  cat > lib/external.soil <<'INNER'
; SPDX-License-Identifier: MIT OR Apache-2.0
(defpackage "external-math" (:export "increment"))
(in-package "external-math")

;;; Return X plus one.
(defun increment (x)
  "Return X plus one. Example: (external-math:increment 41) => 42."
  (+ x 1))
INNER
  git add .
  git commit -q -m "external-math@1.0.0"
  git push -q "$BARE" HEAD:main
)
REV=$(git --git-dir="$BARE" rev-parse main)
URL="file://$BARE"
printf '%s' "$URL" > "$TMP/url.txt"
HASH=$(blake3_of_file url.txt)
case "$HASH" in
  *[!0-9a-f]*|"") echo "FAIL: BLAKE3 helper returned '$HASH'" >&2; exit 1 ;;
esac
test "${#HASH}" = 64 || { echo "FAIL: BLAKE3 helper length ${#HASH}" >&2; exit 1; }
CACHE="$APP/.tend/cache/git/$HASH/$REV"
mkdir -p "$CACHE"
git --git-dir="$BARE" archive "$REV" | tar -x -C "$CACHE"
python3 - "$APP/tend.soil" "$URL" "$REV" <<'PY'
from pathlib import Path
import sys
path, url, rev = sys.argv[1:]
p = Path(path)
s = p.read_text()
s = s.replace("file:///tmp/tend-package-external.git", url)
s = s.replace("1111111111111111111111111111111111111111", rev)
p.write_text(s)
PY

run_tend() {
  (
    cd "$APP"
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
      "$ROOT/tools/tend/api.soil" \
      "$ROOT/tools/tend/run.soil" \
      "$ROOT/tools/tend/main.soil" "$@"
  )
}

run_context() {
  local call=$1
  shift
  (
    cd "$APP"
    "$WASMTIME" run --dir . --dir "$ROOT" "$WASM" \
      --prelude "$ROOT/core/prelude.soil" --call "$call" \
      "$ROOT/std/bindings/wasi-io.generated.soil" \
      "$ROOT/std/bindings/wasi-cli.generated.soil" \
      "$ROOT/std/wasi/stdio.soil" "$ROOT/std/wasi/fs.soil" \
      "$ROOT/std/bindings/soil-digest.soil" \
      "$ROOT/tools/tend/digest.soil" "$ROOT/tools/tend/context.soil" \
      tend.context.soil "$@"
  )
}

run_loader() {
  local dir=$1 source=$2
  (
    cd "$dir"
    "$WASMTIME" run --dir . --dir "$ROOT" "$WASM" \
      --prelude "$ROOT/core/prelude.soil" --call main \
      "$ROOT/std/bindings/wasi-io.generated.soil" \
      "$ROOT/std/bindings/wasi-cli.generated.soil" \
      "$ROOT/std/wasi/stdio.soil" "$ROOT/std/wasi/fs.soil" \
      "$ROOT/std/bindings/soil-digest.soil" \
      "$ROOT/tools/tend/digest.soil" "$ROOT/tools/tend/context.soil" \
      "$source"
  )
}

run_loader_no_fs() {
  local dir=$1 source=$2
  (
    cd "$dir"
    "$WASMTIME" run --dir . --dir "$ROOT" "$WASM" \
      --prelude "$ROOT/core/prelude.soil" --call main \
      "$ROOT/std/bindings/wasi-io.generated.soil" \
      "$ROOT/std/bindings/wasi-cli.generated.soil" \
      "$ROOT/std/wasi/stdio.soil" \
      "$ROOT/std/bindings/soil-digest.soil" \
      "$ROOT/tools/tend/digest.soil" "$ROOT/tools/tend/context.soil" \
      "$source"
  )
}

echo "[1/8] lock + deterministic context"
run_tend --arg lock | tee "$TMP/lock.out"
grep -q ':packages 2' "$TMP/lock.out"
grep -q '^(tend/context-load "tend.lock.json" "blake3:' "$APP/tend.context.soil"
if grep -Eq '^\s*\((load|fs/read) ' "$APP/tend.context.soil"; then
  echo "FAIL: context contains generated raw load code" >&2; exit 1
fi
python3 - "$APP/tend.lock.json" "$APP" <<'PY'
import json,pathlib,re,sys
lock=json.load(open(sys.argv[1]))
base=pathlib.Path(sys.argv[2])
assert lock["schema"]=="tend.lock.v2", lock["schema"]
assert len(lock["packages"])==2, lock["packages"]
assert len(lock["root"])==2, lock["root"]
assert all(re.fullmatch(r"blake3:[0-9a-f]{64}", p["digest"]) for p in lock["packages"])
files=[f for p in lock["packages"] for f in p["files"]] + lock["root"]
assert len(files)==4, files
for f in files:
    assert re.fullmatch(r"blake3:[0-9a-f]{64}", f["digest"]), f
    data=(base/f["path"]).read_bytes()
    assert f["bytes"]==len(data), (f["path"], f["bytes"], len(data))
git=[p for p in lock["packages"] if p["kind"]=="git"]
assert len(git)==1, git
assert git[0]["url"] and git[0]["rev"], git[0]
assert git[0]["path"].endswith("/"+git[0]["rev"]), git[0]
PY

echo "[2/8] same context imports and computes"
out=$(run_context context-smoke tests/context-smoke.soil)
test "$out" = "41" || { echo "FAIL: context answer $out" >&2; exit 1; }
doctest=$(run_context doctest tests/doctest.soil | tail -n 1)
test "$doctest" = "true" || { echo "FAIL: doctest $doctest" >&2; exit 1; }

LOCK_DIGEST=$(blake3_of_file app/tend.lock.json)
cat > "$APP/context-load.soil" <<EOF
(defun main ()
  (println (str (tend/context-load "tend.lock.json" "blake3:$LOCK_DIGEST"))))
EOF
cat > "$APP/context-load-wrong.soil" <<'EOF'
(defun main ()
  (println (str (tend/context-load "tend.lock.json"
                                   "blake3:0000000000000000000000000000000000000000000000000000000000000000"))))
EOF
cat > "$APP/context-load-unsafe.soil" <<'EOF'
(defun main ()
  (println (str (tend/context-load "../tend.lock.json" nil))))
EOF
loaded=$(run_loader "$APP" context-load.soil)
grep -q '(:schema "tend.context.v1")' <<<"$loaded"
wrong=$(run_loader "$APP" context-load-wrong.soil)
grep -q 'lock digest mismatch' <<<"$wrong"
unsafe=$(run_loader "$APP" context-load-unsafe.soil)
grep -q '(:kind "invalid-lock-path")' <<<"$unsafe"
capability=$(run_loader_no_fs "$APP" context-load.soil)
grep -q '(:kind "capability")' <<<"$capability"
grep -q 'no unverified source was loaded' <<<"$capability"

echo "[3/8] offline cached replay after removing the origin"
rm -rf "$BARE" "$WORK"
run_tend --arg context --arg --check >/dev/null
out=$(run_context context-smoke tests/context-smoke.soil)
test "$out" = "41"

echo "[4/8] missing dependency is typed"
MISS="$TMP/missing"
cp -R "$APP" "$MISS"
rm -rf "$MISS/deps/local-lib"
if (cd "$MISS" && "$WASMTIME" run --dir . --dir "$ROOT" --env TEND_MANIFEST=tend.soil \
      "$WASM" --prelude "$ROOT/core/prelude.soil" --call main \
      "$ROOT/std/bindings/wasi-io.generated.soil" "$ROOT/std/bindings/wasi-cli.generated.soil" \
      "$ROOT/std/wasi/stdio.soil" "$ROOT/std/wasi/fs.soil" \
      "$ROOT/std/bindings/soil-digest.soil" \
      "$ROOT/tools/tend/digest.soil" "$ROOT/tools/tend/manifest.soil" \
      "$ROOT/tools/tend/dispatch.soil" "$ROOT/tools/tend/lock.soil" \
      "$ROOT/tools/tend/api.soil" "$ROOT/tools/tend/run.soil" "$ROOT/tools/tend/main.soil" \
      --arg lock) >"$TMP/missing.out" 2>&1; then
  echo "FAIL: missing dependency was accepted" >&2; exit 1
fi
grep -q 'missing dependency math-lib@1.0.0' "$TMP/missing.out"

echo "[5/8] digest mismatch is typed for every locked source"
mapfile -t LOCKED < <(python3 - "$APP/tend.lock.json" <<'PY'
import json,sys
lock=json.load(open(sys.argv[1]))
for f in [f for p in lock["packages"] for f in p["files"]] + lock["root"]:
    print(f["path"])
PY
)
for path in "${LOCKED[@]}"; do
  cp "$APP/$path" "$TMP/tamper.bak"
  printf '\n; changed without relocking\n' >> "$APP/$path"
  if run_tend --arg context --arg --check >"$TMP/digest.out" 2>&1; then
    echo "FAIL: digest mismatch was accepted for $path" >&2; exit 1
  fi
  grep -Eq 'package source digest mismatch|root source digest mismatch' "$TMP/digest.out" \
    || { echo "FAIL: no typed lock digest error for $path" >&2; cat "$TMP/digest.out" >&2; exit 1; }
  loader_out=$(run_loader "$APP" context-load.soil)
  grep -q '(:kind "digest")' <<<"$loader_out" \
    || { echo "FAIL: loader accepted tampered $path" >&2; echo "$loader_out" >&2; exit 1; }
  cp "$TMP/tamper.bak" "$APP/$path"
done
cp "$APP/tend.soil" "$TMP/manifest.bak"
printf '\n; manifest changed without relocking\n' >> "$APP/tend.soil"
if run_tend --arg context --arg --check >"$TMP/manifest.out" 2>&1; then
  echo "FAIL: manifest digest mismatch was accepted" >&2; exit 1
fi
grep -q 'stale tend.lock.json: manifest digest' "$TMP/manifest.out"
cp "$TMP/manifest.bak" "$APP/tend.soil"
run_tend --arg context --arg --check >/dev/null

echo "[6/8] version/source update changes computation"
python3 - "$APP/deps/local-lib/lib/math.soil" "$APP/tend.soil" <<'PY'
from pathlib import Path
import sys
math=Path(sys.argv[1]); manifest=Path(sys.argv[2])
s=math.read_text().replace('(* x 2)', '(* x 3)')
math.write_text(s)
m=manifest.read_text().replace('math-lib@1.0.0','math-lib@2.0.0')
manifest.write_text(m)
PY
run_tend --arg lock >/dev/null
out=$(run_context context-smoke tests/context-smoke.soil)
test "$out" = "61" || { echo "FAIL: version update answer $out (expected 61)" >&2; exit 1; }

echo "[7/8] API reference is generated from real exports"
run_tend --arg api >/dev/null
grep -q '## double' "$APP/API.generated.md"
grep -q 'Double X. Example:' "$APP/API.generated.md"
grep -q '## increment' "$APP/API.generated.md"

echo "[8/8] no copied package bodies"
if grep -R -n 'defun double (x)' "$APP/src" >/dev/null 2>&1; then
  echo "FAIL: app copied a dependency body" >&2; exit 1
fi
if grep -R -n 'defun increment (x)' "$APP/src" >/dev/null 2>&1; then
  echo "FAIL: app copied a dependency body" >&2; exit 1
fi

echo "TEND-PACKAGE-OK clean=$APP lock=$(sha256sum "$APP/tend.lock.json" | cut -d' ' -f1)"
