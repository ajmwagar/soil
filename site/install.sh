#!/bin/sh
set -eu
umask 077
rev=2bd4e601306abac688e22c83d6fba4e4c0716b30
soil_tag=v0.1.0-soil96t9.1
loam_tag=v0.1.0-soil-smyx.4
fail() { echo "$*" >&2; exit 1; }
case "$(uname -s)-$(uname -m)" in
 Linux-x86_64)
  target=x86_64-unknown-linux-gnu
  # Digest from the pinned Loam release SHA256SUMS asset.
  loam_digest=5b3b6f1ba16d0141bcdb0d843d73ff3e7747c03b7c7466db9d59b0aeed7430b1
  ;;
 Linux-aarch64)
  target=aarch64-unknown-linux-gnu
  # Digest from the pinned Loam release SHA256SUMS asset.
  loam_digest=129ff53b947747f5ce182e9bd8b0715ac29a7bad4a3c87b524e39e28534504e9
  ;;
 Darwin-arm64)
  target=aarch64-apple-darwin
  # Digest from the pinned Loam release SHA256SUMS asset.
  loam_digest=4878d382f461abff756d4e95952631446acb5f7095c86504a1263c7264614349
  ;;
 *) fail "No matching Loam asset for this system" ;;
esac
for tool in git curl cargo wasmtime python3 tar; do
 command -v "$tool" >/dev/null || fail "Missing $tool"
done
root="$HOME/.local/share/soil-kit/$rev-$loam_tag"
mkdir -p "$(dirname "$root")"
mkdir "$root" || fail "Cannot create $root. Existing installs are preserved."
cd "$root"
trap 'echo "Incomplete install in $root. Inspect before removing." >&2' EXIT

# Download and verify the pinned Loam release tarball directly. The release's
# per-archive .sha256 sidecars return 404; the digest below is from SHA256SUMS.
loam_archive="loam-$loam_tag-$target.tar.gz"
curl --proto '=https' --proto-redir '=https' -fsSL \
  "https://github.com/mycelium-linux/loam/releases/download/$loam_tag/$loam_archive" \
  -o "$loam_archive"
if command -v sha256sum >/dev/null; then
 actual=$(sha256sum "$loam_archive")
else
 actual=$(shasum -a 256 "$loam_archive")
fi
[ "${actual%% *}" = "$loam_digest" ] || fail 'Loam archive digest mismatch'
mkdir loam-unpack
tar -xzf "$loam_archive" -C loam-unpack
loam_root="$root/loam-unpack/loam-$loam_tag-$target"
[ -d "$loam_root" ] || fail 'Unexpected Loam archive layout'
mkdir -p "$root/bin" "$root/share/loam" "$root/share/man/man1"
for binary in loam loamd loam-mcp loam-ble-host; do
 if [ -f "$loam_root/bin/$binary" ]; then
  install -m 755 "$loam_root/bin/$binary" "$root/bin/$binary"
 fi
done
if [ -d "$loam_root/share/loam/wit" ]; then
 rm -rf "$root/share/loam/wit"
 cp -R "$loam_root/share/loam/wit" "$root/share/loam/wit"
fi
for page in loam.1 loamd.1; do
 if [ -f "$loam_root/share/man/man1/$page" ]; then
  install -m 644 "$loam_root/share/man/man1/$page" "$root/share/man/man1/$page"
 fi
done

git clone --quiet --depth 1 --branch "$soil_tag" https://github.com/ajmwagar/soil.git soil
[ "$(git -C soil rev-parse HEAD)" = "$rev" ] || fail 'Unexpected Soil commit'
pin=$(cat soil/bootstrap/soil-rust.commit)
[ "$pin" = 541fbae2b4307ae56ed8f6cbcc6ab687d62b9c0d ] || fail "Unexpected bootstrap revision"
git init -q soil-rust
git -C soil-rust fetch -q --depth 1 https://github.com/ajmwagar/soil-rust.git "$pin"
git -C soil-rust checkout -q --detach "$pin"
git -C soil-rust rev-parse HEAD > bootstrap-revision
(
 cd soil-rust
 CARGO_TARGET_DIR="$root/target" cargo build --locked -p soil-lang --bin soil-c --bin soil-run
 "$root/target/debug/soil-run" --prelude crates/soil-lang/stdlib/prelude.soil --call main ../soil/compiler/core.soil ../soil/compiler/main.soil --arg "$(cat ../soil/tests/runtime-smoke.soil)" > ../bytes.txt
)
python3 soil/scripts/bytes-to-wasm.py bytes.txt runtime.wasm
result=$(wasmtime run --invoke rt/test-cons runtime.wasm)
[ "$result" = 1 ] || fail "Runtime smoke test returned $result"
"$root/bin/loam" --help >/dev/null
for tool in soil-run soil-c; do ln -s "../target/debug/$tool" "bin/$tool"; done
trap - EXIT
printf 'Installed at %s\nAdd its bin directory to PATH.\n' "$root"
