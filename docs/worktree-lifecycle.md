# Worktree lifecycle: ownership, clocks and safe reclamation

`tools/worktree-lifecycle.mjs` is the Pulse-driven policy layer for
`mcp-c90a84dac6c752f5`. It is not a scheduler and not a worktree registry. The
keys come from the existing repository inventory; backup facts come from existing
`fpl.worktree-alert/v1` Records; Pulse runs `reconcile` on its existing loop.

## Durable state

`--state FILE` is a small ownership/lease/clock ledger. It is not the source of
worktree identity or backups. It records:

- owner, session, host and lease expiry;
- wall age, accumulated active execution, idle/progress/dirty/backup/review ages;
- last lease renewal and last reconcile.

`heartbeat` renews a lease and accumulates active time without killing turns or
time. A Director/owner can renew a legitimate long job.

## Clocks and decisions

Configurable defaults live in the state `policy` and are overridden only by
explicit config:

```text
lease_ms, wall_warn_ms, wall_escalate_ms, idle_warn_ms, idle_escalate_ms,
progress_stale_ms, dirty_warn_ms, backup_stale_ms, review_stale_ms,
bytes_warn, gb_hours_warn
```

`reconcile` emits `keep`, `escalate`, `blocked`, `quarantine-candidate` or
`reclaim-candidate`. An active lease is never reclaimed. A missing/failed backup
blocks reclamation. Dirty or unmerged work is quarantined, not discarded.

## Reclamation

`reclaim` is dry-run by default. `--apply` moves local materialization to a
quarantine directory; the verified backup, refs, index and dirty files remain
available there. Irreversible deletion requires both `--delete` and
`--approve-irreversible`.

## Pulse

`scripts/worktree-lifecycle-pulse.sh` is the command an owner may register with
the existing Pulse loop. It does not register itself. Live Pulse/Unibus activation
remains an owner gate.
