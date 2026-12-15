#!/usr/bin/env bash
# Build the native acquisition sidecar + wasm adapter into the Spore package
# directory, refresh the lock, and optionally pack/install it.
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
package="$repo/crates/fungos-torrent/spore"
profile=${PROFILE:-release}
cargo_flags=()
if [[ "$profile" == "release" ]]; then
  cargo_flags+=(--release)
fi

cargo build -p fungos-torrent --features vfs --bin soil-acquisition "${cargo_flags[@]}" --manifest-path "$repo/Cargo.toml"
sidecar="$repo/target/$profile/soil-acquisition"
install -m 0755 "$sidecar" "$package/bin/acquisition-sidecar"

cargo build --target wasm32-wasip2 --bin acquisition-spore-guest "${cargo_flags[@]}" \
  --manifest-path "$package/guest/Cargo.toml"
cp "$package/guest/target/wasm32-wasip2/$profile/acquisition-spore-guest.wasm" "$package/module.wasm"

"$repo/target/debug/soil-spore" lock "$package"
"$repo/target/debug/soil-spore" check "$package"
digest=$("$repo/target/debug/soil-spore" check "$package" | awk '{print $NF}')
echo "package=$package digest=$digest"

if [[ "${1:-}" == "--pack" || "${2:-}" == "--pack" ]]; then
  out=${ACQUISITION_SPORE_OUT:-"$package/acquisition-0.1.0.spore"}
  "$repo/target/debug/soil-spore" pack "$package" -o "$out"
  echo "packed=$out"
fi
