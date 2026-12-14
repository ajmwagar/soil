#!/bin/sh
# Reproducible local build for the SymEngine plugin prototype.
#
# SymEngine is built from a pinned MIT-licensed source checkout in a bounded
# scratch directory; it is not installed system-wide and Loam is not rebuilt.
# Override these paths to use an existing SymEngine build.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SCRATCH=${SYMENGINE_SCRATCH:-/home/ajmwagar/work/mathlab-symengine-1211}
SRC=${SYMENGINE_SRC:-$SCRATCH/symengine-src}
PREFIX=${SYMENGINE_PREFIX:-$SCRATCH/symengine-install}
ADAPTER_TARGET=${ADAPTER_TARGET:-$SCRATCH/adapter-target}
CONSUMER_TARGET=${CONSUMER_TARGET:-$SCRATCH/consumer-target}
REV=76304e269d789d45e0cfcf51f954198586ef3058

if [ ! -d "$SRC/.git" ]; then
  git clone --depth 1 https://github.com/symengine/symengine.git "$SRC"
fi
if [ "$(git -C "$SRC" rev-parse HEAD)" != "$REV" ]; then
  git -C "$SRC" fetch --depth 1 origin "$REV"
  git -C "$SRC" checkout --detach "$REV"
fi
if [ ! -f "$PREFIX/lib/libsymengine.a" ]; then
  cmake -S "$SRC" -B "$SRC/build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DBUILD_TESTS=OFF -DBUILD_BENCHMARKS=OFF -DWITH_GMP=ON \
    -DINTEGER_CLASS=gmp -DWITH_SYMENGINE_RCP=ON \
    -DCMAKE_INSTALL_PREFIX="$PREFIX"
  ninja -C "$SRC/build" -j4
  ninja -C "$SRC/build" install
fi

mkdir -p "$HERE/bin" "$HERE/consumer"
g++ -std=c++17 -O2 -Wall -Wextra -I"$PREFIX/include" \
  "$HERE/sidecar/symengine_host.cpp" \
  "$PREFIX/lib/libsymengine.a" -lgmpxx -lgmp \
  -o "$HERE/bin/symengine-host"
chmod 755 "$HERE/bin/symengine-host"

FPL_BOB_LOCAL=1 CARGO_TARGET_DIR="$ADAPTER_TARGET" \
  cargo build --manifest-path "$HERE/adapter/Cargo.toml" --target wasm32-wasip2 --release
cp "$ADAPTER_TARGET/wasm32-wasip2/release/fpl_symbolic_adapter.wasm" "$HERE/module.wasm"

FPL_BOB_LOCAL=1 CARGO_TARGET_DIR="$CONSUMER_TARGET" \
  cargo build --manifest-path "$HERE/consumer/Cargo.toml" --target wasm32-wasip2 --release
cp "$CONSUMER_TARGET/wasm32-wasip2/release/fpl_symbolic_client.wasm" "$HERE/consumer/module.wasm"

cat > "$HERE/consumer/command.toml" <<'TOML'
schema = 1
[command]
name = "symbolic"
version = "0.1.0"
summary = "bounded SymEngine symbolic math through the installed fpl:symbolic/math provider"
module = "module.wasm"
requires = ["fpl:symbolic/math@0.1.0"]
[limits]
timeout_ms = 10000
max_stdout_bytes = 1048576
max_stderr_bytes = 65536
max_memory_bytes = 268435456
TOML

echo "built $HERE/module.wasm and $HERE/bin/symengine-host"
