#!/usr/bin/env bash
# Actual disposable canary for the managed Pi native tool profile.
#
# Two real Pi processes run concurrently against the same Mush root but
# different per-task worktrees. The script checks the VFS directly, resumes one
# Pi session under the same identity, revokes its worktree, and proves the
# snapshot still contains the unmerged edit after the checkout is gone.
#
# Usage: scripts/pi-native-canary.sh
# Env: PI_BIN, MUSH_BIN, AGENT_PROVIDER, AGENT_MODEL, KEEP=1
set -uo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
mush="${MUSH_BIN:-$HOME/.local/bin/mush}"
pi_bin="${PI_BIN:-$(command -v pi || true)}"
[ -n "$pi_bin" ] || pi_bin="$HOME/.pi/agent/bin/pi"
extension="$root/integrations/pi/mush.ts"
out="${CANARY_OUT:-$root/receipts/pi-native-canary-1211}"
work="${CANARY_WORK:-$(mktemp -d "${TMPDIR:-/tmp}/pi-native-canary.XXXXXX")}"
vfs="$work/vfs"
keep="${KEEP:-0}"
provider="${AGENT_PROVIDER:-opencode-go}"
model="${AGENT_MODEL:-deepseek-v4.1-flash}"
tools='mush,vfs_read,vfs_write,vfs_edit,vfs_grep,vfs_find,vfs_ls,vfs_diff,vfs_json,vfs_worktree,build,soil_repl,shroud_shell'

for bin in "$mush" "$pi_bin"; do
  if [ ! -x "$bin" ]; then echo "missing $bin" >&2; exit 2; fi
done
mkdir -p "$out" "$vfs" "$work/sessions" "$work/logs"
cleanup() {
  if [ "$keep" = "1" ]; then echo "kept $work" >&2; else rm -rf "$work"; fi
}
trap cleanup EXIT

seed() { "$mush" --root "$vfs" sh -c "$1" >/dev/null || { echo "seed failed: $1" >&2; exit 1; }; }
seed 'mkdir /workspace /workspace/task-a /workspace/task-b'
seed 'write /workspace/task-a/a.txt "base"'
seed 'write /workspace/task-b/a.txt "base"'
"$mush" --root "$vfs" worktree create /workspace/task-a --thread task-a --id task-a > "$out/worktree-a.json"
"$mush" --root "$vfs" worktree create /workspace/task-b --thread task-b --id task-b > "$out/worktree-b.json"

a_session="$(python3 -c 'import uuid; print(uuid.uuid4())')"
b_session="$(python3 -c 'import uuid; print(uuid.uuid4())')"
printf '%s\n' "$a_session" > "$out/session-a.id"
printf '%s\n' "$b_session" > "$out/session-b.id"

run_agent() {
  local session="$1" prompt="$2" log="$3"
  MUSH_MANAGED=1 MUSH_SCOPE=/workspace MUSH_ROOT="$vfs" MUSH_BIN="$mush" \
    PI_CODING_AGENT_SESSION_DIR="$work/sessions" \
    "$pi_bin" -p --session-id "$session" --session-dir "$work/sessions" \
      --no-builtin-tools --no-extensions --no-mcp --no-skills \
      --extension "$extension" --tools "$tools" \
      --provider "$provider" --model "$model" \
      --append-system-prompt "The shell and file tools are the managed native profile; paths are VFS-absolute under /workspace. Host bash/read/write are not available." \
      "$prompt" >"$log" 2>&1
}

echo "== two concurrent agents ==" >&2
run_agent "$a_session" \
  'Use only the native VFS tools. In /workspace/task-a/a.txt replace the exact line base with alpha using vfs_edit. Then read the file back. Reply with one line: A=<content>.' \
  "$work/logs/agent-a.log" &
pid_a=$!
run_agent "$b_session" \
  'Use only the native VFS tools. In /workspace/task-b/a.txt replace the exact line base with beta using vfs_edit. Then read the file back. Reply with one line: B=<content>.' \
  "$work/logs/agent-b.log" &
pid_b=$!
wait "$pid_a"; status_a=$?
wait "$pid_b"; status_b=$?
printf '%s\n%s\n' "$status_a" "$status_b" > "$out/agent-status.txt"

a_text="$("$mush" --root "$vfs" sh -c 'cat /workspace/task-a/a.txt' 2>/dev/null)"
b_text="$("$mush" --root "$vfs" sh -c 'cat /workspace/task-b/a.txt' 2>/dev/null)"
printf '%s\n' "$a_text" > "$out/result-a.txt"
printf '%s\n' "$b_text" > "$out/result-b.txt"
# The worktree head is a snapshot, not a live directory. Snapshot both before
# diffing so the check proves the edits are in the durable tree records.
"$mush" --root "$vfs" worktree snapshot task-a > "$out/snapshot-a.txt" 2>&1 || true
"$mush" --root "$vfs" worktree snapshot task-b > "$out/snapshot-b.txt" 2>&1 || true
"$mush" --root "$vfs" worktree diff task-a task-b > "$out/worktree-diff.txt" 2>&1 || true

echo "== build plane in the same VFS ==" >&2
seed 'mkdir /workspace/build /workspace/build/src'
seed "printf '[package]\\nname = \"probe\"\\nversion = \"0.1.0\"\\nedition = \"2021\"\\n' > /workspace/build/Cargo.toml"
seed "printf 'fn main() {}\\n' > /workspace/build/src/main.rs"
build_log="$out/build-plane.log"
{
  "$mush" --root "$vfs" sh -c 'cd /workspace/build && cargo check' 2>&1
  echo "cargo_exit=$?"
  "$mush" --root "$vfs" sh -c 'cd /workspace/build && fpl-bob status' 2>&1 || true
} > "$build_log"
build_ok=0
grep -q 'cargo_exit=0' "$build_log" && build_ok=1
printf '%s\n' "$build_ok" > "$out/build-ok.txt"

echo "== resume task-a under the same identity and revoke ==" >&2
run_agent "$a_session" \
  'Continue the same task. Append the line resumed to /workspace/task-a/a.txt with the native tools, then call vfs_worktree with action=revoke, id=task-a, thread=task-a. Reply with: resumed and revoked.' \
  "$work/logs/agent-a-resume.log"
status_resume=$?
printf '%s\n' "$status_resume" > "$out/resume-status.txt"

"$mush" --root "$vfs" worktree show task-a > "$out/worktree-a-after-revoke.json" 2>&1 || true
"$mush" --root "$vfs" worktree show task-b > "$out/worktree-b-after.txt" 2>&1 || true
# Compare the retained snapshot after the checkout is gone. A diff line here
# can only come from the durable tree record, not the removed directory.
"$mush" --root "$vfs" worktree diff task-a task-b > "$out/worktree-diff-after-revoke.txt" 2>&1 || true
"$mush" --root "$vfs" tree show "$(sed -n 's/.*head=\(blake3:[0-9a-f]*\).*/\1/p' "$out/snapshot-a.txt" | head -1)" > "$out/snapshot-a-tree.txt" 2>&1 || true
receipt="$out/revoke-receipt.json"
"$mush" --root "$vfs" sh -c 'cat /workspace/.pi/worktrees/task-a.json' > "$receipt" 2>/dev/null || true

# Read the first system entry from each session: the managed profile must have
# declared only the native tools, never bash/read/write/edit/grep/find/ls.
python3 - "$work/sessions" "$out/managed-tools.json" <<'PY'
import json, pathlib, sys
names = set()
for file in pathlib.Path(sys.argv[1]).glob("*.jsonl"):
    for line in file.read_text().splitlines():
        try: entry = json.loads(line)
        except json.JSONDecodeError: continue
        message = entry.get("message", {}) if entry.get("type") == "message" else {}
        if message.get("role") == "system":
            for tool in message.get("toolsAdded", []):
                names.add(tool.get("name"))
            break
pathlib.Path(sys.argv[2]).write_text(json.dumps(sorted(names), indent=2) + "\n")
PY

cp -f "$work/logs/"*.log "$out/" 2>/dev/null || true
python3 - "$out" "$status_a" "$status_b" "$status_resume" "$a_text" "$b_text" <<'PY'
import json, pathlib, sys
out = pathlib.Path(sys.argv[1])
status_a, status_b, status_resume = map(int, sys.argv[2:5])
a_text, b_text = sys.argv[5:7]
diff = (out / "worktree-diff.txt").read_text() if (out / "worktree-diff.txt").exists() else ""
after = (out / "worktree-diff-after-revoke.txt").read_text() if (out / "worktree-diff-after-revoke.txt").exists() else ""
snapshot = (out / "snapshot-a.txt").read_text() if (out / "snapshot-a.txt").exists() else ""
snapshot_b = (out / "snapshot-b.txt").read_text() if (out / "snapshot-b.txt").exists() else ""
resume_log = (out / "agent-a-resume.log").read_text() if (out / "agent-a-resume.log").exists() else ""
tree = (out / "snapshot-a-tree.txt").read_text() if (out / "snapshot-a-tree.txt").exists() else ""
head_a = snapshot.split("head=", 1)[1].strip() if "head=" in snapshot else ""
head_b = snapshot_b.split("head=", 1)[1].strip() if "head=" in snapshot_b else ""
receipt = json.loads((out / "revoke-receipt.json").read_text()) if (out / "revoke-receipt.json").stat().st_size else {}
managed = json.loads((out / "managed-tools.json").read_text())
forbidden = {"bash", "powershell", "read", "write", "edit", "grep", "find", "ls"}
checks = {
    "agent_a_exit_zero": status_a == 0,
    "agent_b_exit_zero": status_b == 0,
    "resume_exit_zero": status_resume == 0,
    "isolated_a": "alpha" in a_text and "beta" not in a_text,
    "isolated_b": "beta" in b_text and "alpha" not in b_text,
    "worktree_diff_detected": "~ a.txt" in diff,
    "independent_worktree_heads": bool(head_a) and bool(head_b) and head_a != head_b,
    "resume_loaded_existing_session": bool(resume_log) and "No project session found" not in resume_log,
    "revoked_identity_retained": (out / "worktree-a-after-revoke.json").stat().st_size > 0,
    "unmerged_work_preserved": "~ a.txt" in after and bool(snapshot.strip()) and bool(tree.strip()),
    "revoke_receipt": receipt.get("schema") == "fpl.pi.worktree-revoke@1" and receipt.get("unmerged_work_preserved") is True,
    "host_tools_absent": not (forbidden & set(managed)),
    "cargo_build_ok": (out / "build-ok.txt").read_text().strip() == "1",
}
summary = {
    "schema": "fpl.pi.native-tools-canary@1",
    "ok": all(checks.values()),
    "checks": checks,
    "sessions": {"a": (out / "session-a.id").read_text().strip(), "b": (out / "session-b.id").read_text().strip()},
    "worktree_diff": diff.strip().splitlines(),
    "worktree_diff_after_revoke": after.strip().splitlines(),
    "snapshot_a": snapshot.strip(),
    "snapshot_b": snapshot_b.strip(),
    "snapshot_a_tree": tree.strip().splitlines()[:8],
    "content_a_before_revoke": a_text.strip(),
    "content_b": b_text.strip(),
    "managed_tools": managed,
    "revoke_receipt": receipt,
}
(out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
print(json.dumps(summary, indent=2))
sys.exit(0 if summary["ok"] else 1)
PY
summary_status=$?

# Keep the raw agent logs beside the machine summary. They are model output,
# never credentials; the canary's own leak scan below is the guard.
cp -f "$work/logs/"*.log "$out/" 2>/dev/null || true
python3 - "$out" <<'PY'
import pathlib, re, sys
out = pathlib.Path(sys.argv[1])
pattern = re.compile(r'(?i)(bearer\s+[A-Za-z0-9._-]{8,}|sk-[A-Za-z0-9._-]{8,}|api[_-]?key\s*[:=]\s*[^\s]+)')
for file in out.glob("*"):
    if not file.is_file():
        continue
    try: text = file.read_text(errors="ignore")
    except OSError: continue
    if pattern.search(text):
        print(f"leak scan failed: {file.name}", file=sys.stderr)
        sys.exit(1)
(out / "leak-scan.txt").write_text("ok: no credential-shaped strings\n")
PY
leak_status=$?
[ "$leak_status" -eq 0 ] || exit "$leak_status"
exit "$summary_status"
