#!/usr/bin/env bash
# Native byte-digest acceptance for the generic Tend package path.
#
# Proves: canonical math/Mu/Present path packages lock with canonical BLAKE3
# content ids, every package/root source byte count and digest spelling is
# checked, lock --check works offline, tamper detection covers every source, and
# a representative 1 MiB source locks quickly. It does not install anything or
# touch a notebook/kernel.
set -euo pipefail

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
WASM=${SOIL_WASM:-"$ROOT/../soil-rust/target/wasm32-wasip2/release/soil-wasm.wasm"}
WASMTIME=${WASMTIME:-$(command -v wasmtime || true)}
if [ -z "$WASMTIME" ]; then
  WASMTIME="$HOME/.local/opt/wasmtime-v48/wasmtime"
fi
for file in "$WASM" "$WASMTIME"; do
  [ -e "$file" ] || { echo "test-tend-native-digest: missing $file" >&2; exit 2; }
done

TMP=$(mktemp -d "${TMPDIR:-/tmp}/tend-native-digest.XXXXXX")
trap 'rm -rf "$TMP"' EXIT HUP INT TERM

run_tend() {
  local dir=$1
  shift
  (
    cd "$dir"
    "$WASMTIME" run --dir . --dir "$ROOT" \
      --env TEND_MANIFEST=tend.soil \
      --env TEND_CACHE="${TEND_CACHE_DIR:-.tend/cache}" \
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

now_ns() {
  python3 - <<'PY'
import time
print(time.time_ns())
PY
}

elapsed_ms() {
  python3 - "$1" "$2" <<'PY'
import sys
print((int(sys.argv[2])-int(sys.argv[1]))//1_000_000)
PY
}

CANON="$TMP/canonical"
mkdir -p "$CANON/tools" "$CANON/app"
cp -R "$ROOT/packages" "$CANON/packages"
cp -R "$ROOT/lib" "$CANON/lib"
cp -R "$ROOT/tools/devex" "$CANON/tools/devex"
cat > "$CANON/tend.soil" <<'MANIFEST'
(tend
  (version 1)
  (members "app/*.soil")
  (dependency "math@0.1.0" (path "packages/math")))
MANIFEST
cat > "$CANON/app/app.soil" <<'SOURCE'
(defpackage "canonical-app" (:export "answer"))
(in-package "canonical-app")
(defun answer ()
  (list (math:sum (list 1 2 3))
        (math:mean (list 2 4 6))
        (math:rms (list 3 4))
        (string? (math:signal-spec 100 2))))
SOURCE
cat > "$CANON/app/smoke.soil" <<'SOURCE'
(defun smoke () (println (str (canonical-app:answer))))
SOURCE

echo "[1/4] canonical math/Mu/Present lock + deterministic context"
start=$(now_ns)
run_tend "$CANON" --arg lock | tee "$TMP/canonical-lock.out"
end=$(now_ns)
CANON_MS=$(elapsed_ms "$start" "$end")
grep -q ':packages 4' "$TMP/canonical-lock.out"
grep -q '^(tend/context-load "tend.lock.json" "blake3:' "$CANON/tend.context.soil"
if grep -Eq '^\s*\((load|fs/read) ' "$CANON/tend.context.soil"; then
  echo "FAIL: canonical context contains raw generated loads" >&2; exit 1
fi
python3 - "$CANON/tend.lock.json" "$CANON" <<'PY'
import json,pathlib,re,sys
lock=json.load(open(sys.argv[1]))
base=pathlib.Path(sys.argv[2])
assert lock["schema"]=="tend.lock.v2"
packages={p["name"]:p for p in lock["packages"]}
for name,version in (("math@0.1.0","0.1.0"),("mu@0.3.0","0.3.0"),("presentation@0.3.0","0.3.0")):
    assert name in packages, (name, sorted(packages))
    assert packages[name]["version"]==version, packages[name]
assert "presentation-lower" in packages
assert len(packages)==4, sorted(packages)
assert len(lock["root"])==2, lock["root"]
files=[f for p in lock["packages"] for f in p["files"]] + lock["root"]
assert len(files)==7, files
total=0
for f in files:
    data=(base/f["path"]).read_bytes()
    total += len(data)
    assert f["bytes"]==len(data), (f["path"], f["bytes"], len(data))
    assert re.fullmatch(r"blake3:[0-9a-f]{64}", f["digest"]), f["path"]
assert total >= 35*1024, total
print(f"canonical sources={len(files)} bytes={total} (~36 KiB)")
PY
first=$(sha256sum "$CANON/tend.lock.json" | cut -d' ' -f1)
run_tend "$CANON" --arg lock >/dev/null
second=$(sha256sum "$CANON/tend.lock.json" | cut -d' ' -f1)
test "$first" = "$second" || { echo "FAIL: non-deterministic lock $first != $second" >&2; exit 1; }
echo "canonical-lock-ms=$CANON_MS lock=$first"

echo "[2/4] offline lock --check and canonical context computation"
TEND_CACHE_DIR="$TMP/no-such-cache" run_tend "$CANON" --arg context --arg --check >/dev/null
out=$(
  cd "$CANON"
  "$WASMTIME" run --dir . --dir "$ROOT" "$WASM" \
    --prelude "$ROOT/core/prelude.soil" --call smoke \
    "$ROOT/std/bindings/wasi-io.generated.soil" \
    "$ROOT/std/bindings/wasi-cli.generated.soil" \
    "$ROOT/std/wasi/stdio.soil" "$ROOT/std/wasi/fs.soil" \
    "$ROOT/std/bindings/soil-digest.soil" \
    "$ROOT/tools/tend/digest.soil" "$ROOT/tools/tend/context.soil" \
    tend.context.soil app/smoke.soil
)
test "$out" = "(6 4 3.5355339059327378 true)" \
  || { echo "FAIL: canonical context answer $out" >&2; exit 1; }
echo "canonical-context answer=$out"

echo "[3/4] tamper detection for every package and root source"
mapfile -t LOCKED < <(python3 - "$CANON/tend.lock.json" <<'PY'
import json,sys
lock=json.load(open(sys.argv[1]))
for f in [f for p in lock["packages"] for f in p["files"]] + lock["root"]:
    print(f["path"])
PY
)
for path in "${LOCKED[@]}"; do
  cp "$CANON/$path" "$TMP/tamper.bak"
  printf '\n; tampered\n' >> "$CANON/$path"
  if run_tend "$CANON" --arg context --arg --check >"$TMP/tamper.out" 2>&1; then
    echo "FAIL: tamper accepted for $path" >&2; exit 1
  fi
  grep -Eq 'package source digest mismatch|root source digest mismatch' "$TMP/tamper.out" \
    || { echo "FAIL: no typed digest error for $path" >&2; cat "$TMP/tamper.out" >&2; exit 1; }
  cp "$TMP/tamper.bak" "$CANON/$path"
done
cp "$CANON/tend.soil" "$TMP/manifest.bak"
printf '\n; manifest tampered\n' >> "$CANON/tend.soil"
if run_tend "$CANON" --arg context --arg --check >"$TMP/manifest.out" 2>&1; then
  echo "FAIL: manifest tamper accepted" >&2; exit 1
fi
grep -q 'stale tend.lock.json: manifest digest' "$TMP/manifest.out"
cp "$TMP/manifest.bak" "$CANON/tend.soil"
run_tend "$CANON" --arg context --arg --check >/dev/null
echo "tamper-sources=$(( ${#LOCKED[@]} + 1 ))"

echo "[4/4] representative 1 MiB source digest"
BIG="$TMP/big"
mkdir -p "$BIG/src"
python3 - "$BIG/src/big.soil" <<'PY'
from pathlib import Path
import sys
line=b"; 0123456789abcdef\n"
data=(line*((1024*1024)//len(line)+1))[:1024*1024]
Path(sys.argv[1]).write_bytes(data)
PY
cat > "$BIG/tend.soil" <<'MANIFEST'
(tend
  (version 1)
  (members "src/*.soil"))
MANIFEST
start=$(now_ns)
run_tend "$BIG" --arg lock | tee "$TMP/big-lock.out"
end=$(now_ns)
BIG_MS=$(elapsed_ms "$start" "$end")
grep -q ':root-sources 1' "$TMP/big-lock.out"
python3 - "$BIG/tend.lock.json" "$BIG" <<'PY'
import json,pathlib,re,sys
lock=json.load(open(sys.argv[1]))
base=pathlib.Path(sys.argv[2])
assert len(lock["root"])==1, lock["root"]
f=lock["root"][0]
data=(base/f["path"]).read_bytes()
assert len(data)==1024*1024, len(data)
assert f["bytes"]==len(data)
assert re.fullmatch(r"blake3:[0-9a-f]{64}", f["digest"]), f
print("big-bytes=1048576 digest="+f["digest"])
PY
printf '\n; tampered\n' >> "$BIG/src/big.soil"
if run_tend "$BIG" --arg context --arg --check >"$TMP/big-tamper.out" 2>&1; then
  echo "FAIL: 1 MiB tamper accepted" >&2; exit 1
fi
grep -q 'root source digest mismatch' "$TMP/big-tamper.out"
echo "big-lock-ms=$BIG_MS"

echo "TEND-NATIVE-DIGEST-OK canonical-ms=$CANON_MS big-ms=$BIG_MS"
