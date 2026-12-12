# Epic mcp-3993dd35e97420d8 — dirty worktree backup and alerts

Status: **first implementation slice qualified locally; cross-node restore and live Unibus publish remain blockers.**

## Audit

Existing VFS snapshot stores were read, not duplicated:

```text
/home/ajmwagar/.local/share/fungos-vfs     worktree list -> []
/home/ajmwagar/src/.fungos-vfs             worktree list -> []
/home/ajmwagar/fungos-handoff/vfs          one recorded worktree: main
```

GitMyc worktree/repository metadata:

```text
refs DB: /home/ajmwagar/gitmyc/refs.sqlite3
repos with refs: 6
```

Managed-harness local-only inventory case:

```text
targets: fpl-managed-harnesses-consent-1209,
         loki-inference-connections-1211,
         fpl-pi-native-profile-1211,
         pi-native-tools-1211
worktrees enumerated: 42
worktrees with no remote: fpl-managed-harnesses-consent-1209,
                          fpl-claude-spore-1211,
                          fpl-loki-catalog-1211,
                          fpl-pi-native-profile-1211,
                          loki-inference-connections-1211
missing-path metadata warnings: 9
VFS backup indexes: 0
```

Full JSON: `managed-harness-inventory.json`.

## Implementation

New crate: `crates/soil-worktree-backup`.

It is an orchestration layer over existing stores:

- content and manifests: `fungos-vfs` root, no second VFS;
- alerts: existing `soil::records_host::RecordsBookHost`;
- optional notification: existing Unibus client, guarded by an explicit config.

Commands:

```text
soil-worktree-backup inventory
soil-worktree-backup backup
soil-worktree-backup restore
soil-worktree-backup alert
soil-worktree-backup watch
soil-worktree-backup manifest
```

Properties:

- incremental: only Git-dirty paths are read; VFS content is reused by CID;
- staged, unstaged, deleted, and untracked paths are recorded with their Git
  index/worktree columns;
- refs are carried in a Git bundle, so restore can recreate local branches even
  when no remote has the commit, and restore checks out the recorded head before
  laying the dirty overlay;
- shallow/grafted repositories fall back to a current-branch or HEAD bundle;
  if Git cannot traverse even that, dirty files and the ref map are still
  preserved and the bundle error is reported per checkout;
- restore tries the manifest head first, then bundled refs; a bundle whose
  objects cannot materialize records `base_materialized=false` and a
  `checkout_error` instead of claiming equality;
- ACL: target and restore destination must be under an explicit authorized root;
  manifest `allow_nodes` gates restore;
- secret exclusions: built-in globs for `.env`, keys, SSH/AWS/GnuPG, credentials,
  tokens, secrets, KDBX and age files, plus caller-supplied globs;
- build/cache exclusions: `target`, `node_modules`, `.venv`, `dist`, `build`,
  `.cache`, `.next`, `vendor`, Python bytecode; these are reported separately
  from secret exclusions;
- dirty alert: working tree has uncommitted content;
- incomplete/partial bundle snapshots expose `backup_complete=false` and omit the
  reclaim-authorizing `backup_id`, so lifecycle policy treats them as blocked;
- unreplicated alert: no backup or backup older than the threshold;
- stale alert: HEAD/branch/refs differ from the last backup;
- `watch` emits only when the reason set changes; it does not back up, discard,
  publish, or push automatically.

No auto-discard, no auto-publish, no force push, no credential extraction.

## Projection join fields

The alert record now carries the projection identity and snapshot/event fields
requested in review, while keeping the original fields:

```text
desktop, project (owner/repo or path:<abs>), path, role, worktree_id
backup_id, manifest_path, last_backup_at_ms, last_replicated_at_ms, lag_ms,
replicas, acl_scope
excluded_count, excluded_reasons, excluded_patterns_digest
preserve.staged, preserve.untracked, preserve.refs
event_id, dedupe_key, severity, kind, first_seen_ms, last_seen_ms, message
```

Projection keys on `(device, desktop, project, path)` and reads the record from
the existing Records collection; no projection file or second alert store is
created by this crate. See `profile-alert.json` for the actual local-only case.

## Actual qualification

Dirty fixture test (`tests/backup.rs`):

- staged, unstaged, and untracked files preserved;
- `.env` and `id_rsa` excluded;
- refs restored (`refs/heads/master`, `refs/heads/feat/alpha`);
- staged path restored into the destination index;
- unauthorized node `gamma` denied by ACL;
- incremental second backup reuses unchanged content;
- alert record written to existing Records collection `worktree-alerts`;
- stale alert after HEAD moved.

Test output: `tests.txt`.

Actual local-only managed-harness case:

```text
target:  /home/ajmwagar/work/fpl-pi-native-profile-1211
branch:  feat/pi-native-profile-1211
head:    57d3de8eb1bb051667313b9cd416cfc4cedc20d2
remote:  none (no remote invented)
backup:  profile-backup.json
restore: profile-restore.json (node-b authorized; 8 refs, bundle)
alert:   profile-alert.json (state=current; dirty=false)
```

Offline convergence:

- `offline-sync.json`: existing `fungos-vfs sync pull` between two local roots
  over a local carrier wrapper; applied 3 entries, 288921 content bytes;
- `offline-restore.json`: restore from the peer root after sync; 8 refs, bundle.

## Blockers / limits

1. **Cross-host restore not exercised.** The second authorized node was a local
   destination/peer root on the same host. No separately authorized remote node
   was available for an actual cross-host restore. The manifest ACL, bundle and
   content are portable; the missing piece is an authorized peer target.
2. **Live Unibus publish not exercised.** The code path uses the existing
   `unibus-sdk` session and config, but no authorized hub config/token was used
   in this canary. Records alerts are tested; live publish remains a blocker.
3. **No automatic scheduler.** `watch` is an explicit process. Service
   installation/activation needs an owner decision.
4. **Existing VFS worktree recordings not migrated.** The canonical root has no
   worktree recordings; the existing `fungos-handoff` recording is left untouched.
5. **Projection handoff.** `878d6d07` is the projection owner; no projection files
   were edited. The alert record shape is `fpl.worktree-alert/v1` in collection
   `worktree-alerts`, ready for the projection to consume.
