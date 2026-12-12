# VFS root audit and safe reclamation

`tools/root-audit.mjs` audits the canonical VFS root index by lease, mount,
process, ownership, content recoverability, and materialization. It is read-only
unless `--apply` is given with an exact `--allow-root` allowlist.

```sh
node tools/root-audit.mjs --node agora-one \
  --root-index "$HOME/.local/share/fungos-vfs/roots" \
  --cas "$HOME/.local/share/fungos-vfs" \
  --canonical-root "$HOME/.local/share/fungos/worktree-backups" \
  --out receipts/root-audit-1211/agora-before.json
```

Reclamation rules:

- only `disposable-metadata-candidate` roots may be removed;
- path must be in `/tmp`, `/home/ajmwagar/ttl-stress`, or `/home/ajmwagar/.cache`;
- no active lease, process reference, or mountpoint;
- all referenced CIDs must be present in the CAS;
- no materialized files;
- root is older than the minimum age (default 1 hour);
- exact path in `--allow-root`;
- SQLite metadata is backed up into the canonical VFS and read back with a
  matching SHA-256 before the root directory is removed.

CAS objects are never deleted. Materialized and unknown roots are left intact.
Per-root measured free-space deltas are separate from system-wide `df`, which can
be noisy while other fleet work is running.
