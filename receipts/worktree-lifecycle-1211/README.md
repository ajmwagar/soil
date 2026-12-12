# Pulse worktree lifecycle — first slice

Epic: `mcp-3993dd35e97420d8`  
Task: `mcp-c90a84dac6c752f5`  
Worktree: `/home/ajmwagar/work/pulse-lifecycle-1211`  
Branch: `feat/mcp-c90a-pulse-lifecycle-1211`  
Base: `344c83f6aab018ffce8768f7c942b314148358ff`

## Audit

Reused existing sources only:

- Pulse CLI/loop (`mycelium pulse list/runs/add`) for invocation; no new scheduler.
- Desktop repository inventory and GitMyc refs as identity/lease keys.
- `fpl.worktree-alert/v1` Records from the merged backup slice as durable backup
  and dirty facts.
- No new worktree registry or remote.

## Implementation

- `tools/worktree-lifecycle.mjs`: durable ownership/lease ledger, wall/active/
  idle/progress/dirty/backup/review clocks, bytes and GB-hours, configurable
  warning/escalation policy, reconcile and safe reclaim.
- `scripts/worktree-lifecycle-pulse.sh`: wrapper for an existing Pulse loop; it
  does not register a scheduler.
- `docs/worktree-lifecycle.md`.

Active leases are `keep`; expired merged work with a verified backup is a
reclaim candidate; dirty/unmerged work is quarantined with files preserved;
missing backup is `blocked`. Irreversible deletion requires explicit approval.

## Tests and actual canary

```text
node tools/worktree-lifecycle.test.mjs
worktree-lifecycle: ok
```

Actual disposable canary used the merged `soil-worktree-backup` binary and the
merged inventory/Records alert path:

```text
active lease          keep
merged + dirty        quarantine-candidate
backup failure        blocked
quarantine preserved  true (tracked.txt retained)
```

Receipt: `summary.json` in this directory, with active/merged/failure/reclaim
JSON and state snapshots.

## Blockers

- Live Pulse registration and live Unibus publication were not performed; no
  scheduler was installed or duplicated.
- Cross-host restore remains unexercised from the backup slice.
- State is a durable ledger pointed at by `--state`; canonical migration to a
  VFS/Records-backed location is an owner decision for the next slice.
