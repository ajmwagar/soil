# Storage accounting and canonical VFS ingestion

`tools/storage-accounting.mjs` is a read-only per-node accounting projection over the
Desktop repository inventory and the existing canonical VFS.

```sh
node tools/storage-accounting.mjs --node agora-one \
  --root "$HOME/work" --root "$HOME/src" \
  --inventory receipts/dirty-burndown-1211/final-inventory.json \
  --cas "$HOME/.local/share/fungos-vfs" \
  --vfs-root "$HOME/.local/share/fungos/worktree-backups" \
  --out receipts/storage-accounting-1211/agora-after.json
```

`scripts/storage-accounting-nodes.sh` runs Agora locally and Batty/Pris over SSH. The
Studio row is generated as `reachable:false`, `expected_filesystem:apfs`, and all
physical values unknown. It is never treated as zero.

## Categories

- `native_materialization`: checked-out worktree files, excluding `.git` and caches.
- `cache`: `target`, `target-*`, `node_modules`, `.venv`, `dist`, `build`, `.cache`,
  `.next`, `vendor`, Python bytecode, and test caches.
- `git_objects`: Git object store, counted once per common `.git` directory.
- `git_metadata`: refs, logs, worktree metadata, and other Git control files.
- `vfs_cas`: physical canonical CAS objects.
- `vfs_metadata` / `vfs_materialization`: VFS root state and materialized files.

Each category reports logical bytes and physical bytes (`st_blocks * 512`). Hardlinks
and duplicate `(device,inode)` entries are counted once. Checkout worktrees sharing a
common Git directory do not multiply object-store bytes. Filesystems are grouped by
`st_dev`; repeated mount paths do not add physical bytes.

## VFS accounting

The projection distinguishes:

- unique referenced CID content bytes;
- all unique CID content bytes present in the local CAS;
- canonical CAS physical allocation;
- referenced CID physical allocation;
- unreferenced CID physical allocation;
- missing referenced CID objects;
- VFS root metadata allocation.

Unreferenced CAS and cache bytes are **reclaimable candidates**, not an instruction to
delete. No gc, eviction, reset, clean, or deletion is performed.

## Shared / reflink allocation

Portable filesystem APIs do not expose per-file shared-extent ownership. The projection
therefore emits `shared_reflink_bytes: null` with `shared_reflink_status: unmeasured`,
plus a filesystem-specific reason. An unknown is never silently coerced to zero.

## Canonical ingestion

Dirty-burndown backups are written through the merged `soil-worktree-backup` path into:

```text
root: /home/ajmwagar/.local/share/fungos/worktree-backups
CAS:  /home/ajmwagar/.local/share/fungos-vfs
```

The per-node projection is stored at
`projections/storage-accounting/1211/latest.json` in that VFS root, using the same CAS.
No second VFS, CAS, records store, or scheduler is introduced.
