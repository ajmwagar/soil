# Coordination: tracker / discovery adapters

Date: 2026-12-13 UTC. Proposal only. No account connected, no credential
created, no external write, no live Records book modified. Read-only probes only
(including GraphQL query POSTs; no mutations). No Neo access.

## Existing work reused

| Workstream | Where | Relationship |
| --- | --- | --- |
| MusicBrainz connector | `src/synesthesia-signals.../synesthesia-corpus/src/musicbrainz.rs` | same 1 req/s + User-Agent contract; new adapter follows it |
| Geode resolver | `crates/soil-inference/src/geode.rs` | `geode://` handles, timeouts, no secret in guest |
| Credential provider + `soil:http` | `crates/loam/src/creds.rs`, `docs/soil-http.md` | host resolves credential slot; guest never sees a token |
| Unified content proposal | `feat/soil-content-contract-1212` @ `b922ffe` | tracker references content logical ids / ContentIds; no new content registry |
| Canvas shell | `canvas-firetv-session-install` @ `52b4c8c` | discovery example reuses `task_deck`; Cemu arcade unchanged |
| Sunshine host | `f1da510` | Cemu launch/stream untouched |

## Non-duplication decisions

- No new identity: external refs point at `fungos.library/content@1` logical ids.
- No new metadata book: `fungos.library/*@1` schemas in `fpl/avery/library`.
- No new credential store: Geode + `soil:http` only.
- No new lifecycle bus: Unibus `content.consumption.*` kinds.
- No new recommendation service: local `soil:index`/Records signals only.
- No scraping: official APIs/exports only; gated providers stay disabled.

## Canonical UX correction (2026-12-13)

- Canonical navigation is Home/Discover/Library/Search; domains (Movies/TV/
  Games/Music/Books/Models) are content filters, not provider tabs.
- Trackers/metadata providers are backend adapters. `search` is aggregated;
  `search-provider` is Settings/diagnostics only. No provider logos/tabs and no
  emulator selectors in primary navigation.
- Canonical state is provider-neutral (`state`/`control`); provider sync is
  opt-in and lives in Settings.
- Cemu card is `Space Game`; platform/runtime/emulator are detail or Settings.
- See `docs/canonical-ux.md`; no live shell replacement in this slice.

## Owner decisions needed

1. Which provider gets the first **pull-only** live link after Open Library
   (ListenBrainz is the least invasive; TMDB needs a Geode key).
2. Whether Letterboxd import writes through the host Records CAS directly or
   stages JSON for a user review step.
3. The exact conflict-resolution UX/authority (user vs host policy).
4. Which providers may ever be `writeback-supported` in this deployment.
5. Whether the Discover/Library example becomes a deployed Canvas project, and
   when the live menu moves from the current shell to Home/Discover/Library/
   Search.
6. Which emulator/utility host apps stay visible only in Settings vs an
   advanced "Host tools" area.
