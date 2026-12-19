#!/bin/sh
set -eu
dir=site/dist
if [ "${1:-}" = live ]; then
  dir=$(mktemp -d)
  trap 'rm -rf "$dir"' EXIT
  for file in index.html getting-started.html install.sh port.txt; do
    route="$file"
    if [ "$file" = index.html ]; then route=""; fi
    curl -fsSL --proto '=https' --proto-redir '=https' --max-time 20 "https://soil-lang.org/$route" -o "$dir/$file"
  done
fi
for file in install.sh port.txt; do cmp "site/$file" "$dir/$file"; done
sh -n "$dir/install.sh"
grep -Fq 'getting-started.html#install' "$dir/index.html"
if grep -Fq 'v0.0.1' "$dir/getting-started.html" "$dir/index.html"; then
  echo 'Stale v0.0.1 instructions remain' >&2
  exit 1
fi
for marker in 'soil:records' 'compare-and-swap' 'query' 'aggregate' 'changes' 'soil:vfs' 'soil:vfs-mut' 'soil:unibus' 'port.txt' 'v0.1.0-soil-smyx.5' '01a9b8b' 'dbbb6e9e' 'tend init spore hello' 'tend run --port 8799' 'tend repl' 'tend-smoke' 'http://127.0.0.1:8799/?image=preview' '--workspace DIR' 'loam:image' 'Apple Silicon and Linux ARM64 are unverified' 'https://soil-lang.org/install.sh' 'Troubleshooting'; do
  grep -Fq -- "$marker" "$dir/getting-started.html" || { echo "Missing $marker" >&2; exit 1; }
done
