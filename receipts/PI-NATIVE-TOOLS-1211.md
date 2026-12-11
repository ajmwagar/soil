# Mycelium-native Pi tool profile and managed worktrees

Task: `mcp-5ab46258cd3b473e` (parent epic `mcp-dbec2f0074b7f2ff`)  
Worker: `878d6d07-63ad-4474-a39c-b64e3e38c6dd`  
Worktree: `/home/ajmwagar/work/pi-native-tools-1211`  
Branch: `feat/pi-native-tools-1211`  
Base: `d4593f7` (`pi/soil-process`)  
Coordinated owner: Pi lane `a9fd6ede-4b50-4d13-9405-0618f8dffcbe`; no competing edits to its
`fpl-acp-canonical-1211` worktree.

## What changed

`integrations/pi/mush.ts` is the canonical Pi extension; this lane hardens it rather than
creating a second file-tool or worktree registry.

- **Closed managed loadout.** `MUSH_MANAGED=1` closes the active set before the first model
  request. `/mush off` cannot restore `bash`/`read`/`write`/`edit`/`grep`/`find`/`ls`, and a
  `tool_call` from another extension is blocked even if it re-activates one.
- **Canonical VFS tools.** `vfs_read`/`vfs_write`/`vfs_edit`/`vfs_grep`/`vfs_find`/`vfs_ls`/
  `vfs_diff`/`vfs_json` stay the file API. Paths are VFS-absolute, normalized, traversal
  rejected, and optionally confined to `MUSH_SCOPE`.
- **Revision/CAS guards.** Reads and writes expose `vN` plus the blake3 content id. Writes and
  edits accept `expected_revision`; stale versions are refused. An edit rechecks the content id
  between read and write to surface a concurrent writer rather than silently replacing it.
- **Bounded output.** Model-facing results are capped by `MUSH_MAX_OUTPUT` (default 50,000
  bytes) with a truncation note; the complete bytes remain in the VFS.
- **Per-task worktrees.** `vfs_worktree` uses the canonical Mush content-addressed worktree
  records: create/list/show/status/snapshot/diff/checkout/revoke. `revoke` snapshots first,
  writes a bound receipt under `/.pi/worktrees/<id>.json` (or under `MUSH_SCOPE`), and removes
  only the checkout. Task/thread identity and the tree record survive for later review.
- **Build/test plane.** `build` routes `cargo` and `fpl-bob` through Mush's existing overlay and
  allowlist. A real Elmers run is a separate explicit grant (`MUSH_ELMERS_GRANT`,
  `MUSH_ELMERS_BIN`, `MUSH_HOST_BUILD_ROOT`), never a model-supplied host path.
- **Typed Soil REPL and Shroud shell.** `soil_repl` accepts only `eval`/`describe` and requires
  a granted native binary plus fixed workspace/records roots. `shroud_shell` accepts only one
  granted command from a grant file with host, command allowlist and expiry. Both fail closed
  without their grant.

The managed profile declaration is in the companion FPL worktree:
`profiles/pi.json` + `tools/pi-native-profile.mjs` (branch `feat/pi-native-profile-1211`).
It sets `defaultTools: []`, renders `--no-builtin-tools --no-extensions --extension <mush.ts>`,
and validates that no host tool is active.

## Tests

```text
MUSH_BIN=$HOME/.local/bin/mush node integrations/pi/harness-node.mjs
  all checks passed
```

The Node fallback loads the TypeScript with Pi's bundled `jiti`; the existing Bun harness was
updated with the same new cases. Covered: registration, revisions, stale write/edit refusal,
path traversal refusal, two worktrees, worktree diff, revoke-preserving-snapshot, identity
survival, and Soil/Shroud fail-closed paths.

Profile tests:

```text
node tests/pi-native-profile.test.mjs
  pi-native-profile: ok
```

## Actual canary

```text
scripts/pi-native-canary.sh
receipt: receipts/pi-native-canary-1211/summary.json  ok: true
```

Two real Pi sessions ran concurrently against one disposable VFS root with isolated
`task-a`/`task-b` worktrees. Each used the managed VFS read/edit tools: A produced `alpha`,
B produced `beta`. Their snapshotted heads are independent:

```text
task-a  head=blake3:f3c45a9ef39a7c4f99cb51ea032d37f0f5888deda13c9684008a7aef7438798f
task-b  head=blake3:4876fcfccb15b88b90eb850175e505f112a80bb681655289e9803182c584db5f
```

The worktree diff reports the same path changed on both sides (`~ a.txt`), which is the
conflict signal. Session `task-a` was then resumed with the same Pi session id; the resume log
has no "No project session found" warning, proving it loaded the existing identity rather than
creating a new one. The resumed session appended `resumed` and revoked `task-a`. After revoke
the checkout was gone, the worktree identity was still readable, the retained snapshot still
diffed against `task-b`, and the revoke receipt recorded `unmerged_work_preserved: true`.

The same canary read the first system entry of both sessions and found only:

```text
build, mush, shroud_shell, soil_repl, vfs_diff, vfs_edit, vfs_find, vfs_grep,
vfs_json, vfs_ls, vfs_read, vfs_worktree, vfs_write
```

No `bash`, `powershell`, `read`, `write`, `edit`, `grep`, `find`, or `ls` was declared. A small
`cargo check` through the same VFS build plane passed (`cargo_exit=0`). The canary also runs a
credential-shaped-string scan over its receipts.

## Boundaries and blockers

- No global Pi config, package registry, model login, provider credential, production service,
  DNS, or public route was changed. No second worktree/registry or file API was created.
- **Bob:** this host's `fpl-bob status` reports sccache/wrapper not active and the configured
  builder registry at `averys-macbook-neo:8795` has no healthy builders. The `build` tool keeps
  `fpl-bob` as the routing surface; the canary's bytecode check used the local `cargo` fallback.
- **Elmers:** the installed binary is at `/home/ajmwagar/elmers-demo/src/target/release/elmers`;
  `elmers doctor` passes sqlite/ffmpeg/ffprobe but reports missing `yt-dlp`, a Linux font path,
  and whisper configuration. The tool remains explicitly gated; no host run was claimed.
- **Typed Soil REPL:** the installed `~/.local/share/soil/bin/soil-lang` is Mach-O arm64 and cannot
  execute on this x86_64 worker. `soil_repl` therefore correctly failed closed in the canary. A
  native build or a granted x86_64 REPL is required for an actual eval receipt.
- **Shroud shell:** only the no-grant refusal was exercised. No Shroud VM/SSH grant was created.
- **GitMyc host commit/merge:** this lane binds the canonical Mush/VFS content-addressed worktree
  identity and diff/snapshot/revoke lifecycle. Host `gitmycd` commit/merge promotion remains an
  owner path; no merge was performed and no protected ref was touched.
