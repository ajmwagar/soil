# Unified VFS-managed content resources (`soil:content`) — audit and proposal

Status: **proposal + verified audit. Nothing is wired into a guest or host
world, no live registry was written, and the shipped Cemu Arcade slice is
unchanged.** The WIT lives at `wit/proposals/soil-content.wit` so the
reviewed-contract invariant in `soil_abi::CONTRACTS` is not silently widened.

## Decision in one paragraph

Keep the existing split: **VFS owns immutable bytes and `ContentId`**, **Records
owns mutable metadata, ACL projections and user state**, **the index is
derived**, **Mycelium resources own availability/placement evidence**, **Loam
owns capability resolution and grants**, and **Unibus owns lifecycle events**.
Add one thin guest capability, `soil:content@0.1.0`, that names a logical
content, a variant and requirements, and receives a host-resolved availability
/ placement / session. Implement it on the existing `crates/fungos-content`
types and `fungos-vfs`; do not add an identity, grant, CID, metadata, model or
transport registry.

## Canonical UX and public-contract neutrality

The content contract is **UI-neutral and public**. It has no Canvas desktop/
project id, no provider tab, no emulator field and no provider branding.
`logical-id`, `content-id`, variants and Records are canonical; Canvas is one
consumer, and an alternative typed Soil UI can consume the same contract.

The canonical Mycelium/Canvas surfaces are **Home / Discover / Library /
Search**; domain views (Movies, TV, Games, Music, Books, Models) are content
filters, not provider tabs. Trackers/metadata providers are backend adapters;
their names, logos, account status and required attribution appear only in
detail or Settings. Emulator/utility apps are Settings/advanced host tools, not
primary navigation. Contextual actions are Play / Resume / Load from canonical
Records progress/history. See `docs/canonical-ux.md` and
`docs/soil-trackers.md`.

The Canvas `session_resource` `desktop_id`/`project_id` used by the existing
Arcade launch path is a **Canvas request scope**, not content identity. It does
not appear in `soil:content` and must not be required by another UI.

## Naming

The task proposed `soil:content`. The existing Rust crate is `fungos-content`
and `docs/fungos-content.md` names the next step `fungos:content`. `fungos:` is
not a WIT namespace in this repo; every capability is `soil:*`, `wasi:*` or a
vendored `fungos:*` dependency. Recommendation: **`soil:content@0.1.0` as the
guest capability**, with `crates/fungos-content` as its host implementation.
This is a naming decision for the owners, not a second implementation.

## Audit: what already exists and is reused

| Surface | Existing contract / code | Owns | Reuse in `soil:content` |
| --- | --- | --- | --- |
| Immutable bytes | `wit/soil-vfs.wit@1.0.0`, `wit/soil-vfs-cid.wit@0.1.0`, `wit/soil-storage.wit@1.0.0`, `fungos-vfs` | canonical workspace paths, `content-id` (`blake3:<hex>`), `present`/`placeholder`, range reads, pin/lease/evict, replica serve | variants carry a `content-id`; local bytes are read through VFS; never a provider CID |
| Identity | `crates/fungos-content`: `ContentId`, `BlobRef`, `Locator`, `ContentStore` | `ContentId` is identity; CID/IPFS/iroh/S3 are locators | reuse `ContentId`/`BlobRef`/`Locator`; the manifest is bytes in VFS, not a new id scheme |
| Content host stub | `docs/fungos-content.md`, `crates/fungos-content` (10 tests pass) | local FS provider, IPFS stub, `ContentIndex`/trigram stub | the proposed host adapter is the "`fungos:content` host capability" + "range reads, pin/unpin, provider health, LOD" already named as next |
| Mutable metadata | `wit/soil-records.wit@0.1.0` | schema-tagged records, revision/origin, CAS, tombstones, sync | generic content/variant/placement/user-state/session records in the **same book** `fpl/avery/library` |
| Distributed library | `mycelium.library/steam_*@1` (50 live records in `fpl/avery/library`), Spore commit `bf31290` | app/library/import/placement/policy records; pin/evict/lease/replica decisions | keep the Steam schemas; add generic `fungos.library/content*` schemas alongside; reuse the placement evaluator shape |
| Hydration | `fungos-vfs` placeholder/hydrate/lease, `fungos-vfs-unibus` `unibus.content.fetch/data/error/available.v1`, replica/provider processes (`:7202`, `:7201`) | pull-through hydration, provider health, pinned/evictable state | availability/replica projections read these; no new transport |
| Model catalog | `wit/soil-inference.wit@0.3` `models()` and `model` record | provider/model aliases, capabilities, context window, tier | model weights are content variants (`kind=model`, `variant_kind=quantization`); **no second model registry** |
| Media | `wit/soil-media.wit@0.1` playback/encoded/image | host decode/presentation, source ids | movies/TV/music variants resolve a `soil:media` source; no new decoder contract |
| Search / browse | `wit/soil-index.wit@1.1` | derived browse/search/KNN, generation | `soil:content.contents` is the typed catalog; text/vector search stays `soil:index` |
| Identity / ACL | `wit/soil-principal.wit@0.1`, exact WIT grants, book grants | host-attested actor, roles, signing key | `acl` in `soil:content` is a **projection only**; authority remains grants + principal |
| Placement evidence | Mycelium `resources` (`gpu/*`, `storage/*`), peers/doctor, `fungos-vfs` full/cache roles | node capabilities, freshness, replica roles | `availability`/`placement` return node ids and reasons; the host decides |
| Capability resolution | `wit/soil-spore.wit@0.3` catalog/running/stop, Loam generations/grants | which Spore/host can serve a capability | `resolve` asks the host; the guest never names a harness, GPU, codec or route |
| Lifecycle | `wit/soil-unibus.wit@0.1`, `stream-descriptors` (`Freshness`, `StreamDescriptorV1/V2`, content metadata) | bounded observe/publish, TTL, freshness | session/replica lifecycle frames; the resource handle is call-scoped, the durable record is Unibus + Records |

No `soil:content` package existed before this proposal (checked across `src`,
`work`, `soil`). No live Records book or VFS namespace was written during the
audit; the demo used disposable roots under `/tmp`.

## Proposed contract (summary)

Full WIT: `wit/proposals/soil-content.wit` (parsed by
`crates/soil-abi/tests/soil_content_proposal.rs`).

### Shared typed identity

- `type content-id = string` — exactly `blake3:<hex>` from
  `soil:vfs.entry.content-id` / `fungos_content::ContentId`.
- `logical-id` — stable, kind-scoped, e.g. `game/space-game`, `movie/…`,
  `model/…`. It is a Records key, not a path.
- The **manifest** is immutable bytes in VFS. Its `content-id` is recorded in
  Records; the manifest itself lists variants by `content-id`.
- `kind`: `game | movie | tv | music | model | other`.
- `variant-kind`: `platform | resolution | codec | quantization | language |
  edition | asset | other`.

### CID manifests / variants

A `content` record points at `manifest-content-id`. Each `content-variant`
carries its own `content-id`, size, media type, requirements and display
properties. Resolution picks a variant; it never renames bytes. The same bytes
at two VFS paths are one `ContentId` (the existing VFS rule).

### Availability / replicas

`availability { content-id, state, placement, checked-at-ms }` with
`state = present | placeholder | remote-only | unavailable`. A `replica` names
a node, role (`full | cache`), hydration state, optional verified timestamp and
host reason. `verified-at-ms = none` is deliberately "assumed", matching the
Steam policy's `availability: assumed` vs `verified`.

### Capability resolution

`resolve` / `resolve-variant` take `requirement { capability, value? }` and ask
the host. Resolution may use Loam grants/spore capabilities, Mycelium
resources/peers, `soil:inference.models()`, `soil:media`, and the VFS replica
role. The guest never receives a provider, endpoint, token, lease or model
route. Missing requirements fail closed (`unsupported`/`unavailable`), never a
silent default.

### Placement

`placement.pin/unpin/replicate` are host-owned and require the exact grant.
Policy is `pinned | on-demand | explicit-only | none`; `evictable` and
`replication-targets` are host facts. This deliberately reuses the Steam
policy's decisions rather than adding a policy engine.

### ACL

`acl { owner?, grants[] }` is a projection of host policy. Actual authority is
the exact WIT grant, the book grant and `soil:principal`. A content record never
grants access by existing.

### User state

Not a new interface. Records schemas in the same book:

```text
fungos.library/content@1             logical id, manifest content id, title, kind, licence
fungos.library/content_variant@1     variant id, content id, requirements
fungos.library/content_placement@1   policy, replicas, reasons
fungos.library/content_user_state@1  favourite, progress, last variant, controller profile, save ref
fungos.library/content_session@1     session id, phase, content id, variant, timestamps, lease epoch
```

The existing `mycelium.library/steam_*@1` schemas stay; generic records are
added alongside them, not renamed. This avoids a second book or a migration.

### Session lifecycle

The `session` resource is the call-scoped handle (`status`, `next`, `stop`,
`detach`, `close`). The durable lifecycle is published on Unibus with the
existing content kinds plus:

```text
content.session.requested.v1
content.session.started.v1
content.session.heartbeat.v1
content.session.ended.v1
content.session.failed.v1
content.replica.changed.v1
```

The host may reconcile a game session with the existing
`fungos.sunshine.session.v1` contract. No new queue or scheduler is introduced.

## Cemu game-centric slice (first vertical slice, not delayed)

The shipped slice stays as committed:

- Canvas `52b4c8c`: `canvas.arcade.games.v2`, typed resolution, FireTV wiring.
- Sunshine `f1da510`: `resources/canvas-games.json`, contract `apps`/`capabilities`,
  scoped input service.

Crosswalk example: `examples/space-game.manifest.json`.

| Field | Value |
| --- | --- |
| logical id | `game/space-game` |
| licence | `MIT` |
| manifest `content-id` | `blake3:89899e5c20b6cad73b1fe7fa662455f33d303a60451c925d94b979fabafd62ca` |
| ELF variant | `blake3:9cdd1b61a0d79345bd0f1f07718c670bf57a94d976a0cb68b373c1cc48c76595` (2,637,660 B) |
| music asset | `blake3:342698cd581e2835d33269dabf1aa128ece4afe1e87d2dce11d82302f0045c35` (2,251,994 B) |
| licence asset | `blake3:21db8e23df1a7f1fa8e25bb941bc41d03072a8031c49d75a920c6a7516e9e0be` (1,053 B) |
| requirements | `runtime.cemu >=2.6`, `gpu.vulkan 1.4`, `display.local` |
| controller | `gamepad` |
| session backends | `local_display` (qualified), `moonlight` (transport qualified) |

Mapping without refactor:

1. `canvas.arcade.games.v2.space-game` => `logical-id game/space-game`.
2. Host app argv => `content-variant cemu-elf`; the existing resolver already
   resolves host/endpoint/GPU lease/save root/controller.
3. `gpu.lease` => placement `on-demand` + a `gpu.vulkan` requirement.
4. `save_root` => `content_user_state.save-ref` later; saves stay in
   `mlc01` until the owner approves a move.
5. `session.json` `apps/capabilities` => `resolve` result; the Canvas UI keeps
   reading its existing catalog. A read-only `soil:content` projection can be
   added in phase 2 without changing the UI.
6. **Cemu is a backend, not a nav item.** The canonical Library/Discover card is
   `Space Game` (MIT); platform/runtime (“Wii U”, “Cemu”) are detail metadata.
   The emulator UI app remains in Settings/advanced host tools.
7. **Contextual actions.** Play/Resume/Load come from canonical Records
   (`progress@1` + `history@1`); the launch still goes directly to the title,
   never the emulator UI. Provider/Sunshine details appear only in the detail
   source line.
8. **No provider/emulator tabs.** The generated Arcade workspace uses the
   domain label `Games`; provider and emulator selectors are not primary
   navigation. The current live menu shell is not replaced by this correction.

The manifest demo used a disposable VFS root: import, pin, lease,
`evict --max-bytes 0`, placeholder, and byte-for-byte readback. See receipts.

## Phased plan (Cemu first, broad refactor last)

0. **Audit** (this document). No code, no live writes.
1. **Cemu slice** (already shipped). No change.
2. **Read-only catalog/resolve** behind `soil:content`, backed by
   `fungos-content` + `fungos-vfs`; add generic content records for Space Game
   in `fpl/avery/library`. UI unchanged; compare the projection to the existing
   catalog before switching anything.
3. **User state + session lifecycle**: `content_user_state@1`,
   `content_session@1`, Unibus lifecycle kinds; reuse the Sunshine session
   contract for games.
4. **Media/model verticals**: movies/TV/music via `soil:media` + variants;
   model weights via `soil:inference.models()` + content variants; placement
   and hydration for large weights (no unauthorized downloads).
5. **Owner-approved consolidation**: only then consider retiring the legacy
   filename catalog. Do not block the Cemu UI on 2–5.

## Verified receipts

Under `docs/receipts/`:

- `audit-commits.txt` — audited commits and the existing `fungos-content` types.
- `cemu-slice-import.log` — Space Game import, `ContentId`s, pin/lease/evict,
  placeholder, byte-identical readback.
- `cemu-manifest-import.log` — manifest `ContentId`
  `blake3:89899e5c…` and byte-identical readback.
- `fungos-content-tests.txt` — 10/10 existing content crate tests pass.
- `proposal-test.txt` — proposed WIT parses with package `soil:content@0.1.0`.
- `live-library-summary.json` — 50 records in `fpl/avery/library` and the
  existing Steam schemas/fields (read-only).
- `mycelium-and-nodup.txt` — live `gpu`/`storage` resource kinds; no existing
  `soil:content` package.
- `soil-abi-tests.txt` — full `soil-abi` run: the proposal test and the
  reviewed-contract invariants pass; one **pre-existing, unrelated** failure in
  `wit/soil-process.wit` (`i32` vs `s32`).
- `pre-existing-soil-process-failure.txt` — reproduced on the pristine
  `pi/soil-process` worktree and attributed to commit `efdd9a9`; this proposal
  does not touch that file or `soil_abi::CONTRACTS`.

Commands used (abridged):

```sh
fungos-vfs --root /tmp/content-contract-demo/root --cas /tmp/content-contract-demo/cas \
  put …/space.elf games/space-game/variants/space.elf --media-type application/x-wiiu-elf
fungos-vfs … pin  games/space-game/variants/space.elf
fungos-vfs … lease games/space-game/variants/space.elf --owner cemu-qual --ttl-ms 60000
fungos-vfs … evict --max-bytes 0
fungos-vfs … get  games/space-game/variants/space.elf --output /tmp/readback-space.elf
cargo test -p fungos-content
cargo test -p soil-abi --test soil_content_proposal
```

The demo used disposable `/tmp` roots; the live library book, VFS namespace,
saves, certs and founder stream were not modified. No Neo access. No content
was downloaded.

## Open questions for the owners

1. **Namespace**: `soil:content` (recommended) vs the older `fungos:content`
   wording in `docs/fungos-content.md`.
2. **Manifest canonicalization**: is JSON with a documented canonical form
   enough, or should manifests be DAG-CBOR before the first `ContentId` is
   published? A self-referential manifest id is deliberately avoided: the
   manifest is bytes in VFS and Records holds its `ContentId`.
3. **ACL projection**: keep `owner`/`grants` in Records (recommended) or make
   ACL a host-policy projection only?
4. **Kind extensibility**: the enum is closed for review; should unknown kinds
   be `other` with a host label, or a string plus a bounded kind?
5. **Model weights**: which licence/entitlement gates apply before a model
   variant can be hydrated or replicated? No model content is included here.
6. **Migration**: add generic schemas alongside `mycelium.library/steam_*@1`
   (recommended) and never rename the live Steam records in place.

## Torrent acquisition slice

`crates/fungos-torrent` is the first host implementation behind the proposed
`acquisition` interface: single-file and safe-path multi-file torrents,
standard HTTP/UDP tracker announcements plus explicit/local peers, magnet
metadata over BEP 9/10, piece and whole-stream verification, resumable staging,
bounded concurrency, and optional `fungos-vfs` registration. It is host-side
only. See [`asset-acquisition.md`](asset-acquisition.md) for the fail-closed
transport profile, tracker rules, multi-file path validation, partial-state
rules, durability provenance and local-fixture evidence. DHT, HTTPS trackers,
streaming VFS ingest and production VPN namespace qualification are
deliberately not claimed by this slice.
