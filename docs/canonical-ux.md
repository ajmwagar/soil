# Canonical content UX and provider neutrality

Status: **design correction, 2026-12-13. No UI deploy and no back-end refactor.**
This document corrects the content/tracker design so the canonical Mycelium/
Canvas experience is content-first and third-party services are invisible
back-end adapters. The Cemu game slice is mapped onto it without changing the
shipped game path.

## Principles

1. **Content first, provider invisible.** A person browses films, shows, games,
   music, books and models. They do not browse Letterboxd, TMDB, Steam, Trakt or
   emulators.
2. **Canonical state, replaceable adapters.** Watchlist, ratings, progress and
   history are one local Records state. Providers supply external ids and
   optional sync; removing a provider never removes the local state.
3. **Public contract, one of several UIs.** `soil:content` and `soil:tracker`
   are typed, public and UI-neutral. Canvas is a consumer, not a privileged
   back end. No Canvas desktop/project id is part of content identity.
4. **Opt-in only.** No account connection, credential, external read of private
   state, or writeback happens without an explicit user/host authorization.
5. **No broad refactor before the live UI.** This correction changes the design,
   contract and the Cemu workspace labels; it does not replace the Canvas shell.

## Canonical navigation

Primary navigation is exactly:

```text
Home        Discover        Library        Search
```

- **Home** — continue/resume rows, recent imports, recent consumption.
- **Discover** — local recommendations and curated/new content. One feed, not
  provider tabs.
- **Library** — one unified watchlist / ratings / progress / history, filtered
  by domain and kind.
- **Search** — one query across local state and configured providers; merged
  results with provenance in detail.

Domain views (Movies, TV, Games, Music, Books, Models) are **content filters
inside Library/Discover**, not top-level provider tabs. Provider names, logos,
account status and emulator choices never appear in primary navigation.

## Surfaces

### Home
`state.resume(limit)` + recent imports/consumption. Each row has one contextual
primary action: **Resume** when progress exists, otherwise **Play**.

### Discover
`signals.candidates` (private local) plus optional metadata-only provider
search. Cards show title, domain, year, and a “local signal” label. Provider
source and required attribution appear only in the detail sheet.

### Library
`state.watchlist/ratings/progress/history`, one list per domain with a single
sort/filter. No provider columns and no “platform tabs”. A game card says
“Space Game”, not “Cemu” or “Wii U”; platform/runtime are detail metadata.

### Search
`discovery.search(query, kind, limit)` is **aggregated** across configured
providers and local records. Results are merged; provider-specific
`discovery.search-provider` is reserved for Settings/diagnostics. Duplicate
works are grouped by logical content, with external ids kept as provenance.

### Detail
Title, synopsis, unified watchlist/rating/progress, and one contextual action:

```text
Play      no progress / not started
Resume    progress > 0 and not completed
Load      a save/checkpoint exists (games) or a resume point is ambiguous
```

A source line at the bottom shows provenance and any required attribution, e.g.
“Metadata from TMDB” with its terms/attribution string. It is not a tab, logo
bar, or primary action.

### Settings
The only place for connected services:

- provider list, account/link status, scopes, read/push direction;
- explicit “Connect” / “Disconnect” / “Sync now” actions;
- export/import (Letterboxd, etc.) and Geode credential handles;
- rate-limit/terms/attribution policy;
- advanced host tools, including emulator/utility apps (Cemu/Xenia UI, etc.).

Provider names and logos may appear here. They do not appear in Home/Discover/
Library/Search.

## Actionable errors, in context

| Host error | UI placement | Action |
| --- | --- | --- |
| `not-ready` (no credential) | detail/settings inline | “Connect <service> in Settings” |
| `denied` (consent revoked) | detail/settings inline | “Review sync permission” |
| `unavailable` | detail/card state | “No copy available; retry or hydrate from <node>” |
| `rate-limited` | detail/settings inline | “Provider busy; retry in N s” |
| `unsupported` | detail | “This provider has no official write path” |
| `not-found` | detail | “Not in this source; search another or import” |

Primary navigation is never replaced by an error page.

## Cemu vertical slice mapping

The shipped slice (`canvas-firetv-session-install` @ `52b4c8c`,
`sunshine` @ `f1da510`) remains functionally unchanged; only its presentation
labels are corrected:

| Canonical surface | Cemu slice |
| --- | --- |
| **Library / Games** | Card `Space Game` (MIT). Domain “Games”; no “Cemu”/“Wii U” tab or logo. |
| **Detail** | Synopsis, licence, controller, platform/runtime as metadata; **Play/Resume/Load**. |
| **Play** | Resolves the existing backend (local display or Moonlight) and launches directly into the title, not the emulator UI. |
| **Resume** | Uses `fungos.library/progress@1` + `history@1`; no provider-specific state. |
| **Load** | Shown only when the host reports a save/checkpoint; the save remains host-side. |
| **Settings** | “Cemu 2.6” and “Xenia” host apps, pairing, scoped input, emulator settings; never primary nav. |
| **Provenance** | “Space Game · MIT · via host Sunshine” in detail only. |

The Sunshine app list still contains emulator/utility entries; the canonical
Canvas content UI must not render that raw list. It renders the content catalog
(`config/deploy/firetv/arcade-games.json`) and hides “Cemu 2.6 (native Linux,
Vulkan)” / “Xenia Canary” in Settings/advanced host tools.

The generated Arcade workspace now uses the domain label **Games** and keeps
platform/emulator/runtime in metadata, not as a surface title or project tab.
The live menu remains the existing shell until the owner schedules the
Home/Discover/Library/Search rollout; no live UI is blocked by this correction.

## Public contract and provider neutrality

- `soil:content` owns logical content, variants/ContentIds, availability,
  placement and sessions. It has no provider tab, emulator field or Canvas
  desktop/project id.
- `soil:tracker` owns external refs, discovery, canonical local state and
  consent. `discovery.search` is aggregated; `search-provider` is
  Settings/diagnostics only; `state`/`control` are provider-neutral and local.
- `fungos.library/*@1` Records are canonical. External ids are join keys; a
  provider can be removed/replaced without changing watchlist, rating, progress
  or history.
- VFS owns immutable payloads; metadata-only records exist before hydration.
  Artwork/media hydration is a separate `soil:content` action.
- Any typed Soil UI can consume the same contract; Canvas is one consumer.

## Provider replaceability

Removing a provider:

1. deletes only that provider's `external_id`, `tracker_link` and provenance
   records (or marks them revoked);
2. preserves `content`, `watchlist`, `rating`, `progress`, `history`;
3. leaves the canonical UI unchanged;
4. stops future sync in both directions.

Adding a provider adds external ids/provenance; it does not add a tab.

## Non-goals

- No provider tabs, provider logo bars or “services” carousel in primary nav.
- No emulator/platform selector in primary nav.
- No scraping, no hidden writeback, no account connection without authorization.
- No Canvas-only backend fields; alternative UIs are not second-class.
- No broad UI refactor before the live slice; this is a design and label
  correction, not a shell replacement.
