#!/bin/sh
# Minimal selector over the existing versioned Soil install:
#   ~/.local/share/soil/versions/<version>  +  current symlink.
# It never downloads, installs, builds, or invents a package manager.
set -eu
PREFIX=${SOIL_PREFIX:-"$HOME/.local/share/soil"}
cmd=${1:-status}
shift || true

case "$cmd" in
  status)
    printf 'prefix %s\n' "$PREFIX"
    if [ -L "$PREFIX/current" ]; then
      printf 'current %s\n' "$(readlink "$PREFIX/current")"
    else
      printf 'current -\n'
    fi
    [ -d "$PREFIX/versions" ] || exit 0
    for d in "$PREFIX"/versions/*; do
      [ -d "$d" ] || continue
      printf 'version %s\n' "$(basename "$d")"
    done
    ;;
  select)
    version=${1:?usage: toolchain.sh select VERSION}
    dest="$PREFIX/versions/$version"
    [ -d "$dest" ] || { echo "unknown version: $version" >&2; exit 1; }
    [ -f "$dest/share/toolchain.soil" ] || [ -f "$PREFIX/../soil/toolchain.soil" ] || true
    if [ -L "$PREFIX/current" ]; then
      readlink "$PREFIX/current" > "$PREFIX/current.previous"
    fi
    tmp="$PREFIX/.current.$$"
    ln -s "$dest" "$tmp"
    mv -fh "$tmp" "$PREFIX/current"
    printf 'selected %s\n' "$version"
    ;;
  rollback)
    [ -f "$PREFIX/current.previous" ] || { echo "no previous version" >&2; exit 1; }
    prev=$(cat "$PREFIX/current.previous")
    [ -d "$prev" ] || { echo "previous target missing: $prev" >&2; exit 1; }
    tmp="$PREFIX/.current.$$"
    ln -s "$prev" "$tmp"
    mv -fh "$tmp" "$PREFIX/current"
    printf 'rolled back to %s\n' "$(basename "$prev")"
    ;;
  *) echo "usage: toolchain.sh status|select VERSION|rollback" >&2; exit 2 ;;
esac
