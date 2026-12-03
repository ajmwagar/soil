# Durable Soil patches

A Soil patch is a first-class artifact, not a live REPL session: a signed,
content-addressed manifest plus an immutable payload of symbol operations. It can
be enabled on an instance without touching the base Spore's source, disabled
again, ordered against other patches, exported as a reviewable diff, or restored
after a restart. This document is the design and the honest statement of what the
current runtime supports.

Implemented in `crates/soil-lang/src/patch.rs` and exposed through
`soil-dev-mcp` (see `docs/soil-dev-mcp.md`). Evidence: a two-tweak canary with
restart, conflict, reorder refusal, selective export, base-upgrade quarantine,
rollback and ACL negatives in `docs/soil-patches-canary.md`.

## What the Soil runtime actually supports

Inspected before design, not assumed:

| Operation | Supported now | Mechanism |
|---|---|---|
| add a function | yes | `defun` must not already exist |
| replace a function | yes | `defun` redefinition, gated by a fingerprint |
| wrap a function | yes | `Runtime::rename_function(sym, sym__wrapped)` then define `sym` |
| remove a function | no | no subtraction primitive; disabling recomposes from base |
| UI hook | **no** | Canvas/Lua UI lives in `soil-spore`/`soil-canvas`, not this interpreter |
| event hook | **no** | the interpreter has exactly one boundary, `host-call`; no event dispatch seam |
| atomic component swap | **no** | no Wasmtime instance swap at this layer |

Two small runtime seams were added to make the patch model honest:

- `Runtime::reset_functions` — drop all definitions, so composition is
  `base + enabled` rebuilt from scratch; disable is reconstruction, not reverse
  edits.
- `Runtime::rename_function` — the primitive a `wrap` needs.

A manifest naming an unknown operation fails to deserialize (`Op` is a tagged
enum), so an unsupported UI/event hook is rejected rather than silently ignored.
The missing atomic hot-swap seam is real: this is a **staged reload of source
into one image**, and a running Spore is still replaced through
`loam edit build|save|apply`. A future `soil:patch` WIT contract should own
apply/quarantine/reconcile at the component boundary; the operations below are
the shape it should keep.

## Artifact layout

```text
<vfs-root>/patches/<cid>/
  manifest.json    # signed; cid is the manifest's own content id
  payload.json     # immutable ops; manifest.payload is this file's cid
  evidence.json    # test results recorded at install (not signed, not authority)
```

Activation is separate and per instance:

```text
<state-dir>/<instance>.json
  { "spore": "...", "base": "<revision observed>", "enabled": [cid...],
    "generation": N, "history": [[cid...]...] }
```

The payload is shared and immutable; activation is per desktop and is what Loam
owns in production (`loam edit …`, install generations, rollback). This canary
implements the same split for a dev image.

## Manifest

```json
{
  "schema": 1,
  "kind": "soil.patch",
  "spore": "dev.demo",
  "name": "canary-a",
  "version": "0.1.0",
  "author": { "subject": "avery", "key": "<ed25519 public key, hex>" },
  "requires": {
    "engine": ">=0.1",
    "abi": [],
    "base": "<exact base source revision, or *>"
  },
  "grants": [],
  "depends": ["<patch cid>"],
  "conflicts": ["<patch cid>"],
  "order": 10,
  "payload": "<payload cid>",
  "tests": [
    { "name": "answers one", "source": "(canary-a)", "expect": "1" }
  ],
  "cid": "<content id>",
  "signature": { "alg": "ed25519", "key": "<hex>", "sig": "<hex>" }
}
```

- `cid` = SHA-256 of sorted-key canonical JSON of the manifest **without** `cid`
  and `signature`.
- `signature` covers those same bytes. The server only trusts keys named with
  `--trust-patch-key`; an unsigned patch is refused unless
  `--allow-unsigned-dev` is passed.
- `author.key` and `signature.key` must agree. `author.subject` is the recorded
  author, not an authenticated identity: the bearer subject and the manifest
  author are not yet bound to one SSO assertion (see “Not yet”).
- `requires.base` is an exact revision or `*`. Exact is the default advice: a
  base move quarantines rather than rebases.
- `grants` is checked as a subset of the target image's launch grants. A patch
  can narrow authority, never widen it.
- `tests` are evaluated in a disposable composition of base + enabled + this
  patch. A failing test refuses install; results are stored as evidence.

## Payload

```json
{
  "ops": [
    { "op": "add", "symbol": "canary-a", "source": "(defun canary-a () 1)" },
    { "op": "replace", "symbol": "greet", "fingerprint": "<sha256>",
      "source": "(defun greet () \"hello patched\")" },
    { "op": "wrap", "symbol": "readout", "fingerprint": "<sha256>",
      "source": "(defun readout () (list :wrapped (readout__wrapped)))" }
  ]
}
```

A fingerprint is SHA-256 of the parsed definition rendered canonically
(`format!("{form}")`), not of raw text: comments and whitespace do not invalidate
a patch, a changed body does. `soil_symbols` returns the live fingerprints so an
author binds to the real value instead of guessing.

`wrap` renames the existing definition to `<symbol>__wrapped` and installs the
wrapper under the public name. One wrap per symbol: a second wrap would rename
the first wrapper, so nesting needs a `replace` instead. That is a documented
limit, not a silent behaviour.

## Composition

Effective image = `base + enabled patches` in activation order, rebuilt from the
base on every enable, disable, reorder, rollback, base apply, and process start.

For each patch, in order:

1. signature verified against the trust set (or unsigned dev mode);
2. target Spore id matches;
3. `grants` ⊆ target grants;
4. `requires.base` matches the live base revision (or `*`);
5. every `depends` is already applied in this composition;
6. no `conflicts` entry is already applied;
7. every `replace`/`wrap` fingerprint matches the current definition.

A failure quarantines that patch with a diagnostic and composition continues; it
is never rebased, never partially applied, and never written into the base file.
The runtime is checkpointed before each patch, so a failure in the middle of a
payload restores the pre-patch function table.

`effective_revision = sha256(base_revision ":" cid1,cid2,...)`. Same base, same
ordered payloads, same functions, same effective revision.

Activation changes are compare-and-swap: a caller may pass `expect_generation`,
and enable/disable/reorder are refused and reverted if the candidate composition
would quarantine a patch (a dependency after its dependent, a new conflict, a
fingerprint mismatch).

Base upgrades: `soil_dev_apply` rewrites the base source, then recomposes. Any
patch pinned to the old base (or whose symbol changed) is quarantined and shown
in `soil_dev_inspect`. Restoring the base revision clears the quarantine. There
is no destructive source edit and no automatic rebase.

## Activation profiles and replication

Desired activation is a versioned log, separate from the immutable payloads and
from what a device actually applied:

```text
Profile { schema, spore, scope: personal|org, acl, device, revision, ops, conflicts }
ProfileOp { id, actor, lamport, kind: enable|disable|reorder, target, payload, at_ms }
```

- Operations merge as a **set by id**, so importing the same profile twice is a
  no-op. `revision` is the digest of the sorted ids and is the compare-and-swap
  value.
- Application is deterministic: winners per target are applied by
  `(lamport, actor, id)`. Two maximum-lamport operations that disagree on one
  target are a **conflict**; that target is left at the state this device already
  applied and the conflict is reported. There is no last-writer-wins.
- A `disable` is a **tombstone**: it outlives the process and keeps winning over
  older enables, so merging an old profile cannot resurrect a tweak.
- `scope: personal` is the default for one person's enrolled devices.
  `scope: org` requires an explicit device ACL; a profile from a device outside
  it is refused, as is a profile whose operations were authored outside it.
- Device-local **overrides** live in a separate file, are applied after the
  profile, and are never exported. Desired, applied, quarantined, and offline
  state are reported separately.
- Offline is normal: operations accumulate in the profile; `profile_export`
  records the exported revision and `profile_import` records each peer revision,
  so `offline_ops` says whether this device has operations a peer has not seen.

Each device independently re-checks signature trust, Spore id, base revision,
symbol fingerprints, grants, dependencies, and local readiness before it
activates anything. An incompatible patch is quarantined on that device only;
the base keeps running and other devices are unaffected.

`wit/soil-patch.wit` is the native contract (`image`, `store`, `activation`),
including `render` for selective export and `merge` for profiles. The Loam
lifecycle (`install/enable/disable/reconcile/rollback`) is the production owner;
this canary is the dev-image implementation of the same model.

### Persistence and replication

`--patch-vfs-root` registers each install into an existing `fungos-vfs` root at
content-addressed paths and verifies the readback:

```text
patches/<cid>/manifest.json
patches/<cid>/payload.json
profiles/<spore>/<device>.json
```

`--device-id` turns on the profile layer; its per-device state, overrides, and
sync markers live under `--state-dir`. Replication is the existing
`fungos-vfs sync pull` over SSH (or its QUIC peer), not a new service. A peer
materializes `patches/` with `fungos-vfs export` and imports the profile JSON;
payloads and desired state travel separately.

Evidence from two hosts (agora-one and batty): `docs/soil-patch-sync-canary.md`.

## Git export

`soil_patch_export` renders `base + selected patches` into a unified diff. The
selection defaults to the enabled order; a subset exports only those patches.
Dependencies must be in the selection, and a fingerprint mismatch refuses the
export. The base file is not written, nothing is committed, and nothing is
merged: export is a review artifact, so a tweak can be upstreamed selectively
without carrying the others.

## Distribution (future, using existing pieces)

The manifest is transport-agnostic and already signed. A Spore Store release can
ship `patches/<cid>/` beside a Spore using the existing packaging and signature
rules, with grants checked at install. User-local tweaks stay private in the
local VFS root; nothing in this design requires publishing them. No new registry
or archive format is introduced.

## Threats and limits

- Composition is a source-level staged reload, not an atomic component swap.
- Host effects (records, VFS writes) are not rolled back by the function
  checkpoint; the default dev host grants nothing, so a pure evaluation has no
  effects, but a session opened with `--records-root`/`--vfs-root` is not
  transactional.
- No memory cap: bounded by steps, depth, wall clock, source size, and output;
  a memory rlimit belongs to the launcher.
- Bearer tokens are per subject (`read`, `eval`, `stage`, `apply`, `patch`), and
  the `patch` permission gates install/enable/disable/reorder/rollback/test.
  `apply` still requires `--enable-apply`, and a git checkout additionally
  requires `--allow-repo-write`.
- The patch root is a VFS directory, but it is not yet registered with the
  `fungos-vfs` provider; persistence is the filesystem contract above.
- Signature trust is a local config list, not a store keyring.
- No per-subject SSO: `author.subject` is asserted by the manifest, not proven
  against the caller. The existing `soil:principal` host is the seam.

## Not yet (precise seams)

1. `soil:patch@0.1.0` WIT: `inspect/eval/stage/install/enable/disable/export`
   over the same records, with Loam as the host that owns activation.
2. A unix-socket transport with peer credentials, replacing static bearer tokens
   (and the `unibus-mcp` provider auth gap described in `deploy/soil-dev-mcp`).
3. An atomic component swap in Soil/Spore runtime so a patch can apply to a
   running game/app without a restart; today the honest path is `loam edit apply`.
4. UI and event hooks, only after `soil-canvas`/`soil-spore` grow a dispatch seam
   that a patch can wrap safely.
5. Binding `author.subject` to the authenticated subject via `soil:principal`.
6. A store keyring for trusted patch keys, using the existing Spore signing keys
   rather than a per-process flag.
