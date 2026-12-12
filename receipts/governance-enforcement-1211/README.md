# Managed branch enforcement and Desktop projection join — first slice

Epic: `mcp-3993dd35e97420d8`  
Worktree: `/home/ajmwagar/work/governance-1211`  
Branch: `feat/mcp-3993-governance-1211`  
Base: `bb9d8e200a466eee5b3705421627af31754de068`

## Managed feature-branch boundary

`crates/soil-gitmyc/src/local.rs` now enforces feature branches on the local
Git write path when `GITMYC_MANAGED_FEATURE_BRANCH=1` or
`MUSH_MANAGED_FEATURE_BRANCH=1` is set. It runs before `apply_staged`, `commit`,
`apply`, and `join`.

Policy:

- `main` / `master` denied as protected;
- only `feat/`, `fix/`, `pi/`, `release/`, `integration/` accepted;
- unrelated branches denied as non-feature;
- reads and unrelated host programs unaffected.

Actual canary against the built `gitmycd`:

```text
protected master apply -> exit 1, HEAD unchanged, file unchanged
feature branch apply   -> commit created, file changed
```

Evidence: `feature-branch-guard.txt`.

## Desktop projection joined to Records alerts

`tools/repo-inventory.mjs` now accepts:

- `--alerts FILE|DIR` for alert receipts;
- `--records-db PATH [--book NAME]` for the existing Records SQLite store.

It joins the `fpl.worktree-alert/v1` alert by
`(device/node, desktop, project, path)` onto the repository row. No second
alert store is created. Rows carry the full alert record plus summary counts
(`alerts`, `alert_dirty`, `alert_unreplicated`, `alert_stale`).

Actual canary used the merged `soil-worktree-backup` binary to write a real
Records alert, then inventory joined it:

```text
repositories=1 checkouts=1 dirty=1 alerts=1 alert_dirty=1
alert.kind=dirty alert.state=dirty
```

Evidence: `projection-canary/inventory.json`, `backup.json`, `alert.json`.

## Event-driven refresh

`tools/repo-inventory-watch.mjs` refreshes the projection when the existing
alert source changes. It watches the Records DB/alert receipt paths and writes
an atomic replacement inventory. It intentionally does not open a second
Unibus session: the backup crate owns Unibus publication; this watcher consumes
the durable alert record that the existing path writes.

Canary: watcher refreshed from the first alert to the second alert's newer
`backup_id` without restarting. Evidence: `projection-canary/watched.json` and
`projection-watch.log`.

## Blockers

- Live Unibus publish/subscription was not exercised; no authorized hub config
  was used. The backup crate's existing publish path remains the owner of the
  bus session.
- Cross-host restore remains unexercised from the backup slice.
- The feature-branch guard is opt-in via the managed env; the managed profile
  must set `GITMYC_MANAGED_FEATURE_BRANCH=1` or
  `MUSH_MANAGED_FEATURE_BRANCH=1` at the agent boundary.
