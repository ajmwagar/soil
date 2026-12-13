# Coordination: content resource contract

Date: 2026-12-13 UTC. This is a **proposal and audit**, not a live migration.
No Records book, VFS namespace, save, certificate or running stream was
modified. Disposable VFS roots under `/tmp` only. No Neo access.

## Owners / workstreams audited

| Workstream | Where | Commit / artifact | Relationship |
| --- | --- | --- | --- |
| Contracts (VFS/Records/media/inference/index/unibus/agents) | `src/fungOS/soil` | `d4593f7` | source of truth; proposal reuses them |
| CID-neutral content host stub | `crates/fungos-content`, `docs/fungos-content.md` | in `d4593f7` | `ContentId`/`BlobRef`/`Locator`/`ContentStore` are the host implementation |
| VFS bytes, hydration, pin/lease/evict, replica | `fungos-vfs`, `fungos-vfs-unibus` | live replica `:7202`, provider `:7201` | availability/replica projection reads these; no new transport |
| Distributed library + placement policy | `work/steam-managed-spore-1211` | `bf31290`; 50 records in `fpl/avery/library` | generic schemas are added alongside `mycelium.library/steam_*@1`; no rename, no second book |
| Cemu game-centric slice | Canvas `52b4c8c`; Sunshine `f1da510` | `examples/space-game.manifest.json` | first concrete crosswalk; shipped UI unchanged |
| Capability resolution / grants | Loam (`loam` worktrees), `soil:spore@0.3` | — | `resolve` asks the host; no guest provider/route |
| Lifecycle | `soil:unibus@0.1`, `stream-descriptors` | — | session/replica frames; no new queue |
| Identity / ACL | `soil:principal@0.1`, WIT/book grants | — | `acl` is a projection only |

## Explicit non-duplication decisions

- **No new content id.** `blake3:<hex>` from `fungos_content::ContentId` /
  `soil:vfs.entry.content-id`.
- **No new metadata store.** Generic `fungos.library/content*` schemas live in
  the existing book `fpl/avery/library`; Steam schemas stay.
- **No new model registry.** `soil:inference.models()` remains the model
  catalog; model weights are content variants only.
- **No new index.** `soil:index` / `fungos-content` trigram remains derived.
- **No new placement engine.** Reuse Mycelium resources/peers, VFS replica
  roles and the Steam policy decision shape.
- **No new ACL model.** Exact WIT grants + book grants + `soil:principal`.
- **No new transport/queue.** Unibus kinds + `stream-descriptors`.

## Open decisions for owners

1. Namespace: `soil:content` (proposed) vs `fungos:content` in the older doc.
2. Manifest canonicalization (canonical JSON vs DAG-CBOR) before first publish.
3. ACL projection location (Records field + host grants recommended).
4. Closed `kind` enum vs `other` + host label.
5. Model weight licence/entitlement gates before hydration/replication.
6. Keep generic schemas additive; never rename live Steam records.

## Pre-existing issue found during audit

`cargo test -p soil-abi` fails on `wit/soil-process.wit` (`i32` instead of
`s32`), introduced by `efdd9a9`. It reproduces on the pristine
`pi/soil-process` worktree and is unrelated to this proposal; it is reported,
not fixed here, to avoid crossing into an active workstream.
