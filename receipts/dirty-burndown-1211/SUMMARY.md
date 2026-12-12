# Dirty worktree burndown receipt

Generated: 2026-12-12T07:29:47Z

## Counts

- before dirty: **55**
- after dirty: **54** (before committing this report; this worktree then becomes clean)
- active owners: **2**
- durable unresolved backups: **17**

### Before classes

| class | count |
| --- | ---: |
| active-owner | 2 |
| generated-only | 8 |
| local-only-needs-remote-decision | 14 |
| needs-owner | 15 |
| protected-branch | 9 |
| review-candidate | 7 |

### After classes

| class | count |
| --- | ---: |
| active-owner | 2 |
| generated-only | 8 |
| local-only-needs-remote-decision | 14 |
| needs-owner | 14 |
| protected-branch | 8 |
| review-candidate | 8 |

## Actions taken

- Refreshed repository inventory and classified every dirty checkout.
- Committed the two reviewed duplicate JSON content-type worktrees on local archive branches; the change is already landed as `ajmwagar/soil-rust` `8082677`. No remote was invented.
- Queued owner coordination for live owners and matching historical sessions. No active worktree was edited.
- Backed up unresolved non-active intended work to the existing worktree backup/VFS path under `/home/ajmwagar/artifacts/dirty-burndown-1211` with generated/build trees excluded.
- Left protected branches, active owners, unknown user edits, and local-only/unmapped checkouts untouched.

## Exact blockers

See `after/REPORT.md` for one row per checkout. Generated-only and protected-branch rows are intentionally not committed or cleaned. Local-only rows require an owner remote decision. Review candidates require owner tests and normal landing.

## Durable backups

| target | backup id | staged/unstaged/untracked | excluded |
| --- | --- | --- | ---: |
| `deadwax-player-update` | `fca16e335dbe0b50fa5c1003993eaaa3d4a50930-1797060442007` | 0/3/0 | 0 |
| `fpl-claude-spore-1211` | `fe8e54f6b72d7ab9c005a2690a53c0c90d768d22-1797060441610` | 0/0/492 | 474 |
| `fpl-opencode-spore-1211` | `fb17d575f61cac070b0e8652bf8ddec4f42cc5ce-1797060441270` | 0/1/37 | 0 |
| `fungos-vfs-quic-metadata-only` | `7bc5373a43eb1ab79987e170f8bb1e7079da4125-1797060440481` | 0/1/1 | 0 |
| `holodeck-avatar-20261009` | `592b464863fd002d736c8d36ebdb2a086baad2dc-1797060442165` | 0/1/0 | 0 |
| `loam-desktop-adapter` | `cfbc6c90d78b63a33e212e1ff66a0d527de557de-1797060441835` | 0/1/0 | 0 |
| `mu-integrated-observatory-1211` | `265001fe206128495455c54666500fda4a813c86-1797060395944` | 0/3/6 | 0 |
| `mycelium-fix-topology` | `2638903e8c07c71fbc61405bb3196efa5fc6dd75-1797060441909` | 0/2/0 | 0 |
| `mycelium-release-gate` | `f631e7c3f9e422467f97d1176bd13b0369300e55-1797060442097` | 0/0/2 | 0 |
| `native-theseus-eng-1211` | `921ab34f3e8ccfe4ef825b15eebdaa72fbc6d279-1797060440817` | 3/0/0 | 0 |
| `records-sync-materialization-ack` | `b8c3d1900f5c10bf6e5bbbad35bec30e1a52388a-1797060440540` | 0/1/0 | 0 |
| `soil-jupyter-loam-image-attach-1209` | `3c08e80bd2e90f2bf400bf1758c7f0a8d2f2299c-1797060440111` | 0/0/8 | 1 |
| `soil-mu-gallery-canonical-1209` | `4503f773bccab00bb39f64bcde4c1ea7ea6cba29-1797060440405` | 0/4/23 | 0 |
| `soil-service-1211` | `ee54698923b1c07185a75d84d20b5c28d2b2d3b5-1797060440642` | 0/6/0 | 0 |
| `theseus-pi-watchdog-1211` | `bc8db567dc0eff2747b0edf9f2244e12e15482f9-1797060440894` | 0/3/0 | 0 |
| `theseus-session-resource` | `8279f4e196e42f39b3f311a4b5e053551ef5115c-1797060441762` | 0/5/2 | 0 |
| `theseus-telegram-pilot` | `1b726a03d6ae8dfa0ed2b146ecb43813c45296d4-1797060440742` | 0/2/2 | 0 |
