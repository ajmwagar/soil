#!/bin/sh
# Install the pinned Loam release tarball after verifying its SHA256SUMS digest.
#
#   scripts/install-loam.sh [PREFIX]
#
# The release's per-archive .sha256 sidecars return 404; digests are pinned here
# from the release SHA256SUMS asset and checked before extraction.
set -eu
prefix=${1:-"$HOME/.local"}
tag=v0.1.0-soil-smyx.4
fail() { echo "$*" >&2; exit 1; }
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64)
    target=x86_64-unknown-linux-gnu
    digest=5b3b6f1ba16d0141bcdb0d843d73ff3e7747c03b7c7466db9d59b0aeed7430b1
    ;;
  Linux-aarch64)
    target=aarch64-unknown-linux-gnu
    digest=129ff53b947747f5ce182e9bd8b0715ac29a7bad4a3c87b524e39e28534504e9
    ;;
  Darwin-arm64)
    target=aarch64-apple-darwin
    digest=4878d382f461abff756d4e95952631446acb5f7095c86504a1263c7264614349
    ;;
  *) fail "No matching Loam asset for $(uname -s)-$(uname -m)" ;;
esac
for tool in curl tar; do
  command -v "$tool" >/dev/null || fail "Missing $tool"
done
tmp=$(mktemp -d "${TMPDIR:-/tmp}/loam-install.XXXXXX")
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
archive="loam-$tag-$target.tar.gz"
curl --proto '=https' --proto-redir '=https' -fsSL \
  "https://github.com/mycelium-linux/loam/releases/download/$tag/$archive" \
  -o "$tmp/$archive"
if command -v sha256sum >/dev/null 2>&1; then
  actual=$(sha256sum "$tmp/$archive")
else
  command -v shasum >/dev/null || fail "Missing sha256sum/shasum"
  actual=$(shasum -a 256 "$tmp/$archive")
fi
[ "${actual%% *}" = "$digest" ] || fail 'Loam archive digest mismatch'
mkdir "$tmp/unpack"
tar -xzf "$tmp/$archive" -C "$tmp/unpack"
root="$tmp/unpack/loam-$tag-$target"
[ -d "$root" ] || fail 'Unexpected Loam archive layout'
mkdir -p "$prefix/bin" "$prefix/share/loam" "$prefix/share/man/man1"
for binary in loam loamd loam-mcp loam-ble-host gitmycd gitmyc-askpass; do
  [ -f "$root/bin/$binary" ] && install -m 755 "$root/bin/$binary" "$prefix/bin/$binary"
done
if [ -d "$root/share/loam/wit" ]; then
  rm -rf "$prefix/share/loam/wit"
  cp -R "$root/share/loam/wit" "$prefix/share/loam/wit"
fi
for page in loam.1 loamd.1; do
  [ -f "$root/share/man/man1/$page" ] && install -m 644 "$root/share/man/man1/$page" "$prefix/share/man/man1/$page"
done
"$prefix/bin/loam" --help >/dev/null
printf 'Installed Loam %s into %s\n' "$tag" "$prefix"
