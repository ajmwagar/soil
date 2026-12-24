#!/bin/sh
set -eu
umask 077
soil_rev=48015bca7af373f4a02026ff864f3404b36ee012
soil_rust_rev=01a9b8b143f685e8babe5258ac56e6a5adb1b794
loam_tag=v0.1.0-soil-smyx.5
fail() { echo "$*" >&2; exit 1; }
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64)
    target=x86_64-unknown-linux-gnu
    # Digest from the published Loam v0.1.0-soil-smyx.5 SHA256SUMS asset.
    loam_digest=83671a349c98e8cf68d5e17b398ca9a4167e5b36ece9562c51d105036cc1a03d
    ;;
  Linux-aarch64)
    target=aarch64-unknown-linux-gnu
    # Published in SHA256SUMS; not yet tested on this fixture.
    loam_digest=96a0bbf73053a0d2346df6b7b2dccee1728d6e0e4d023dd817bae1a2c094aaa2
    ;;
  Darwin-arm64)
    target=aarch64-apple-darwin
    # Published in SHA256SUMS; macOS remains unverified until tested.
    loam_digest=6efcb52c8185ef2baa4aea782d965fb67893486139396a5be85338dacb8becfd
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
printf '%s\n' "$loam_tag" > loam-tag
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
# 4. Install Soil sources and the Loam-native Tend tooling.
git init -q soil
git -C soil fetch -q --depth 1 --filter=blob:none https://github.com/ajmwagar/soil.git "$soil_rev"
git -C soil sparse-checkout init --cone >/dev/null
git -C soil sparse-checkout set core std compiler tools scripts >/dev/null
git -C soil checkout -q --detach "$soil_rev"
[ "$(git -C soil rev-parse HEAD)" = "$soil_rev" ] || fail 'Unexpected Soil commit'
git -C soil rev-parse HEAD > soil-revision
cp "$root/soil/tend.soil" "$root/share/soil/tend.soil"
cp -R "$root/soil/core" "$root/soil/std" "$root/soil/compiler" "$root/soil/tools" "$root/share/soil/"
cp "$root/soil-rust/crates/soil-lang/stdlib/prelude.soil" "$root/share/soil/prelude.soil"
mkdir -p "$root/var/tmp"

cat > "$root/bin/tend-image-runtime" <<'RUNTIME'
#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
WS=${LOAM_IMAGE_WORKSPACE:?LOAM_IMAGE_WORKSPACE is required}
cd "$WS"
exec "$ROOT/bin/loam" run --stream --workspace "$WS" --root "$ROOT/commands" soil \
  --prelude .tend/image/runtime/core/prelude.soil --call main \
  .tend/image/runtime/std/bindings/wasi-io.generated.soil \
  .tend/image/runtime/std/bindings/wasi-cli.generated.soil \
  .tend/image/runtime/std/wasi/stdio.soil \
  .tend/image/runtime/std/wasi/fs.soil \
  .tend/image/runtime/core/ui.soil \
  .tend/image/runtime/core/image.soil \
  .tend/image/runtime/tools/image/main.soil \
  .tend/image/app.soil \
  .tend/image/runtime/tools/tend/preview.soil
RUNTIME
chmod +x "$root/bin/tend-image-runtime"

cat > "$root/bin/tend" <<'TEND'
#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
SHARE="$ROOT/share/soil"
LOAM="$ROOT/bin/loam"
LOAMD="$ROOT/bin/loamd"
mkdir -p "$ROOT/var/tmp"
tmp="$ROOT/var/tmp/tend.$$"
trap 'rm -f "$tmp"' EXIT HUP INT TERM

run_soil() {
  : > "$tmp"
  for arg in "$@"; do printf '%s\n' "$arg" >> "$tmp"; done
  set -- --workspace "$PWD" --root "$ROOT/commands" --stream soil \
    --stdin --no-prelude --call main
  while IFS= read -r arg; do set -- "$@" --arg "$arg"; done < "$tmp"
  {
    cat "$SHARE/core/prelude.soil"
    printf '\n'
    for file in \
      std/bindings/wasi-io.generated.soil \
      std/bindings/wasi-cli.generated.soil \
      std/wasi/stdio.soil std/wasi/fs.soil \
      compiler/core.soil \
      tools/tend/manifest.soil tools/tend/dispatch.soil \
      std/bindings/soil-digest.soil \
      tools/tend/digest.soil tools/tend/lock.soil tools/tend/context.soil \
      tools/tend/api.soil tools/tend/run.soil tools/tend/init.soil \
      tools/tend/build.soil tools/tend/preview.soil tools/tend/main.soil; do
      cat "$SHARE/$file"
      printf '\n'
    done
  } | "$LOAM" run "$@"
}

preview_run() {
  port=8799
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --port)
        [ "$#" -ge 2 ] || { echo "tend run: --port needs a number" >&2; exit 2; }
        port=$2
        shift 2
        ;;
      *) echo "tend run: unknown option $1" >&2; exit 2 ;;
    esac
  done
  image="$PWD/.tend/image"
  state="$PWD/.tend/run"
  mkdir -p "$image" "$state"
  rm -rf "$image/runtime"
  mkdir -p "$image/runtime"
  cp -R "$SHARE/core" "$SHARE/std" "$SHARE/compiler" "$SHARE/tools" "$image/runtime/"
  run_soil prepare >/dev/null
  if [ -S "$state/loamd.sock" ]; then
    "$LOAMD" shutdown --socket "$state/loamd.sock" >/dev/null 2>&1 || true
    rm -f "$state/loamd.sock"
  fi
  LOAM_IMAGE_WORKSPACE="$PWD" "$LOAMD" serve \
    --root "$SHARE/tools/tend" \
    --web-listen "127.0.0.1:$port" \
    --socket "$state/loamd.sock" \
    --no-publish-leases \
    --image-runtime "$ROOT/bin/tend-image-runtime" \
    --log-dir "$state/logs" >"$state/loamd.log" 2>&1 &
  daemon=$!
  trap 'kill "$daemon" 2>/dev/null || true; wait "$daemon" 2>/dev/null || true; rm -f "$tmp"' EXIT HUP INT TERM
  n=0
  while [ ! -S "$state/loamd.sock" ] && [ "$n" -lt 100 ]; do sleep 0.1; n=$((n+1)); done
  if [ ! -S "$state/loamd.sock" ]; then
    cat "$state/loamd.log" >&2
    exit 1
  fi
  "$LOAMD" image start "$image" --id preview --socket "$state/loamd.sock" >"$state/image.json"
  url="http://127.0.0.1:$port/?image=preview"
  printf '%s\n' "$url" > "$state/url"
  printf 'Preview %s\n' "$url"
  wait "$daemon"
}

preview_repl() {
  image_id=preview
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --image)
        [ "$#" -ge 2 ] || { echo "tend repl: --image needs an id" >&2; exit 2; }
        image_id=$2
        shift 2
        ;;
      *) echo "tend repl: unknown option $1" >&2; exit 2 ;;
    esac
  done
  state="$PWD/.tend/run"
  if [ ! -S "$state/loamd.sock" ]; then
    echo "tend repl: no running preview; run tend run first" >&2
    exit 1
  fi
  [ -t 0 ] && printf 'Tend repl (image %s, Ctrl-D to exit)\n' "$image_id" >&2
  status=0
  while :; do
    [ -t 0 ] && printf '> ' >&2
    IFS= read -r line || break
    [ -n "$line" ] || continue
    out=$("$LOAMD" image eval "$image_id" "$line" --socket "$state/loamd.sock") || status=1
    printf '%s\n' "$out"
    case "$out" in
      *'"ok": false'*|*'"ok":false'*) ;;
      *)
        if printf '%s' "$line" | grep -Eq '^[[:space:]]*\((defun|defconst|defmacro)[[:space:]]'; then
          run_soil edit src/main.soil "$line" >/dev/null || status=1
        fi
        ;;
    esac
  done
  return "$status"
}

case "${1:-}" in
  run)
    shift
    preview_run "$@"
    ;;
  repl)
    shift
    preview_repl "$@"
    ;;
  *)
    rm -f build/module.wat build/world.txt build/embed.wasm
    run_soil "$@"
    [ -f build/module.wat ] || exit 0
    WORLD=$(cat build/world.txt 2>/dev/null || true)
    [ -n "$WORLD" ] || { printf '(err "build produced a module with no world")\n' >&2; exit 1; }
    if ! command -v wasm-tools >/dev/null 2>&1; then
      printf '(err "wasm-tools not found: build/module.wat left for a host that has it")\n' >&2
      exit 1
    fi
    wasm-tools component embed wit --world "$WORLD" build/module.wat -o build/embed.wasm
    wasm-tools component new build/embed.wasm -o module.wasm
    ;;
esac
TEND
chmod +x "$root/bin/tend"
install -m 755 "$root/soil/scripts/smoke-tend-preview.sh" "$root/bin/tend-smoke"

# 5. Prove hello through the installed Loam command registry.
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
