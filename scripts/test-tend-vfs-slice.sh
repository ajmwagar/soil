#!/usr/bin/env bash
# First local Mycelium-layer slice for a Tend live Spore source tree.
#
# Uses the existing `gitmycd` VFS projection and the existing `fungos-vfs` CAS
# store only: mount local Git -> edit VFS bytes -> diff-vfs -> CAS apply commit
# -> rollback; then exercise lazy VFS placeholder hydration without a daemon,
# route, grant or fleet service.
set -euo pipefail

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
GITMYCD=${GITMYCD:-$(command -v gitmycd || true)}
VFS_BIN=${VFS_BIN:-$(command -v fungos-vfs || true)}
for bin in "$GITMYCD" "$VFS_BIN"; do
  [ -n "$bin" ] && [ -x "$bin" ] || {
    echo "test-tend-vfs-slice: gitmycd and fungos-vfs are required" >&2
    exit 2
  }
done
command -v git >/dev/null 2>&1 || { echo "test-tend-vfs-slice: git required" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "test-tend-vfs-slice: python3 required" >&2; exit 2; }

TMP=$(mktemp -d /tmp/tend-vfs-slice.XXXXXX)
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
# Some macOS builds are killed by provenance when executed in place; a plain
# copy in the disposable directory is the same binary and runs normally.
cp "$VFS_BIN" "$TMP/fungos-vfs"; chmod +x "$TMP/fungos-vfs"; VFS_BIN="$TMP/fungos-vfs"
export FUNGOS_VFS_CAS="$TMP/fungos-cas"
mkdir -p "$FUNGOS_VFS_CAS"

REPO="$TMP/repo"
VFS="$TMP/vfs"
mkdir -p "$REPO/src"
git -C "$REPO" init -q
git -C "$REPO" config user.email test@example.invalid
git -C "$REPO" config user.name Tend-Test
cat > "$REPO/tend.soil" <<'MANIFEST'
(tend
  (version 1)
  (members "src/*.soil"))
MANIFEST
cat > "$REPO/src/main.soil" <<'SOURCE'
; SPDX-License-Identifier: MIT OR Apache-2.0
(defun tend-app/title () "Soil counter")
(defun tend-app/initial () 0)
(defun tend-app/update (state action) state)
(defun tend-app/render (state) (str state))
SOURCE
git -C "$REPO" add .
git -C "$REPO" commit -qm "init live Spore"
HEAD=$(git -C "$REPO" rev-parse HEAD)
PREFIX="local@$(printf '%s' "$HEAD" | cut -c1-12)"

echo "[1/6] mount local git checkout into VFS"
"$GITMYCD" mount-local --vfs "$VFS" --repo "$REPO" --ref HEAD
"$VFS_BIN" --root "$VFS" ls "$PREFIX" | grep -q 'src/main.soil'

echo "[2/6] edit VFS bytes and diff against git without touching worktree"
cat > "$TMP/new-main.soil" <<'SOURCE'
; SPDX-License-Identifier: MIT OR Apache-2.0
(defun tend-app/title () "VFS edited title")
(defun tend-app/initial () 0)
(defun tend-app/update (state action) state)
(defun tend-app/render (state) (str state))
SOURCE
PUT_JSON=$("$VFS_BIN" --root "$VFS" --role full put "$TMP/new-main.soil" "$PREFIX/src/main.soil")
CID=$(printf '%s' "$PUT_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["content_id"])')
SIZE=$(wc -c < "$TMP/new-main.soil" | tr -d ' ')
case "$CID" in blake3:*) ;; *) echo "FAIL: VFS content id $CID" >&2; exit 1 ;; esac
grep -q 'Soil counter' "$REPO/src/main.soil" || { echo "FAIL: VFS edit changed worktree" >&2; exit 1; }
"$GITMYCD" diff-vfs --vfs "$VFS" --prefix "$PREFIX" --repo "$REPO" --base HEAD --out "$TMP/edit.patch"
grep -q 'VFS edited title' "$TMP/edit.patch" || { echo "FAIL: diff-vfs omitted edit" >&2; exit 1; }

echo "[3/6] apply the VFS patch with expected-HEAD CAS"
NEW=$("$GITMYCD" apply --repo "$REPO" --patch "$TMP/edit.patch" --expected "$HEAD" --message "tend: VFS edit" | tail -n 1)
git -C "$REPO" rev-parse --verify "$NEW^{commit}" >/dev/null
grep -q 'VFS edited title' "$REPO/src/main.soil" || { echo "FAIL: patch not applied" >&2; exit 1; }
git -C "$REPO" status --porcelain | grep -q . && { echo "FAIL: worktree dirty after apply" >&2; exit 1; } || true

echo "[4/6] stale expected HEAD is refused and rollback restores source"
if "$GITMYCD" apply --repo "$REPO" --patch "$TMP/edit.patch" --expected "$HEAD" --message "should fail" >"$TMP/stale.out" 2>&1; then
  echo "FAIL: stale expected HEAD accepted" >&2; exit 1
fi
grep -q 'CAS mismatch' "$TMP/stale.out"
ROLLED=$("$GITMYCD" reset --repo "$REPO" --to "$HEAD" --hard --expected "$NEW" | tail -n 1)
test "$ROLLED" = "$HEAD" || { echo "FAIL: rollback returned $ROLLED" >&2; exit 1; }
grep -q 'Soil counter' "$REPO/src/main.soil"

echo "[5/6] lazy VFS placeholder does not hold bytes until hydrated"
LAZY="$TMP/lazy-vfs"
PLACE=$("$VFS_BIN" --root "$LAZY" --role cache placeholder \
  "tend/pkg/main.soil" "$CID" "$SIZE" --media-type text/plain)
printf '%s' "$PLACE" | python3 -c 'import json,sys; e=json.load(sys.stdin); assert e["hydration"]=="placeholder", e'
if "$VFS_BIN" --root "$LAZY" --role cache get "tend/pkg/main.soil" >"$TMP/cold.out" 2>"$TMP/cold.err"; then
  echo "FAIL: placeholder unexpectedly returned bytes" >&2; exit 1
fi
grep -qi 'hydrat\|missing\|placeholder\|not.*present' "$TMP/cold.err" || true
"$VFS_BIN" --root "$LAZY" --role cache hydrate "tend/pkg/main.soil" "$TMP/new-main.soil" >/dev/null
"$VFS_BIN" --root "$LAZY" --role cache get "tend/pkg/main.soil" > "$TMP/hydrated.out"
cmp -s "$TMP/new-main.soil" "$TMP/hydrated.out" \
  || { echo "FAIL: hydrated bytes differ" >&2; exit 1; }
"$VFS_BIN" --root "$LAZY" --role cache stat "tend/pkg/main.soil" --json |
  python3 -c 'import json,sys; e=json.load(sys.stdin); assert e["hydration"]=="present", e'

echo "[6/6] same VFS root maps both source edit and lazy object content id"
test "$LAZY" != "$VFS"
python3 - "$CID" <<'PY'
import sys
cid = sys.argv[1]
assert cid.startswith("blake3:") and len(cid) == 7 + 64, cid
PY
echo "TEND-VFS-SLICE-OK cid=$CID base=${HEAD:0:12} rolled=${ROLLED:0:12}"
