#!/usr/bin/env bash
# Portable Tend lock + local content-addressed source store acceptance.
#
# Proves two ordinary-FS projects share one CAS root, immutable objects are
# deduplicated, a lock plus CAS alone can materialize and execute offline, and
# corrupt/missing objects, unsafe paths and overwrite attempts are rejected.
# No daemon, network, VFS root or fleet service is required.
set -euo pipefail

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
WASM=${SOIL_WASM:-"$ROOT/../soil-rust/target/wasm32-wasip2/release/soil-wasm.wasm"}
WASMTIME=${WASMTIME:-$(command -v wasmtime || true)}
if [ -z "$WASMTIME" ]; then
  WASMTIME="$HOME/.local/opt/wasmtime-v48/wasmtime"
fi
for file in "$WASM" "$WASMTIME"; do
  [ -e "$file" ] || { echo "test-tend-cas: missing $file" >&2; exit 2; }
done
command -v python3 >/dev/null 2>&1 || { echo "test-tend-cas: python3 required" >&2; exit 2; }

TMP=$(mktemp -d /tmp/tend-cas.XXXXXX)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
CAS="$TMP/shared-cas"
mkdir -p "$CAS"

make_project() {
  local dir=$1 note=$2
  mkdir -p "$dir/src" "$dir/deps/local-lib/lib"
  cat > "$dir/tend.soil" <<MANIFEST
(tend
  (version 1)
  (members "src/*.soil")
  (dependency "local-lib@1.0.0" (path "deps/local-lib")))
; manifest $note
MANIFEST
  cat > "$dir/src/main.soil" <<SOURCE
; SPDX-License-Identifier: MIT OR Apache-2.0
; source $note
(defpackage "fixture/app" (:use "local-lib") (:export "answer"))
(in-package "fixture/app")
(defun answer () (local-lib:double 21))
SOURCE
  cat > "$dir/deps/local-lib/tend.soil" <<'MANIFEST'
(tend
  (version 1)
  (members "lib/*.soil"))
MANIFEST
  cat > "$dir/deps/local-lib/lib/math.soil" <<'SOURCE'
; SPDX-License-Identifier: MIT OR Apache-2.0
(defpackage "local-lib" (:export "double"))
(in-package "local-lib")
(defun double (x) (* x 2))
SOURCE
}

run_tend() {
  local dir=$1
  shift
  (
    cd "$dir"
    "$WASMTIME" run --dir . --dir "$ROOT" --dir "$CAS" \
      --env TEND_MANIFEST=tend.soil --env TEND_CACHE=.tend/cache \
      --env TEND_CAS="$CAS" \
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

run_tend_with_cas() {
  local dir=$1 cas=$2
  shift 2
  (
    cd "$dir"
    "$WASMTIME" run --dir . --dir "$ROOT" --dir "$cas" \
      --env TEND_MANIFEST=tend.soil --env TEND_CACHE=.tend/cache \
      --env TEND_CAS="$cas" \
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
      tend.context.soil "$source"
  )
}

APP_A="$TMP/project-a"
APP_B="$TMP/project-b"
make_project "$APP_A" a
make_project "$APP_B" b

echo "[1/7] lock both projects into one shared CAS"
run_tend "$APP_A" --arg lock | tee "$TMP/lock-a.out"
run_tend "$APP_B" --arg lock | tee "$TMP/lock-b.out"
grep -q ':cas-objects 4' "$TMP/lock-a.out"
grep -q ':cas-objects 4' "$TMP/lock-b.out"
first=$(sha256sum "$APP_A/tend.lock.json" | cut -d' ' -f1)
run_tend "$APP_A" --arg lock >/dev/null
second=$(sha256sum "$APP_A/tend.lock.json" | cut -d' ' -f1)
test "$first" = "$second" || { echo "FAIL: non-deterministic lock" >&2; exit 1; }
python3 - "$CAS" "$APP_A/tend.lock.json" "$APP_B/tend.lock.json" <<'PY'
import json, pathlib, sys
cas = pathlib.Path(sys.argv[1])
locks = [json.load(open(p)) for p in sys.argv[2:]]
def records(lock):
    out = [(lock["manifest"]["path"], lock["manifest"]["digest"], lock["manifest"]["bytes"])]
    for p in lock["packages"]:
        out.append((p["manifest"], p["digest"], p["manifest-bytes"]))
        out += [(f["path"], f["digest"], f["bytes"]) for f in p["files"]]
    out += [(f["path"], f["digest"], f["bytes"]) for f in lock["root"]]
    return out
all_records = records(locks[0]) + records(locks[1])
by_digest = {}
for path, digest, size in all_records:
    assert digest.startswith("blake3:") and len(digest) == 7 + 64, (path, digest)
    by_digest.setdefault(digest, set()).add(size)
assert all(len(sizes) == 1 for sizes in by_digest.values())
naive = sum(size for _, _, size in all_records)
physical = sum(next(iter(sizes)) for sizes in by_digest.values())
files = list((cas / "blake3").iterdir())
assert len(files) == len(by_digest) == 6, (len(files), len(by_digest))
assert {f.name for f in files} == {d.removeprefix("blake3:") for d in by_digest}
actual = sum(f.stat().st_size for f in files)
assert actual == physical < naive, (actual, physical, naive)
dep_a = {d for p, d, s in records(locks[0]) if p.startswith("deps/local-lib/")}
dep_b = {d for p, d, s in records(locks[1]) if p.startswith("deps/local-lib/")}
assert dep_a == dep_b and len(dep_a) == 2
for d in dep_a:
    assert (cas / "blake3" / d.removeprefix("blake3:")).is_file()
print(f"cas objects={len(files)} physical_bytes={physical} naive_bytes={naive} shared_dependency_objects={len(dep_a)}")
PY

echo "[2/7] cas --check works from lock + CAS only (no source tree)"
FRESH_A="$TMP/replay-a"
FRESH_B="$TMP/replay-b"
mkdir -p "$FRESH_A" "$FRESH_B"
cp "$APP_A/tend.lock.json" "$FRESH_A/tend.lock.json"
cp "$APP_B/tend.lock.json" "$FRESH_B/tend.lock.json"
run_tend "$FRESH_A" --arg cas --arg --check | tee "$TMP/cas-check.out"
grep -q '(:objects 4)' "$TMP/cas-check.out"

echo "[3/7] materialize both fresh projects offline from CAS"
rm -rf "$APP_A" "$APP_B"
run_tend "$FRESH_A" --arg materialize | tee "$TMP/materialize-a.out"
run_tend "$FRESH_B" --arg materialize | tee "$TMP/materialize-b.out"
grep -q '(:files 4)' "$TMP/materialize-a.out"
test "$(cat "$FRESH_A/deps/local-lib/lib/math.soil")" = "$(cat "$FRESH_B/deps/local-lib/lib/math.soil")" \
  || { echo "FAIL: shared dependency bytes differ after materialize" >&2; exit 1; }
run_tend "$FRESH_A" --arg context --arg --check >/dev/null
run_tend "$FRESH_B" --arg context --arg --check >/dev/null
cat > "$FRESH_A/smoke.soil" <<'SOURCE'
(defun main () (println (str (fixture/app:answer))))
SOURCE
cat > "$FRESH_B/smoke.soil" <<'SOURCE'
(defun main () (println (str (fixture/app:answer))))
SOURCE
out_a=$(run_context "$FRESH_A" smoke.soil)
out_b=$(run_context "$FRESH_B" smoke.soil)
test "$out_a" = "42" || { echo "FAIL: project A context answer $out_a" >&2; exit 1; }
test "$out_b" = "42" || { echo "FAIL: project B context answer $out_b" >&2; exit 1; }
run_context "$FRESH_A" smoke.soil >/dev/null
echo "offline replay answers=$out_a,$out_b"

echo "[4/7] materialize --check is read-only and rejects unsafe lock paths"
run_tend "$FRESH_A" --arg materialize --arg --check >/dev/null
UNSAFE="$TMP/unsafe"
mkdir -p "$UNSAFE"
python3 - "$FRESH_A/tend.lock.json" "$UNSAFE/tend.lock.json" <<'PY'
import json, sys
lock = json.load(open(sys.argv[1]))
lock["manifest"]["path"] = "../escape.soil"
json.dump(lock, open(sys.argv[2], "w"), separators=(",", ":"))
PY
if run_tend "$UNSAFE" --arg materialize --arg --check >"$TMP/unsafe.out" 2>&1; then
  echo "FAIL: unsafe lock path accepted" >&2; exit 1
fi
grep -q 'unsafe locked path' "$TMP/unsafe.out"

echo "[5/7] corrupted and missing CAS objects are rejected"
CORRUPT="$TMP/corrupt-cas"
cp -R "$CAS" "$CORRUPT"
OBJ=$(find "$CORRUPT/blake3" -type f | sort | head -1)
printf '\ncorrupt\n' >> "$OBJ"
if run_tend_with_cas "$FRESH_A" "$CORRUPT" --arg cas --arg --check >"$TMP/corrupt.out" 2>&1; then
  echo "FAIL: corrupted CAS object accepted" >&2; exit 1
fi
grep -q 'corrupt CAS object' "$TMP/corrupt.out"
MISSING="$TMP/missing-cas"
cp -R "$CAS" "$MISSING"
rm "$(find "$MISSING/blake3" -type f | sort | head -1)"
if run_tend_with_cas "$FRESH_A" "$MISSING" --arg materialize --arg --check >"$TMP/missing.out" 2>&1; then
  echo "FAIL: missing CAS object accepted" >&2; exit 1
fi
grep -q 'missing CAS object' "$TMP/missing.out"

echo "[6/7] materialize refuses to overwrite a different source file"
REFUSE="$TMP/refuse"
mkdir -p "$REFUSE"
cp "$FRESH_A/tend.lock.json" "$REFUSE/tend.lock.json"
printf 'not the locked manifest\n' > "$REFUSE/tend.soil"
if run_tend "$REFUSE" --arg materialize >"$TMP/refuse.out" 2>&1; then
  echo "FAIL: materialize overwrote a different file" >&2; exit 1
fi
grep -q 'refusing to overwrite' "$TMP/refuse.out"
test "$(cat "$REFUSE/tend.soil")" = "not the locked manifest" \
  || { echo "FAIL: refused file was changed" >&2; exit 1; }

echo "[7/7] materialize is idempotent and context still computes"
run_tend "$FRESH_A" --arg materialize >/dev/null
test "$(run_context "$FRESH_A" smoke.soil)" = "42"
echo "TEND-CAS-OK lock=$first objects=6"
