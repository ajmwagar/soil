#!/bin/sh
set -eu
dir=site/dist
if [ "${1:-}" = live ]; then
  dir=$(mktemp -d)
  trap 'rm -rf "$dir"' EXIT
  for file in index.html getting-started.html install.sh port.txt llms.txt llms-full.txt; do
    route="$file"
    if [ "$file" = index.html ]; then route=""; fi
    curl -fsSL --proto '=https' --proto-redir '=https' --max-time 20 "https://soil-lang.org/$route" -o "$dir/$file"
  done
fi
for file in install.sh port.txt; do cmp "site/$file" "$dir/$file"; done
sh -n "$dir/install.sh"
grep -Fq 'getting-started.html#install' "$dir/index.html"
if grep -Fq 'v0.0.1' "$dir/getting-started.html" "$dir/index.html" || grep -Fq 'dbbb6e9e' "$dir/getting-started.html" "$dir/index.html"; then
  echo 'Stale pre-v0.0.2 instructions remain' >&2
  exit 1
fi
for marker in 'soil:records' 'compare-and-swap' 'query' 'aggregate' 'changes' 'soil:vfs' 'soil:vfs-mut' 'soil:unibus' 'port.txt' 'v0.1.0-soil-smyx.5' '01a9b8b' 'v0.0.2' '48015bca' 'tend init spore hello' 'tend run --port 8799' 'tend repl' 'tend-smoke' 'http://127.0.0.1:8799/?image=preview' '--workspace DIR' 'loam:image' 'stay unverified' 'https://soil-lang.org/install.sh' 'Troubleshooting'; do
  grep -Fq -- "$marker" "$dir/getting-started.html" || { echo "Missing $marker" >&2; exit 1; }
done
for marker in 'Soil v0.0.2' 'loam doctor' 'soil-revision' 'tend init spore hello' 'tend run --port 8799' 'http://127.0.0.1:8799/?image=preview' 'tend repl' 'tend-smoke' 'roll back' 'loam:image' 'soil:records' 'https://soil-lang.org/docs/' 'No Python' 'Troubleshooting'; do
  grep -Fq -- "$marker" "$dir/llms.txt" || { echo "Missing $marker in llms.txt" >&2; exit 1; }
  grep -Fq -- "$marker" "$dir/llms-full.txt" || { echo "Missing $marker in llms-full.txt" >&2; exit 1; }
done
