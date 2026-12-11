# Managed Pi native tool profile

Task: `mcp-5ab46258cd3b473e` (parent epic `mcp-dbec2f0074b7f2ff`)  
Worktree: `/home/ajmwagar/work/fpl-pi-native-profile-1211`  
Branch: `feat/pi-native-profile-1211`  
Base: `da98cd0` (`feat/epic-mcp-dbec2f0074b7f2ff`)  
Companion code: `feat/pi-native-tools-1211` in the Soil worktree
`/home/ajmwagar/work/pi-native-tools-1211`.

## Profile changes

`profiles/pi.json` now declares the native tool boundary rather than leaving it
to a description:

```json
"native_tools": {
  "schema": "fpl.pi.native-tools@1",
  "extension": "integrations/pi/mush.ts",
  "scope": "/workspace",
  "default_tools": [],
  "active_tools": [ "mush", "vfs_read", "vfs_write", "vfs_edit",
                    "vfs_grep", "vfs_find", "vfs_ls", "vfs_diff",
                    "vfs_json", "vfs_worktree", "build", "soil_repl",
                    "shroud_shell" ],
  "forbidden_tools": [ "bash", "powershell", "read", "write",
                       "edit", "grep", "find", "ls" ],
  "host_shell": { "default": "deny", "shroud": "explicit-grant-only" }
}
```

`worktree` is `per-task` with `mush-worktree/gitmyc-tree` identity and
snapshot-before-revoke. `host_isolation` denies arbitrary host paths,
arbitrary extensions and a default shell.

`tools/pi-native-profile.mjs` renders the exact managed launch and writes only
the Desktop-local agent settings:

- `defaultTools: []` (no built-in host fallback);
- `extensions: []` (the one explicit extension is passed on argv);
- `--no-builtin-tools --no-extensions --no-mcp --no-skills`;
- `--extension <canonical mush.ts> --tools <native list>`;
- `MUSH_MANAGED=1`, `MUSH_SCOPE`, `MUSH_MAX_OUTPUT`.

It never writes the user's global Pi settings and never starts a login.

## Verification

```text
node tests/pi-native-profile.test.mjs
  pi-native-profile: ok
```

The test rejects an active host tool, a non-empty `defaultTools`, a missing
native tool, a non-deny host shell, a non-per-task worktree mode, and confirms
the rendered argv contains `--no-builtin-tools`/`--no-extensions` and no host
tool names.

Rendered launch: `receipts/pi-native-profile-1211/launch.json`  
Rendered settings: `receipts/pi-native-profile-1211/settings.json`

The actual runtime receipt is the companion Soil canary:
`pi-native-tools-1211/receipts/pi-native-canary-1211/summary.json` (`ok: true`).
It recorded two real concurrent Pi sessions, isolated worktrees, divergent diff,
same-session resume, revoke preserving the snapshot, and a session tool list
that contains none of the forbidden host tools.

## Boundaries

No global Pi config, provider login, credential, package registry, production
service or DNS record changed. The profile is a declaration plus a disposable
renderer; the canonical extension remains in the Soil worktree. Bob/Elmers and
the native Soil REPL blockers are recorded in the companion receipt.
