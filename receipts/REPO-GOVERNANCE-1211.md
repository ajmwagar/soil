# Desktop repository projection — first slice

Epic: `mcp-3993dd35e97420d8`  
Worktree: `/home/ajmwagar/work/repo-governance-1211`  
Branch: `feat/desktop-repo-inventory-1211`  
Base: `20a57444de60d0b137915309d7dc29bbf73f1f1e`

## Contract audit

The slice reuses the existing contracts rather than creating a repository
registry:

- `ProjectRef` / Desktop rows: project identity and checkout path.
- `mush worktree` / `soil:worktrees`: Desktop checkouts and worktree rows.
- GitMyc `refs` SQLite: canonical repo/branch authority and audit.
- `soil:records`: reserved for durable state in a later slice; this slice is
  read-only.
- Existing `refs::policy`: protected-ref enforcement at the forge boundary.

No new database, remote, model, or credential store was introduced.

## Agora-one inventory

Inventory receipt: `receipts/REPO-INVENTORY-1211.json`

```text
repositories   110
checkouts      227
dirty           58
staged         381
unstaged       124
untracked      332
conflicted       0
protected       26
local-only      76
Desktops         5
```

Canonical mapping:

```text
gitmyc           48 checkouts
remote-unmapped  103 checkouts
local-only        76 checkouts
```

The local managed harness worktrees are visible and clean:

```text
ajmwagar/soil  feat/pi-native-tools-integrated-1211  worktree  clean  feature  allow
ajmwagar/soil  feat/gitmyc-transport-integrated-1211 worktree  clean  feature  allow
local-only     fpl-managed-harnesses-consent-1209   primary   clean  feature  allow
local-only     fpl-pi-native-profile-1211           worktree  clean  feature  allow
```

The FPL harness rows remain local-only; no canonical remote exists (see the
separate FPL blocker receipt).

## Protected-ref / managed write denial test

Actual live GitMyc test using a scoped agent capability:

```text
repo            ajmwagar/factory-demo
target          refs/heads/master
before sha      5886f7175d6eafc6c462ecc1304fb8458e03951c
push result     HTTP 403
after sha       5886f7175d6eafc6c462ecc1304fb8458e03951c
```

The service refused the agent subject before forwarding. The remote ref did not
move. No force push was used and no protected ref was changed.

## Tests

```text
node tools/repo-inventory.test.mjs
repo-inventory: ok
```

## Boundaries

- Read-only inventory; no VFS/records writes yet. Remote userinfo and token
  query values are redacted before serialization.
- No dirty work discarded or published.
- No invented remotes.
- No duplicate registry.
- Backup/durable snapshot and Unibus alert emission remain for the next slice;
  coordination with backup lane `a9fd` is queued.
