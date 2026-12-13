#!/bin/sh
# Reproducible local build for the bounded engineering provider.
#
# The native sidecar is built inside the local Transmog source export so its
# path/workspace dependencies and pinned black_book revision are exactly those
# of Transmog. Nothing is installed system-wide. The adapter/consumer are
# normal wasm32-wasip2 components.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
TM=${TRANS_MOG_ROOT:-/home/ajmwagar/tm-build-oXxDH8}
OCCT_PREFIX=${OCCT_PREFIX:-/home/ajmwagar/work/occt-prefix}
mkdir -p "$OCCT_PREFIX/include"
ln -sfn /usr/include/opencascade "$OCCT_PREFIX/include/opencascade"
ln -sfn /usr/lib/x86_64-linux-gnu "$OCCT_PREFIX/lib"

case "$OCCT_PREFIX" in
  /*) ;;
  *) echo "OCCT_PREFIX must be absolute" >&2; exit 2 ;;
esac
[ -f "$TM/Cargo.toml" ] || { echo "missing Transmog source export: $TM" >&2; exit 2; }

mkdir -p "$TM/crates/transmog-engineering-provider"
cp "$HERE/sidecar/Cargo.toml" "$HERE/sidecar/main.rs" "$TM/crates/transmog-engineering-provider/"
python3 - "$TM/Cargo.toml" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1])
s=p.read_text()
line='    "crates/transmog-engineering-provider",\n'
if line not in s:
    s=s.replace('    "crates/transmog-notebook-cfd",\n', '    "crates/transmog-notebook-cfd",\n'+line)
    p.write_text(s)
PY

OCCT_PREFIX="$OCCT_PREFIX" CARGO_NET_OFFLINE=true \
  cargo build --offline --release --manifest-path "$TM/Cargo.toml" \
  -p transmog-engineering-provider -j 4

mkdir -p "$HERE/bin" "$HERE/consumer"
cp "$TM/target/release/transmog-engineering-host" "$HERE/bin/transmog-engineering-host"
chmod 755 "$HERE/bin/transmog-engineering-host"

CARGO_NET_OFFLINE=true CARGO_TARGET_DIR="${ADAPTER_TARGET:-${TMPDIR:-/tmp}/engineering-adapter-target}" \
  cargo build --offline --target wasm32-wasip2 --release --manifest-path "$HERE/adapter/Cargo.toml"
cp "${ADAPTER_TARGET:-${TMPDIR:-/tmp}/engineering-adapter-target}/wasm32-wasip2/release/fpl_engineering_adapter.wasm" "$HERE/module.wasm"

CARGO_NET_OFFLINE=true CARGO_TARGET_DIR="${CONSUMER_TARGET:-${TMPDIR:-/tmp}/engineering-consumer-target}" \
  cargo build --offline --target wasm32-wasip2 --release --manifest-path "$HERE/consumer/Cargo.toml"
cp "${CONSUMER_TARGET:-${TMPDIR:-/tmp}/engineering-consumer-target}/wasm32-wasip2/release/fpl_engineering_client.wasm" "$HERE/consumer/module.wasm"

loam plugin pack "$HERE"
loam plugin verify "$HERE" --allow-unsigned-dev
echo "built $HERE/module.wasm, $HERE/bin/transmog-engineering-host and $HERE/consumer/module.wasm"
