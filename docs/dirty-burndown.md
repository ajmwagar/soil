# Dirty worktree burndown

`tools/dirty-burndown.mjs` classifies the existing read-only repository inventory by owner,
lifecycle state, file intent, and review readiness. It does not stage, commit, reset, clean,
delete, push, or alter any checkout.

```sh
node tools/repo-inventory.mjs --root "$HOME/work" --root "$HOME/src" \
  --gitmyc-refs "$HOME/gitmyc/refs.sqlite3" --out before-inventory.json
node tools/dirty-burndown.mjs --inventory before-inventory.json --out before
```

Classes:

- `active-owner`: a live Pi fleet session owns a worktree at or below its cwd. Do not touch.
- `blocked-conflict`: unresolved merge conflicts. The owner resolves them.
- `protected-branch`: local edits are on `main`/`master`. They must move to a feature branch.
- `local-only-needs-remote-decision`: no canonical remote. Preserve the work; do not invent a remote.
- `generated-only`: only ignored/build/cache paths are dirty. There is no intended source to commit.
- `review-candidate`: inactive feature branch with intended source or evidence. The owner must test
  and land through the normal review gates.
- `needs-owner`: no active owner or feature branch. Triage is required before any commit.

The tool writes `classification.json` and `REPORT.md`. Durable unresolved work is preserved with
the existing `soil-worktree-backup` VFS/CAS path, excluding generated output. No second backup
store, scheduler, or worktree registry is introduced.
