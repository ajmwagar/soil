# Storage accounting and canonical VFS ingestion

Generated: 2026-12-12T07:49:23Z

## Per-node projection

| node | FS | before physical | after physical | unique CID bytes | CAS physical | cache physical | reclaimable candidate |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| agora-one | ext4,tmpfs | 139797397504 | 139787026432 | 3036138484 | 6504378368 | 127058350080 | 130495971328 |
| batty | ext4 | 1580130304 | 1580130304 | 8362195 | 32509952 | 1472225280 | 1496326144 |
| pris | ext4 | 9408733184 | 9408733184 | 391426644 | 441778176 | 5088940032 | 5137031168 |
| studio | expected apfs; unreachable | unknown | unknown | unknown | unknown | unknown | unknown |

Studio is unreachable; expected APFS and allocation are explicitly unknown, not zero.

## Canonical VFS ingestion

- Canonical root: `/home/ajmwagar/.local/share/fungos/worktree-backups`
- Canonical CAS: `/home/ajmwagar/.local/share/fungos-vfs`
- Dirty-burndown unresolved worktrees ingested with `soil-worktree-backup`; generated/build trees excluded by merged snapshot policy.
- ACL allow nodes: `agora-one`, `pris`, `batty`.
- Restore verified for `records-sync-materialization-ack`: `Cargo.lock` SHA-256 matched source exactly.
- Projection written and read back at `projections/storage-accounting/1211/latest.json` in the canonical VFS root.
- Agora canonical CAS after ingestion: logical +1,318,325 bytes, physical +1,462,272 bytes, unique referenced CIDs +64, unique CID logical +1,331,360 bytes. The small CAS growth versus the full backup payloads is CID deduplication, not missing data.

## Method

- Physical bytes use POSIX `st_blocks*512`; hardlinks and duplicate `(dev,inode)` are counted once.
- Git objects are measured once per common `.git` directory, not once per linked worktree.
- Mounts are grouped by `st_dev`; repeated paths do not add physical bytes.
- Shared/reflink extents are reported as `null` / `unmeasured`; not silently treated as zero.
- Caches and unreferenced CAS objects are reclaimable candidates only. No destructive cleanup, gc, eviction, reset, or clean was performed.

## Files

- `agora-{before,after}.json`, `batty-{before,after}.json`, `pris-{before,after}.json`, `studio-before.json`
- `agora-inventory-with-storage.json`
- `projection.json`
- `canonical-ingest/*.json` and `canonical-ingest/restore-verify.json`
