#!/usr/bin/env bash
# Disposable mock qualification. No provider login, token read, or global write.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT="$ROOT/receipts/qualification"
M="$ROOT/tools/profile-manager.mjs"
V=${FPL_VFS:-$HOME/.local/bin/fungos-vfs}
BASE=$(mktemp -d /tmp/fpl-harness-qual.XXXXXX)
mkdir -p "$OUT" "$BASE/cas" "$BASE/alpha" "$BASE/beta"
echo "$BASE" > "$OUT/base-path.txt"
for d in alpha beta; do
  node "$M" install --desktop-root "$BASE/$d" --desktop-id "$d" --profile "$ROOT/profiles/codex.json" --mock --cas "$BASE/cas" --vfs "$V" > "$OUT/$d-codex-install.json"
  node "$M" install --desktop-root "$BASE/$d" --desktop-id "$d" --profile "$ROOT/profiles/claude.json" --mock --cas "$BASE/cas" --vfs "$V" > "$OUT/$d-claude-install.json"
done
node "$M" mock-login --desktop-root "$BASE/alpha" --desktop-id alpha --harness codex --mock --cas "$BASE/cas" --vfs "$V" > "$OUT/alpha-codex-login.json"
node "$M" mock-login --desktop-root "$BASE/alpha" --desktop-id alpha --harness claude-code --mock --cas "$BASE/cas" --vfs "$V" > "$OUT/alpha-claude-login.json"
node "$M" status --desktop-root "$BASE/alpha" --desktop-id alpha --harness codex --cas "$BASE/cas" --vfs "$V" > "$OUT/alpha-codex-status.json"
node "$M" status --desktop-root "$BASE/beta" --desktop-id beta --harness codex --cas "$BASE/cas" --vfs "$V" > "$OUT/beta-codex-status.json"
set +e
node "$M" actual-login --desktop-root "$BASE/alpha" --desktop-id alpha --harness codex --mode device-code --cas "$BASE/cas" --vfs "$V" > "$OUT/alpha-codex-consent.json" 2> "$OUT/alpha-codex-consent.err"; echo $? > "$OUT/alpha-codex-consent.status"
node "$M" actual-login --desktop-root "$BASE/alpha" --desktop-id alpha --harness claude-code --mode official-login --cas "$BASE/cas" --vfs "$V" > "$OUT/alpha-claude-consent.json" 2> "$OUT/alpha-claude-consent.err"; echo $? > "$OUT/alpha-claude-consent.status"
set -e
printf 'user work survives\n' > "$BASE/alpha/home/codex/user-work.txt"
node "$M" mock-logout --desktop-root "$BASE/alpha" --desktop-id alpha --harness codex --mock --cas "$BASE/cas" --vfs "$V" > "$OUT/alpha-codex-logout.json"
node "$M" status --desktop-root "$BASE/alpha" --desktop-id alpha --harness codex --cas "$BASE/cas" --vfs "$V" > "$OUT/alpha-codex-status-after-logout.json"
node "$M" uninstall --desktop-root "$BASE/alpha" --desktop-id alpha --harness codex --cas "$BASE/cas" --vfs "$V" > "$OUT/alpha-codex-uninstall.json"
test -f "$BASE/alpha/home/codex/user-work.txt" && echo work_survived > "$OUT/alpha-codex-work-survived.txt"
node "$ROOT/tools/usage-normalizer.mjs" codex "$ROOT/fixtures/codex-usage.json" alpha > "$OUT/alpha-codex-usage.json"
node "$ROOT/tools/usage-normalizer.mjs" claude-otlp "$ROOT/fixtures/claude-otlp.json" alpha > "$OUT/alpha-claude-usage.json"
node "$ROOT/tests/normalizer.test.mjs" > "$OUT/normalizer-test.txt"
{ command -v codex || echo 'codex:not-installed'; command -v claude || echo 'claude:not-installed'; } > "$OUT/cli-presence.txt"
python3 "$ROOT/tools/summarize.py" "$OUT"
