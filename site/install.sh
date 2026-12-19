#!/bin/sh
set -eu
umask 077
soil_rev=2bd4e601306abac688e22c83d6fba4e4c0716b30
soil_rust_rev=01a9b8b143f685e8babe5258ac56e6a5adb1b794
loam_tag=v0.1.0-soil-smyx.4
wasmtime_tag=v48.0.11
fail() { echo "$*" >&2; exit 1; }
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64)
    target=x86_64-unknown-linux-gnu
    wasmtime_target=x86_64-linux
    # Digest from the pinned Loam release SHA256SUMS asset.
    loam_digest=5b3b6f1ba16d0141bcdb0d843d73ff3e7747c03b7c7466db9d59b0aeed7430b1
    wasmtime_digest=662d75719d9619feb70f4b365592c195dc9f62adf9707d4c7f10b0feac938192
    ;;
  Linux-aarch64)
    target=aarch64-unknown-linux-gnu
    wasmtime_target=aarch64-linux
    # Digest from the pinned Loam release SHA256SUMS asset.
    loam_digest=129ff53b947747f5ce182e9bd8b0715ac29a7bad4a3c87b524e39e28534504e9
    wasmtime_digest=b849d6f371f4affed3e2ad81183dfa0ce15db71e6fdf5f1c0c65f46cd0854ec7
    ;;
  Darwin-arm64)
    target=aarch64-apple-darwin
    wasmtime_target=aarch64-macos
    # Digest from the pinned Loam release SHA256SUMS asset.
    loam_digest=4878d382f461abff756d4e95952631446acb5f7095c86504a1263c7264614349
    wasmtime_digest=1fe542a81cdcd4e5fb48304142c04fede010d18e5a337111c6ba30594f477f18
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
# 4. Install the pinned Wasmtime binary used by the Tend filesystem wrapper.
wasmtime_archive="wasmtime-$wasmtime_tag-$wasmtime_target.tar.xz"
curl --proto '=https' --proto-redir '=https' -fsSL \
  "https://github.com/bytecodealliance/wasmtime/releases/download/$wasmtime_tag/$wasmtime_archive" \
  -o "$wasmtime_archive"
if command -v sha256sum >/dev/null 2>&1; then
  actual=$(sha256sum "$wasmtime_archive")
else
  actual=$(shasum -a 256 "$wasmtime_archive")
fi
[ "${actual%% *}" = "$wasmtime_digest" ] || fail 'Wasmtime archive digest mismatch'
tar -xJf "$wasmtime_archive" -C loam-unpack
wasmtime_bin="loam-unpack/wasmtime-$wasmtime_tag-$wasmtime_target/wasmtime"
[ -f "$wasmtime_bin" ] || fail 'Unexpected Wasmtime archive layout'
install -m 755 "$wasmtime_bin" "$root/bin/wasmtime"
rm -f "$wasmtime_archive"

# 5. Install Soil sources and a Tend wrapper for project scaffolding/building.
git init -q soil
git -C soil fetch -q --depth 1 --filter=blob:none https://github.com/ajmwagar/soil.git "$soil_rev"
git -C soil sparse-checkout init --cone >/dev/null
git -C soil sparse-checkout set core std compiler tools >/dev/null
git -C soil checkout -q --detach "$soil_rev"
[ "$(git -C soil rev-parse HEAD)" = "$soil_rev" ] || fail 'Unexpected Soil commit'
cp "$root/soil/tend.soil" "$root/share/soil/tend.soil"
cp -R "$root/soil/core" "$root/soil/std" "$root/soil/compiler" "$root/soil/tools" "$root/share/soil/"
cp "$root/soil-rust/crates/soil-lang/stdlib/prelude.soil" "$root/share/soil/prelude.soil"

cat > "$root/bin/tend" <<'TEND'
#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
SHARE="$ROOT/share/soil"
WASM="$ROOT/commands/soil/module.wasm"
[ -f "$WASM" ] || { echo "tend: missing $WASM" >&2; exit 1; }
tmp=$(mktemp "${TMPDIR:-/tmp}/soil-tend.XXXXXX")
trap 'rm -f "$tmp"' EXIT HUP INT TERM
for arg in "$@"; do printf '%s\n' "$arg" >> "$tmp"; done
set -- --prelude "$SHARE/core/prelude.soil" --call main \
  "$SHARE/std/bindings/wasi-io.generated.soil" \
  "$SHARE/std/bindings/wasi-cli.generated.soil" \
  "$SHARE/std/wasi/stdio.soil" "$SHARE/std/wasi/fs.soil" \
  "$SHARE/compiler/core.soil" \
  "$SHARE/tools/tend/manifest.soil" "$SHARE/tools/tend/dispatch.soil" \
  "$SHARE/tools/tend/run.soil" "$SHARE/tools/tend/init.soil" \
  "$SHARE/tools/tend/build.soil" "$SHARE/tools/tend/main.soil"
while IFS= read -r arg; do set -- "$@" --arg "$arg"; done < "$tmp"
rm -f build/module.wat build/world.txt build/embed.wasm
set +e
"$ROOT/bin/wasmtime" run --dir . --dir "$SHARE" "$WASM" "$@"
STATUS=$?
set -e
[ "$STATUS" -eq 0 ] || exit "$STATUS"
[ -f build/module.wat ] || exit 0
WORLD=$(cat build/world.txt 2>/dev/null || true)
[ -n "$WORLD" ] || { printf '(err "build produced a module with no world")\n' >&2; exit 1; }
if ! command -v wasm-tools >/dev/null 2>&1; then
  printf '(err "wasm-tools not found: build/module.wat left for a host that has it")\n' >&2
  exit 1
fi
wasm-tools component embed wit --world "$WORLD" build/module.wat -o build/embed.wasm
wasm-tools component new build/embed.wasm -o module.wasm
TEND
chmod +x "$root/bin/tend"

# 6. Prove hello through the installed Loam command registry.
hello=$(
  {
    cat "$root/share/soil/prelude.soil"
    printf '\n(defun main () (println "hello from Soil"))\n'
  } | "$root/bin/loam" run --root "$root/commands" --stream soil --stdin --no-prelude --call main
)
[ "$hello" = "hello from Soil" ] || fail "Hello smoke test returned: $hello"
"$root/bin/loam" --help >/dev/null
smoke="$root/.tend-init-smoke"
rm -rf "$smoke"
mkdir "$smoke"
(cd "$smoke" && "$root/bin/tend" init spore hello >/dev/null && test -f hello/tend.soil)
rm -rf "$smoke"
trap - EXIT
printf 'Installed at %s\nAdd its bin directory to PATH.\n' "$root"
