# Desktop-wide repository inventory

`tools/repo-inventory.mjs` is the first read-only slice of Desktop repository
governance. It reads existing sources only:

- Desktop project rows from `~/.config/fungos/desktops/*.toml`;
- local git metadata (`git worktree list`, `git status --porcelain=v1 -z`);
- the canonical GitMyc refs database (read-only SQLite query).

It does not create a registry, mutate refs, write records, or publish anything.
GitMyc remains the refs authority; `ProjectRef` remains the Desktop mapping;
`soil:records` remains the place for durable records when a later slice writes
state.

## Usage

```sh
node tools/repo-inventory.mjs \
  --root "$HOME/work" --root "$HOME/src" \
  --gitmyc-refs "$HOME/gitmyc/refs.sqlite3" \
  --out receipts/REPO-INVENTORY-1211.json --json
```

Each checkout row carries:

```text
project, host, mapping.source (gitmyc|remote-unmapped|local-only)
path, role (primary|worktree), branch, head, remote
policy (protected|feature|unmapped), managed_write (deny|allow|review)
dirty, staged, unstaged, untracked, conflicted
```

`protected` means `main`/`master`; `feature` means an existing feature namespace
(`feat/`, `fix/`, `pi/`, `release/`, `integration/`). `managed_write=deny` is the
projection of the existing GitMyc protected-ref policy, not a second policy
implementation.

## Test

```sh
node tools/repo-inventory.test.mjs
```

The test covers remote normalization, status counting, protected/feature
classification, local-only mapping, and a real temporary git worktree.
