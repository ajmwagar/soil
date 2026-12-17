#!/bin/sh
set -eu
umask 077
soil_rust_rev=01a9b8b143f685e8babe5258ac56e6a5adb1b794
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
for tool in git curl cargo tar; do
  command -v "$tool" >/dev/null || fail "Missing $tool"
done
if command -v rustup >/dev/null 2>&1; then
  rustup target list --installed | grep -qx wasm32-wasip2 || \
    fail "Missing Rust target wasm32-wasip2; run: rustup target add wasm32-wasip2"
fi
root="$HOME/.local/share/soil-kit/$soil_rust_rev-$loam_tag"
mkdir -p "$(dirname "$root")"
mkdir "$root" || fail "Cannot create $root. Existing installs are preserved."
cd "$root"
trap 'echo "Incomplete install in $root. Inspect before removing." >&2' EXIT

# 1. Install the pinned Loam release. The release's per-archive .sha256
# sidecars return 404; verify directly against the pinned SHA256SUMS digest.
loam_archive="loam-$loam_tag-$target.tar.gz"
curl --proto '=https' --proto-redir '=https' -fsSL \
  "https://github.com/mycelium-linux/loam/releases/download/$loam_tag/$loam_archive" \
  -o "$loam_archive"
if command -v sha256sum >/dev/null 2>&1; then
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
for binary in loam loamd loam-mcp loam-ble-host gitmycd gitmyc-askpass; do
  if [ -f "$loam_root/bin/$binary" ]; then
    install -m 755 "$loam_root/bin/$binary" "$root/bin/$binary"
  fi
done
if [ -d "$loam_root/share/loam/wit" ]; then
  cp -R "$loam_root/share/loam/wit" "$root/share/loam/wit"
fi
for page in loam.1 loamd.1; do
  if [ -f "$loam_root/share/man/man1/$page" ]; then
    install -m 644 "$loam_root/share/man/man1/$page" "$root/share/man/man1/$page"
  fi
done

# 2. Build the existing soil-wasm component at the reviewed soil-rust pin.
git init -q soil-rust
git -C soil-rust fetch -q --depth 1 https://github.com/ajmwagar/soil-rust.git "$soil_rust_rev"
git -C soil-rust checkout -q --detach "$soil_rust_rev"
[ "$(git -C soil-rust rev-parse HEAD)" = "$soil_rust_rev" ] || fail 'Unexpected soil-rust commit'
git -C soil-rust rev-parse HEAD > soil-rust-revision
(
  cd soil-rust
  CARGO_TARGET_DIR="$root/target" cargo build --locked --release \
    -p soil-wasm --target wasm32-wasip2
)

# 3. Register the component as a Loam command named soil.
mkdir -p "$root/commands/soil" "$root/share/soil"
cp "$root/target/wasm32-wasip2/release/soil-wasm.wasm" "$root/commands/soil/module.wasm"
cat > "$root/commands/soil/command.toml" <<'TOML'
schema = 1
[command]
name = "soil"
version = "0.1.0"
summary = "Soil bootstrap interpreter component"
module = "module.wasm"
[limits]
timeout_ms = 300000
max_stdout_bytes = 67108864
max_stderr_bytes = 4194304
max_memory_bytes = 1073741824
TOML
cp "$root/soil-rust/crates/soil-lang/stdlib/prelude.soil" "$root/share/soil/prelude.soil"

# 4. Prove hello through the installed Loam command registry.
hello=$(
  {
    cat "$root/share/soil/prelude.soil"
    printf '\n(defun main () (println "hello from Soil"))\n'
  } | "$root/bin/loam" run --root "$root/commands" --stream soil --stdin --no-prelude --call main
)
[ "$hello" = "hello from Soil" ] || fail "Hello smoke test returned: $hello"
"$root/bin/loam" --help >/dev/null
trap - EXIT
printf 'Installed at %s\nAdd its bin directory to PATH.\n' "$root"
