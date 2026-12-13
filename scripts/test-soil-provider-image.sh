#!/bin/sh
# SPDX-License-Identifier: MIT OR Apache-2.0
#
# Regression: a persistent external Soil image evaluates notebook cells through
# the canonical core/image server, keeps state, and calls the typed native
# fpl:engineering provider through Loam's normal plugin composition.
#
# Requirements:
#   LOAM_BIN   loam with `run --stream`
#   LOAMD_BIN  loamd (same commit as LOAM_BIN)
#   python3    test assertions only; no product runtime depends on it
#
# The provider sidecar binary checked into spores/engineering-native must be
# executable and must resolve the pinned Transmog/black_book owner crates.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
LOAM=${LOAM_BIN:-loam}
LOAMD=${LOAMD_BIN:-loamd}
WORK=$(mktemp -d)
SOCK="$WORK/loamd.sock"
PID=
cleanup() {
    if [ -n "$PID" ]; then
        "$LOAMD" shutdown --socket "$SOCK" >/dev/null 2>&1 || kill "$PID" 2>/dev/null || true
        wait "$PID" 2>/dev/null || true
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT INT TERM

mkdir -p "$WORK/commands/engineering-soil" "$WORK/image"
cp "$ROOT/spores/engineering-soil/command.toml" "$WORK/commands/engineering-soil/"
cp "$ROOT/spores/engineering-soil/module.wasm" "$WORK/commands/engineering-soil/"
cp "$ROOT/spores/engineering-soil/module.wasm" "$WORK/image/module.wasm"
cp "$ROOT/tests/fixtures/engineering-image/spore.toml" "$WORK/image/spore.toml"

export LOAM_IMAGE_COMMAND_ROOT="$WORK/commands"
export LOAM_IMAGE_SPORE_ROOT="$ROOT/spores"
export LOAM_IMAGE_COMMAND=soil-engineering
export LOAM_BIN="$LOAM"
"$LOAMD" serve --root "$WORK/commands" --root "$ROOT/spores" \
    --image-runtime "$ROOT/scripts/loam-image-command-runtime" \
    --socket "$SOCK" >"$WORK/daemon.log" 2>&1 &
PID=$!
for _ in $(seq 1 100); do [ -S "$SOCK" ] && break; sleep 0.1; done
[ -S "$SOCK" ] || { echo "loamd did not start"; cat "$WORK/daemon.log"; exit 1; }

"$LOAMD" image start "$WORK/image" --id engineering --socket "$SOCK" >/dev/null || {
    cat "$WORK/daemon.log"; exit 1;
}

python3 - "$ROOT" "$SOCK" "$LOAMD" <<'PY'
import json, os, subprocess, sys

root, sock, loamd = sys.argv[1:4]

def cell(source, timeout=180):
    run = subprocess.run(
        [loamd, "image", "eval", "engineering", source, "--socket", sock],
        capture_output=True, text=True, timeout=timeout,
    )
    try:
        envelope = json.loads(run.stdout)
    except ValueError:
        raise SystemExit(f"image eval returned no JSON: {run.stdout!r} {run.stderr!r}")
    if not envelope.get("ok"):
        return envelope
    return envelope.get("data", {})

def result(cell_result):
    if cell_result.get("ok") is False:
        return False, cell_result.get("error", "")
    data = cell_result.get("result", {})
    if "error" in data:
        return False, data["error"]
    return True, data.get("result", "")

ok, text = result(cell("(defun smyx-state () 41)"))
assert ok, text
ok, text = result(cell("(+ (smyx-state) 1)"))
assert ok and text == "42", (ok, text)

# A provider error is explicit, bounded, and does not discard live definitions.
ok, text = result(cell('(engineering/stackup 10.77 10.16 82.55 "nope")'))
assert not ok and "host error" in text, (ok, text)
ok, text = result(cell("(+ (smyx-state) 2)"))
assert ok and text == "43", (ok, text)

ok, text = result(cell('(engineering/stackup 10.77 10.16 82.55 "m")'))
assert ok and ":assembles false" in text and "-0.39000000000000057" in text, text
ok, text = result(cell("(engineering/fk 1000.0 600.0 0.7 -1.1)"))
assert ok and "1317.4787836862197" in text, text
ok, text = result(cell(
    "(let ((p (engineering/fk 1000.0 600.0 0.7 -1.1))) "
    "(engineering/ik 1000.0 600.0 (field p :pose) 0.0 0.0))"))
assert ok and ":converged true" in text and "0.0000007670661432009928" in text, text
ok, text = result(cell("(engineering/articulation 1000.0 600.0 0.0 0.0 1.0 -1.0 4)"))
assert ok and text.count(":elbow") == 4, text
ok, text = result(cell('(symbolic/derivative "x^3 - 3*x + 1" "x")'))
assert ok and ':expression "-3 + 3*x**2"' in text, text

# Geometry/DFM from the actual Transmog owner, inline so the image does not
# depend on a host filesystem preopen it was not granted.
design = open(os.path.join(root, "artifacts/journals-transmog-enclosure-1212/enclosure-coupon.ron"),
              encoding="utf-8").read()
ok, text = result(cell(f"(engineering/geometry {json.dumps(design)} \"enclosure-coupon\")"))
assert ok, text
assert "34622.364526613404" in text and "blocked" in text and "dfm" in text, text[:1000]

ok, text = result(cell("(+ (smyx-state) 1)"))
assert ok and text == "42", (ok, text)
print("soil provider image ok: persistent state, geometry/DFM, FK/IK, articulation, symbolic, explicit error")
PY

echo "soil provider image regression ok"
