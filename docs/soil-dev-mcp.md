# Soil dev image over MCP

`soil-dev-mcp` is a bounded MCP front door to **one live Soil image**. It is the
transport the image protocol was missing, not a second interpreter: the image is
the same `Runtime` the REPL and the edit→eval harness use, and the operations are
the ones `core/image.soil` names.

This document records what already existed, what was actually missing, what the
canary implements, and what it deliberately refuses to pretend to do.

## What already exists (source inspection)

| Capability | Where | State |
|---|---|---|
| S-expression reader with form ids and spans | `crates/soil-lang/src/sexp.rs`, `parse_document` | real |
| Closed interpreter, one `host-call` boundary | `crates/soil-lang/src/eval.rs`, `Runtime::{load, call}` | real |
| Interactive REPL (`:load`, `:reload`, `:eval`, `:inspect`, `:agent`) | `crates/soil-lang/src/bin/soil-repl.rs`, `crates/soil-lang/repl/repl.soil` | real |
| Changed-form reload policy | `repl/repl.soil` `repl/changed` | real |
| File-backed edit→eval harness | `crates/soil-lang/src/bin/soil-harness.rs --watch` | real |
| Native capability host (vfs, records, time, inference) | `crates/soil-lang/src/native_host.rs` | real |
| In-memory image protocol (`ping`, `eval`, `load`, `attach`, `flush`) | Soil `core/image.soil`, `tools/image/main.soil` | real, self-hosted tree |
| One image, many clients, serialized eval | Soil `core/repl-session.soil` | real state machine, **no socket transport** |
| Host-owned edit sessions over a personal workdir | Soil `std/loam/edit.soil`, `loam edit open|checkpoint|build|save|apply|discard` | real (installed `loam` 0.1.0) |
| Spore install generations + rollback | `wit/soil-spore.wit` `install`, `loam status`/`rollback` | real |

The installed `loam` on this host reports `fpl.twenty` with a current and a
previous digest, so the Spore lifecycle path is not hypothetical.

## What was missing

1. **No MCP transport for the image.** `mush` has an MCP server, but its tool is
   a shell: `mush_exec` runs VFS builtins *and allowlisted host programs*
   (`git`, `cargo`, `rg`, …) against an overlay. That is broader authority than
   “evaluate this source in this image”, and it has no CAS, patch staging, or
   per-subject permissions.
2. **No per-subject scopes.** The existing MCP bearer token is one token for one
   shell. There is no read / eval / stage / apply separation.
3. **No patch staging.** `core/image.soil` evaluates; it does not compute a
   candidate revision, refuse a stale base, or show a diff.
4. **No hard bound in the interpreter.** A non-terminating definition recursed
   until the Rust stack gave out. The REPL has no fuel.
5. **No audit of who changed what.**
6. **No unix-socket transport.** `core/repl-session.soil` says the host owns the
   listener and a Loam adapter should accept through `soil:streams`; that adapter
   does not exist yet.

## What the canary adds

`crates/soil-lang/src/bin/soil-dev-mcp.rs`, a dev-only binary in the existing
`soil-lang` crate. No new service, database, frontend, or runtime.

MCP (streamable HTTP, JSON-RPC, loopback only, `POST /mcp`):

| Tool | Permission | Effect |
|---|---|---|
| `soil_dev_inspect` | `read` | instance, image kind, source, revision, generation, functions, granted interfaces, staged candidate, limits |
| `soil_dev_eval` | `eval` | bounded evaluation in the live image; definitions persist |
| `soil_dev_stage` | `stage` | parse a full candidate, CAS against the live revision, return digest + line diff; writes nothing |
| `soil_dev_apply` | `apply` + `--enable-apply` | checkpoint the function table, evaluate changed forms, write the source atomically; a failure restores the checkpoint and writes nothing |
| `soil_dev_rollback` | `apply` + `--enable-apply` | restore the previous applied revision |
| `soil_dev_export` | `read` | current/staged diff, `spore.toml` digest, git HEAD/commit when the source is in a checkout |
| `soil_dispatch` | `eval` | durable idempotent evaluation: write an intent, execute once, write a terminal receipt; replay never re-executes |
| `soil_receipt` | `read` | reconcile one dispatch key as completed, failed, pending, uncertain-after-restart, or unknown |
| `soil_symbols` | `read` | fingerprints of every definition in the live image; what a patch binds to |
| `soil_patch_list` / `soil_patch_inspect` | `read` | installed durable patches, activation, quarantine, evidence |
| `soil_patch_install` | `patch` | verify + store an immutable signed manifest/payload, run its tests, record evidence |
| `soil_patch_test` | `patch` | re-run a patch's tests in a disposable composition |
| `soil_patch_enable` / `soil_patch_disable` / `soil_patch_reorder` / `soil_patch_rollback` | `patch` | CAS-guarded activation changes that recompose base + patches |
| `soil_patch_export` | `read` | reviewable diff for selected patches; no commit, no merge |
| `soil_patch_profile` | `read` | desired vs applied order, conflicts, overrides, sync/offline |
| `soil_patch_profile_export` / `soil_patch_profile_import` | `patch` | replicable profile; CAS on revision; ACL; deterministic merge |
| `soil_patch_override` | `patch` | device-local override, never exported |
| `soil_patch_reconcile` | `patch` | re-run local checks and composition |

Durable patches are documented in [`soil-patches.md`](soil-patches.md); the
two-tweak canary is [`soil-patches-canary.md`](soil-patches-canary.md). They are
off unless the process is started with `--spore-id` and `--patch-root`. Sync is
off unless `--device-id` is set; `--patch-vfs-root` registers payloads and
profiles in an existing `fungos-vfs` root, and `--profile-scope org --org-device`
enables the explicit ACL. See `soil-patch-sync-canary.md` for a two-host run.

Also `GET /healthz` on the same loopback listener (instance, revision, uptime).

### Durable dispatch and receipts

`soil_dispatch` is the only new durable path. It is deliberately narrower than
`soil_dev_eval`: one caller-owned idempotency key, one bounded evaluation, and
two durable journal entries in `--receipt-dir` (default: `receipts/` beside the
instance state).

1. The key is validated (1..=256 printable bytes).
2. An `intent` is written with a temp file, `fsync`, atomic rename and a
directory `fsync` **before** evaluation.
3. A `completed` or `failed` receipt is written after evaluation. A completed
   receipt contains the typed result, revision and generation.
4. Repeating the same key never executes again. A completed call returns the
   stored result; a failed call stays failed; an intent that outlived its
   process is `uncertain`, not retried.
5. `soil_receipt` reconciles the journal without inventing a step. It
distinguishes `pending` (same process, no terminal receipt yet), `uncertain`
(intent from an earlier process), `completed`, `failed`, and `unknown`.

This is a dispatch/receipt contract for the closed eval vocabulary. It does not
make host effects transactional: if the image was opened with Records/VFS
grants, an evaluation that writes has already written when a crash is observed.
The journal records what is known and refuses to replay uncertain work.

### Bound

`eval.rs` gained three fields and one wrapper. `Runtime::set_budget(steps,
max_depth, deadline)` installs a step budget (checked before every evaluation
step), a recursion ceiling (always armed, default 128), and a wall-clock ceiling
checked every 1024 steps. `spend` fails with a named reason
(`evaluation budget exhausted`, `evaluation depth limit of N exceeded`) and
leaves the image alive with a fresh budget on the next call. Unbounded callers
(`soil-repl`, `soil-harness`, `soil-serve`, tests) are unchanged: the budget is
`None` unless installed.

There is **no memory cap**. The interpreter allocates on the Rust heap; the
bound that exists is steps, depth, wall clock, source size (256 KiB), and output
(1 MiB). A memory rlimit belongs in the launcher (systemd/launchd), not in a
pretend in-process cap.

### Permissions and secrets

- One bearer token per subject, each with a comma-separated subset of
  `read,eval,stage,apply`. A token for `reader` cannot evaluate; a token for
  `stager` cannot apply; the wrong token is `401`, never a tool call.
- Tokens are stored as SHA-256 digests in memory, so a table dump cannot be
  replayed.
- `--subjects-file FILE` reads `{"subjects":[…]}` from a **0600** file and
  refuses any other mode. `--subject NAME:PERMS:TOKEN` remains for tests but is
  documented as visible in `ps`.
- `--listen` must be loopback unless `--allow-remote-listen` is passed
  explicitly.
- `apply` requires the token permission **and** the process flag
  `--enable-apply`: production mutation is off by default, and a dev process
  cannot be talked into it by a token alone.
- A source inside a git checkout is refused for `apply`/`rollback` unless
  `--allow-repo-write` is passed: the image server does not quietly edit a repo
  working tree just because the file is writable. `soil_dev_export` reports the
  checkout root, `HEAD`, and commit either way.
- The audit is JSONL (`--audit`, default beside the source): timestamp, instance,
  subject, op, revision, generation, detail. No token is written.

### Apply semantics, stated honestly

- The signed base is never mutated. `apply` writes the **dev source file**, not
  an installed package.
- It is a hot **source** reload of changed forms into the same image (the REPL
  `:reload` policy), after checkpointing the function table. Removed definitions
  stay in the image until the process is replaced; that is why production
  promotion stays with Loam.
- Host effects (records, VFS writes) are not rolled back by a function snapshot.
  The default session grants nothing, so a pure evaluation has nothing to roll
  back; a session opened with `--records-root`/`--vfs-root` says so in
  `soil_dev_inspect`.
- A running Spore is replaced through `loam edit build|save|apply` (explicit
  staged instance replacement, documented in `docs/spore-v0.md`), never through
  this tool. The canary therefore exposes a *dev-image* hot reload and labels it
  as such in the apply response (`note`).

## Native media projection

`soil_dev_eval` keeps its normal text and `structuredContent` result, and adds
native MCP content blocks when the evaluated value contains an existing VFS
chunk from `soil:vfs/read`:

- `image/png`, `image/jpeg`, `image/gif`, `image/webp` up to 4 MiB become
  `{"type":"image","data":"<base64>","mimeType":...}`.
- Small text chunks become a `text` content block; the S-expression result keeps
  the path, media type, content id and metadata.
- Larger or non-text binary chunks become `resource_link` blocks with
  `soil-vfs://<content-id>`; the byte array is removed from the JSON projection
  so a large file is not duplicated into `structuredContent`.
- Content is bounded to 8 media blocks and 8 resource links per result. The
  bytes are the host-authorized `soil:vfs` read; a CID or URI is not a second
  access path and does not bypass the per-read host grant.

## Evidence

`docs/soil-dev-mcp-canary.md` is a transcript from this host (`agora-one`,
Linux x86_64 — not Studio, not DGX Spark): negotiation, tool list, inspect, a
real `(main)` evaluation, a refused non-terminating definition, stage → apply →
eval new definition → rollback with the file digest unchanged by stage and
restored by rollback, a permission refusal, and the audit rows.

Reproduce:

```sh
export CMAKE_POLICY_VERSION_MINIMUM=3.5   # audiopus_sys in this workspace
cargo test -p soil-lang --test soil_dev_mcp --test soil_patches --test runtime

cp crates/soil-lang/examples/harness.soil /tmp/image.soil
cat > /tmp/subjects.json <<'JSON'
{"subjects":[
 {"name":"reader","perms":["read"],"token":"canary-reader-0f3a91c2"},
 {"name":"evaller","perms":["eval"],"token":"canary-eval-7b52dd41"},
 {"name":"stager","perms":["stage"],"token":"canary-stage-19e6aa70"},
 {"name":"applier","perms":["apply"],"token":"canary-apply-c4d80b55"}
]}
JSON
chmod 600 /tmp/subjects.json
cargo run -p soil-lang --bin soil-dev-mcp -- \
  --source /tmp/image.soil --listen 127.0.0.1:8801 --enable-apply \
  --steps 20000 --timeout-ms 500 --subjects-file /tmp/subjects.json \
  --audit /tmp/audit.jsonl --receipt-dir /tmp/receipts
```

## Registering it with the existing MCP front door

`deploy/soil-dev-mcp/provider.json` is a `unibus-mcp` provider entry for the
existing dev-only provider pattern (`unibus-mcp publish <config>`), the same
shape as `mcp-studio.json`. It declares read-only/mutating classes for the six
tools and points at a loopback endpoint.

Two real gaps remain before it can sit behind `mcp.fpl.dev/mcp`:

1. **Upstream auth is not forwarded.** `unibus-mcp`'s HTTP provider client
   (`crates/unibus-mcp/src/http.rs`, `post`) sends only `content-type`, `accept`,
   and a session header. It has no per-provider authorization header, so a
   bearer-token endpoint cannot be attached through the aggregator without
   either (a) a private header file per provider, or (b) a unix-socket transport
   with `SO_PEERCRED` and no token at all. Option (b) is the better end state:
   `core/repl-session.soil` already assumes the host owns the listener.
2. **Per-subject scopes are not the aggregator's grants.**
   `unibus-mcp` already verifies short-lived, exact-tool grants via
   `_meta.unibus_authorization` (`authorization.rs`). The right integration is to
   map the verified grant's subject and tool to this server's `Perms` and delete
   the static token table, not to teach the bridge about a second token format.

Until one of those lands, the canary is a loopback dev endpoint, tested
directly; it is **not** claimed to be reachable as `mcp.fpl.dev/soil-dev`.

## Proposed ABI extension

The image protocol should be a capability contract, not a bespoke HTTP shape, so
a Spore and the Loam launcher can speak it without this binary:

```wit
package soil:image@0.1.0;

interface image {
  enum error { denied, stale-base, not-found, invalid, unsupported, io }

  record status {
    instance: string,
    revision: string,          // digest of the source set
    generation: u64,
    functions: list<string>,
    grants: list<string>,
  }

  record candidate {
    base: string,
    revision: string,
    diff: string,
  }

  inspect: func() -> result<status, error>;
  eval: func(source: string, steps: u64) -> result<string, error>;
  stage: func(content: string, base: string) -> result<candidate, error>;
  apply: func(candidate: string) -> result<status, error>;   // CAS on revision
  rollback: func() -> result<status, error>;
}

world image-host {
  import image;
}
```

The host owns the file write, the atomic rename, the revision, and the audit;
the guest owns request shaping. That is the same split as `soil:spore` install
(digest + previous digest + rollback) and `std/loam/edit.soil`.

## Out of scope / next owners

- `loam edit` remains the production promotion path; this binary must not gain a
  `promote` tool.
- A unix-socket transport and `SO_PEERCRED` subject mapping: belongs with the
  `soil:streams`/Loam adapter named in `core/repl-session.soil`.
- Autosave on checkpoint, build/test gating, and patch storage: `docs/spore-v0.md`
  (“Editing and REPL”), owner `loam`.
- Memory rlimit and process supervision: launcher (systemd unit / launchd plist),
  not the binary.
