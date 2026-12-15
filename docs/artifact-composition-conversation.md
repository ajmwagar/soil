# Artifact workspace, composition presets and resource conversations

Date: 2026-12-15. Canonical tasks: `artifact-workspace-composition-presets-1215`
and `resource-conversation-multiplayer-roe-1215`.

## Ownership and reuse

- **Canvas** owns presentation, input handling and geometry.
- **Hysteresis** (`lib/hysteresis.soil`, `lib/artifact.soil`) owns layout,
  focus/navigation, persisted per-principal side preference (default right),
  swap without losing focus/scroll, resize/collapse, responsive narrow stacking,
  cached focus restoration and ACL invalidation.
- **Mu** (`lib/composition_mu.soil`) owns UI widgets: one shared conversation
  widget, one shared artifact inspector (CSV scrollable table, document editable
  viewer, image, site preview), attachment thumbnails, preset Polybar/nav.
- **Composition** (`lib/composition.soil`) owns typed reusable widget/surface
  contracts and three Soil-authored presets: `customer-dashboard`,
  `site-preview-agent`, `chat-artifact`. Presets share the same widget
  descriptors and surfaces; no per-product shell or second composition engine.
- **Domain providers** own actual resources, revisions and content IDs; artifact
  refs are opened by stable id + content ID + revision and updated by ordered
  revision deltas. No duplicate document/chat backend is introduced.

## Resource-scoped conversations and RoE

`lib/conversation.soil` is the Soil policy layer over the canonical
`fungos.conversation/thread@1` and `fungos.conversation/message@1` Records
schemas plus `fpl.resource-ref@1` resource identity. It defines:

- stable resource identity and authorized active-conversation discovery/attach;
- per-principal membership/visibility and isolation (unrelated tenant denied,
  director-only diagnostics hidden from customers);
- ordered append with expected-revision CAS, idempotency key, reconnect
  catch-up cursor, unread counts and mentions;
- agent prompt provenance carrying the actual sender, role and resource scope
  with `inherit-founder-authority = false` and `quoted-text-is-authority = false`;
- declarative Soil RoE (`fpl.conversation.roe@1`): ordered rules by role/action,
  explicit separation of discussion/request/steer/interrupt/publish/grant,
  default deny, decision receipts (`fpl.conversation.roe-receipt@1`), CoS
  triage/route/escalate-to-owner approval requests, and no automatic execution
  of every human message or silent authority escalation.

## Verification

- Host-free policy tests: `scripts/test-artifact-conversation.sh` — 24 tests
  pass (10 Hysteresis + 6 artifact/composition + 8 conversation/RoE).
- Disposable Surf qualification: `scripts/qualify-artifact-conversation.mjs`
  drives actual Servo sessions against a local harness backed by canonical
  Records schema in a temporary SQLite database and synthetic non-sensitive
  CSV/doc/site/image fixtures. Receipt:
  `docs/receipts/artifact-conversation-1215/receipt.json` (36/36 assertions).
  Screenshots are actual Servo window captures in the same directory.
- Native interaction proof: isolated Canvas `b21073d` headless run of the
  conversation + artifact inspector composition at side-right and side-left
  (`docs/receipts/artifact-conversation-1215/native/out/`); live Studio PID
  69845 and workspace SHA unchanged, `live_sockets_touched=false`, bad frames 0.

## Current primitive gaps / coordination (not claimed complete)

1. `fungos.conversation/thread@1` / `message@1` Rust structs in
   `crates/soil-conversation` do not yet carry resource binding, visibility,
   kind, CAS or idempotency fields; the qualification host stores the extended
   fields under the canonical record schemas. Theseus/Records owner should land
   the typed schema extension and a persistent cursor/change-feed adapter.
2. Calloway (`deploy/calloway-editor.mjs`, branch `fix/calloway-agent-rail-1215`)
   still uses its per-app SSE chat endpoint and browser-local rail preference;
   convergence should replace those with the shared Conversation widget,
   `artifact/side-preference` Records persistence and Hysteresis/Canvas chrome
   incrementally, without breaking existing routes/auth. No live Calloway files
   were modified here.
3. `previews.fpl.dev` is not yet deployed as a composition-preset app; this
   slice delivers the Soil presets, Mu widgets and qualification app. Routing
   should reuse existing Spore/frontdoor mechanisms.
4. The qualification host uses bounded polling for live updates; Unibus change
   notifications and native Theseus session attach/steer are not wired in this
   slice. Interrupt is a separate policy permission and no worker execution is
   simulated.
5. Canvas native qualification proves the layout/surface composition at
   side-right/side-left; full native input/editor integration over the Loam IPC
   lane remains the next Canvas/Hysteresis step.
