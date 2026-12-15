# Hysteresis orchestration in Soil

Date: 2026-12-15. Task: `hysteresis-widget-contract` /
`hysteresis-live-records-proof` / `mu-hysteresis-desktop-project-dashboards-1209`
/ `dock-records-projection-1214`.

Hysteresis is a non-window workspace orchestrator, not a dashboard window. The
host-independent policy lives in `lib/hysteresis.soil` and is shared by the
native Canvas IPC lane and the web `hysteresis.myc` canary. Renderers own pixels
and auth hosts own credentials/ACL enforcement; this library owns identity,
attention, layout, lifecycle, cache restore and ACL invalidation.

## Stable identity

One key tuple is used everywhere:

```
desktop / project / space / page / surface
```

- `hysteresis/context-key(desktop, project, space)`
- `hysteresis/page-key(desktop, project, space, page)`
- `hysteresis/surface-key(desktop, project, space, page, surface)`

Components are percent-escaped (`%`, `/`, `|`) so a canonical Marbles project ID
such as `FuturePresentLabs/umie` stays one identity component. Labels are never
part of a key. Pages belong to a Space; they are not new Projects or Marbles
books. A Desktop has its own Space; a Project/subproject has a navigable Space.

## Widget contract

`hysteresis/widget` declares stable id, scope, typed source
(`records|unibus|snapshot|manual|unavailable`), source string, source revision,
capability grants, size hints, urgency (0..3), freshness (`read-at-ms`,
`stale-after-ms`, `source-revision`) and pin/dismiss overrides. Every widget has
`publish-authority = false`. Snapshot/manual sources never claim a live stream.
Missing/stale sources remain explicit; no value is invented.

`hysteresis/rank` orders dismissed last, pinned first, higher urgency, fresh
before stale, with input order as the stable tie break. `hysteresis/layout`
produces deterministic tiling inside a viewport with a minimum 160x120 box,
preserves explicit manual placements, and searches for non-overlapping cells.

## Lifecycle, cache and ACL

- `hysteresis/page-switch` is atomic: it returns a new state with active page,
  bounded MRU (8), previous page surfaces suspended, and target page activation
  visible-first (focused surface first). Callers commit or discard the result.
- `hysteresis/lifecycle` yields visible surfaces and per-surface refresh cadence:
  focused 5s, background 5/10/15/30s by urgency, hidden `0` (suspend rendering
  and polling). `hysteresis/focus-transition` promotes immediately and debounces
  focus demotion (default 800 ms in callers/tests).
- `hysteresis/restore` restores cached layout/focus only for the same principal
  and ACL epoch. A mismatch returns typed `principal-mismatch` or
  `acl-epoch-mismatch`; it never resurrects a stale cached layout.
- `hysteresis/acl-apply` bumps the epoch, removes revoked projects/pages/
  surfaces, clears their layout/focus/MRU entries and returns an explicit
  `:invalidated` receipt. No restart is required.
- `hysteresis/workspace-document` emits `fpl.hysteresis.workspace@1` with the
  shared Polybar/Dock/Margin chrome, page/surface identity, lifecycle plan and
  per-page geometry for native Canvas and web `hysteresis.myc`.

## Verification

Host-free tests: `scripts/test-hysteresis.sh` (10 passing tests: identity,
tree, widget contract, ranking, deterministic layout, page switch, restore,
ACL invalidation, cadence/debounce, workspace document). The tests are also in
`tests/hysteresis.soil` and are run by `scripts/run-core-tests.sh` in CI.
