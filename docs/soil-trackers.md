# Optional tracker / discovery adapters for unified content

Status: **proposal + verified audit + canonical-UX correction. No account was
connected, no credential was created, and no external write occurred.** The Cemu
game slice is functionally unchanged; its presentation labels are corrected in
`docs/canonical-ux.md`. Trackers/metadata providers are **backend adapters only**
— no provider tabs/logos or emulator selectors in primary navigation.

Companion: `docs/canonical-ux.md` (Home / Discover / Library / Search, unified
state, contextual Play/Resume/Load, Settings-only services, attribution in
detail).

## Priority outcome

1. **Letterboxd export import** — implemented and verified against a synthetic
   official-format export (`watched`, `ratings`, `diary`, `watchlist`,
   `reviews`), including external ids, provenance, and a field-level rating
   conflict that is **not** auto-resolved.
2. **Supported live API** — **Open Library** (no account, official read API,
   identified User-Agent, 3 req/s; 1 req/s default) verified live, including an
   edition mapping (`/works/OL27482W` -> `/books/OL63861672M`).
3. **MusicBrainz** — the existing `synesthesia` connector's contract was reused;
   a live lookup succeeded after a transient `503` with retry, respecting the
   documented 1 req/s + descriptive User-Agent.
4. **TMDB** remains the intended film live-metadata API but is **gated on a
   Geode-scoped API key**; a live call without a key returned `401`. Trakt,
   IGDB, RetroAchievements, Last.fm, Hardcover and Letterboxd API are likewise
   credential/partner gated and were **not** connected.

The verified receipts are in `docs/receipts/` (see the end).

## Audit: actual official capabilities, permissions, terms, limits

`✅ live` means this host made a read-only, unauthenticated request and received
a successful response. `🔒 gated` means the official path requires a user
credential/account/partner approval and was **not** used. `doc` means the
provider's own docs were fetched and quoted; `—` means not independently
verified from this host.

| Provider | Official read | Official export | Auth | Official writeback | Documented limit | Terms constraints | Check | Backend adapter mode |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Letterboxd** | API v0; public access not available (401/403) | **Yes** CSV/ZIP via Settings; IMDb/Delicious/ICheckMovies import | API key/OAuth (partner) | Not claimed; no account connected | not applicable to export | no scraping; official import/export only | 🔒 API `401`; docs `403`; export help `200` | **export import only** |
| **TMDB** | v3 API | No user export | API key/read token | Account session endpoints exist; not used | ~**40 req/s** | attribution; **6-month cache max**; commercial agreement | 🔒 `401 Invalid API key` | read-only metadata (Geode key) |
| **Trakt** | v2 API | Not claimed | OAuth/device code + client ID | Yes: scrobble/checkin/history/ratings/watchlist | docs blocked from host | attribution; no scraping; commercial terms | 🔒 `403` (Cloudflare) | opt-in pull/push, disabled |
| **Steam** | Web API + public store API | Not part of the Web API | Web API key; public profile for user data | No library/achievement write API | no numeric limit on fetched page | Steam API Terms; no scraping | ✅ store appdetails `200`; 🔒 Web API key | read-only app metadata |
| **IGDB** | v4 | No | Twitch Client-ID + app access token | No (read-only) | **4 req/s**, 8 open | free non-commercial; commercial partnership; attribution | 🔒 `401` | read-only metadata |
| **RetroAchievements** | Web API | No | per-account API key | No (emulator awards achievements) | rate-limited per user; no fixed number in docs | cache static data; no scraping | 🔒 `401` | read progress/achievements |
| **Last.fm** | API | No | API key/secret; user auth for writes | Yes: scrobble/love | **2 req/s avg over 5 min; 50k/month** | non-commercial personal; Pro account stated; no scraping; cache limits | 🔒 `400` missing key | read history; opt-in scrobble |
| **ListenBrainz** | open API | Listen export | public reads; user token for writes | Yes: submit listens | **1 call/s**; UA required | open data; UA; no abuse | ✅ redirect `301` (host-specific); docs `doc` | read history; opt-in submit |
| **MusicBrainz** | ws/2 | Data dumps (CC0) | none | No general write API | **1 req/s**; UA required | open data; UA; no scraping | ✅ `200` (after transient `503`) | read metadata (reuse `synesthesia`) |
| **Hardcover** | GraphQL | Not audited; not used | token/OAuth | Yes: books/shelves/ratings/reviews | **60/min, 5000/day, burst 10** | commercial-use/public-data restrictions | 🔒 `400` no auth | read; opt-in write |
| **Open Library** | search/works/editions | Monthly dumps; account export | none for reads | No general reading-log write API claimed | **1 req/s default; 3 req/s identified** | no HTML scraping/bulk; cache | ✅ `200` + edition map | read metadata |
| **Hugging Face** | Hub API | Repo files (not user export) | none for public; token for private/gated/write | Collections/likes with token; not used | RateLimit headers; e.g. **100/5 min** | model licences; gated-model terms | ✅ public `200`; `ratelimit` header | read model metadata; VFS hydration |
| **Civitai** | public REST | No | API key for some endpoints | Not claimed | developer docs JS/404 from host | model licences/usage restrictions; no scraping | ✅ public `200`; — limits | read metadata only |
| **AniList** | GraphQL | Not audited; not used | none for public reads; OAuth writes | Yes: list mutations | **90/min; degraded 30/min** | no scraping; attribution; rate headers | ✅ public `200` | read metadata; opt-in write |

### Permission / terms conclusions

- **No scraping.** HTML pages are never parsed as a data source. Only official
  APIs and the user's own official exports are used.
- **No unsupported writeback.** A provider is marked `writeback-supported` only
  when its official API documents a user write. Even then, push is off until an
  explicit `authorization.authorize` grant exists and the host re-checks it.
- **Attribution and caching are host policy.** `provider-info.terms-url`,
  `rate-limit`, and `writeback-supported` are returned so the host/UI can show
  the source, the limit, and whether a write path exists. TMDB's 6-month cache
  ceiling and Last.fm's Pro/non-commercial terms are not hidden.
- **No account connections.** All gated providers were probed read-only to
  confirm the gate (`401/403/400`); no OAuth flow, token, API key, or account
  was created or stored.

## Proposed adapter contract

`wit/proposals/soil-tracker.wit` (`soil:tracker@0.1.0`), parsed by
`crates/soil-abi/tests/soil_tracker_proposal.rs`. It is separate from
`soil:content`: content owns logical content, bytes and placement; trackers own
**external identity, discovery, user state and consent**. It introduces no new
identity, credential, storage, or transport.

- `types`: `external-ref`, `provenance` (with detail-only `attribution`),
  `provider-info` (terms/attribution for Settings), `rate-limit`, `consent`,
  `link`, `conflict`, `import-summary`, `sync-plan`, `candidate`, and canonical
  `watchlist/rating/progress/history` items.
- `discovery` (guest-safe, canonical): **`search` (aggregated)**, `lookup(ref)`,
  `map-editions(ref)`. No provider argument; provider/attribution is detail
  provenance only.
- `settings` (host/user-only, **not** in the guest world): `providers`,
  `search-provider` — connected-service status and diagnostics, never primary
  navigation.
- `state` (guest-safe, local): unified `watchlist`, `ratings`, `progress`,
  `history`, `resume` — provider-neutral, no provider argument.
- `control` (guest-safe, local writes): `set-watchlist`, `rate`,
  `set-progress`, `record-consumption`; writes Records only, never a provider.
- `library` (host-mediated): `import-export`, `plan-sync`, `apply-sync`,
  `conflicts`, `resolve-conflict`.
- `authorization` (host/user-only, **not** in the guest world): `links`,
  `authorize`, `revoke`.
- `signals` (guest-safe, local only): `candidates`.

The guest world imports `discovery` + `state` + `control` + `signals`. A tracker
Spore cannot authorize itself, cannot read a credential, cannot publish outbound
data, cannot list/select a provider, and cannot open Settings. Provider choice
and connected-service status are host/user-only (`settings` + `authorization`).

## Metadata-only before hydration

An adapter may create/refresh a `fungos.library/content@1` record and external
ids. It may **not** fetch or place bytes. Hydration remains `soil:content` /
`soil:vfs`:

```text
metadata record (Records)  ->  placeholder variant (VFS, content-id)
                           ->  host hydration (soil:content, Unibus content.fetch)
                           ->  present bytes
```

Images/artwork are not downloaded during import; a later `soil:content` resolve
may hydrate them under the user's policy. The Letterboxd importer reads CSVs
only and writes metadata records.

## External IDs and edition mapping

`fungos.library/external_id@1` is the join key:

```json
{"provider":"openlibrary","namespace":"work","value":"/works/OL27482W",
 "edition":"/books/OL63861672M","confidence":100,
 "content_logical_id":"book/the-hobbit","provenance":{...}}
```

Every provider keeps its own namespace/value; no provider id is promoted to the
logical identity. `map-editions` resolves region/format/edition (Open Library
work -> edition; TMDB movie -> release; MusicBrainz release-group -> release;
IGDB game -> edition; Steam appid -> package). Ambiguity stays visible as
multiple refs with confidence; it is never silently collapsed.

## Records: user state, provenance, conflicts

Same book `fpl/avery/library`, new schema ids (no new book):

| Schema | Contents |
| --- | --- |
| `fungos.library/external_id@1` | provider, namespace, value, edition, confidence, content logical id, provenance |
| `fungos.library/watchlist@1` | content logical id, added-at, state, provenance |
| `fungos.library/rating@1` | value + scale (e.g. 0.5–5), rated-at, provenance |
| `fungos.library/progress@1` | state, percent/position, updated-at, provenance |
| `fungos.library/history@1` | watched/played/listened/read, at, rewatch, tags, provenance |
| `fungos.library/consumption_event@1` | kind, content ref, variant, at, source |
| `fungos.library/tracker_link@1` | provider, direction, capabilities, consent, last-sync |
| `fungos.library/sync_conflict@1` | field, local, remote, local/remote observed-at, resolution |
| `fungos.library/recommendation_signal@1` | content ref, local affinity/embedding ref, `private: true` |

Provenance is mandatory: `source`, `observed_at`, `imported_at`, optional
`export_content_id` (the raw export's VFS content id), `confidence`.

Conflict rule: **never silently overwrite a newer local value.** The importer
compares `observed_at`; a differing rating with a newer local value emits a
`sync_conflict` and leaves the local record untouched. The user/host resolves it
explicitly. Records' own `revision/origin` LWW applies to the record envelope;
tracker sync uses field-level observation time on top.

The verified fixture imports 16 records for 3 films and emits **1 conflict**
(`The Matrix` local `5.0` @ 2026 vs Letterboxd `4.5` @ 2024) which is retained
unresolved.

## Geode scoped credentials

- Handles are `geode://<provider>/<purpose>` (`geode://tmdb/read`,
  `geode://trakt/sync`, `geode://lastfm/scrobble`).
- The host resolves them through the existing `CredentialProvider` /
  `GeodeResolver` and `soil:http` credential slot. No token, key, refresh token,
  password or session enters the guest, Records, receipts or Unibus.
- `authorization.link` records the provider, direction, capabilities and consent
  time — never the credential value. Revoking a link stops the host before the
  next call; it does not delete the user's local Records.
- A write handle is a different Geode purpose from a read handle; a read-only
  link cannot be upgraded by the Spore.

## Unibus consumption events

Local, bounded, and metadata-only:

```text
content.consumption.started.v1
content.consumption.progress.v1
content.consumption.completed.v1
content.consumption.rated.v1
content.consumption.watchlisted.v1
content.consumption.imported.v1
```

They carry content ids, variant/id, timestamp and source (`local`,
`letterboxd-export`, ...) — no credentials, account ids or review text beyond a
bounded excerpt. **Outbound publication is a separate grant**; by default these
events stay local and drive private recommendations.

## Explicit opt-in outbound sync

Default: **off**. A push requires all of:

1. provider documents an official write API (`writeback-supported`);
2. an unrevoked `authorization.link` for that provider + direction +
   capabilities, created by the user/host (not the Spore);
3. a Geode credential with the write purpose;
4. a host-built `sync-plan` with `requires-consent = false`;
5. host re-check of the provider limit/terms and the current Records revision.

If any condition is missing, the host returns `not-ready`/`denied`; it does not
fall back to scraping or a hidden write. Pull-only, import-only, and local-only
remain valid modes.

## Private local recommendation signals

`signals.candidates` derives from local history/ratings/watchlist plus the
host's embedding index (`soil:index.knn`) or simple genre/creator affinity. The
signal record is marked `private: true`; it is never published on Unibus and is
never sent to a tracker. The Canvas view labels it "local signal", not a
provider ranking. No cross-user or cross-service graph is built.

## Canonical Discover/Library view

An example workspace `examples/canvas-discovery.workspace.json` reuses the
existing FireTV/Studio `task_deck`/`signal_view` shell; it is **not deployed**.
It is one **Discover** feed, grouped by content domain (Movies/Books/Music),
with local-signal labels. Provider names, logos and tabs do not appear on cards
or in primary navigation; provenance/attribution is shown in the detail sheet
and Settings. `state` provides the unified Library lists, and `discovery.search`
is the single Search path. See `docs/canonical-ux.md`.

## Cemu first vertical slice (canonical mapping)

- Canvas `52b4c8c`, Sunshine `f1da510`: game catalog, typed resolution, scoped
  input, hardware-Vulkan/stream receipts — unchanged functionally.
- Canonical **Library / Games** card is `Space Game` (MIT). Platform/runtime
  (“Wii U”, “Cemu”) are detail metadata, not a tab or primary-nav selector.
- Detail offers **Play/Resume/Load**; Resume uses `fungos.library/progress@1` +
  `history@1`; Load is shown only when a save/checkpoint exists. The game still
  launches directly into the title, never the emulator UI.
- “Cemu 2.6” and “Xenia” remain **Settings/advanced host apps**, never the
  content catalog. The raw Sunshine app list is not the canonical UI.
- The generated Arcade workspace uses the domain label **Games**; the live menu
  shell is not replaced by this correction.

## Phases

0. **Audit** (this document). No accounts, no writes.
0.5. **Canonical UX correction** (this document + `docs/canonical-ux.md`):
   aggregated search, provider-neutral state, Settings-only services, Cemu
   labels; no live shell replacement yet.
1. **Offline import + no-account live reads** (done): Letterboxd export import,
   Open Library live, MusicBrainz live/reused; TMDB gated.
2. **Records write path + read-only Discover/Library** for the local library;
   no outbound sync; one canonical Search.
3. **Geode authorization surface + pull-only live sync** for one provider
   (candidate: ListenBrainz or Open Library; TMDB after a scoped key), shown only
   in Settings.
4. **Official write providers** only behind explicit consent; per-provider
   receipts; Trakt/Last.fm/Hardcover/AniList remain disabled until then.
5. Wider read adapters (Steam/IGDB/RA/HF/Civitai) with the same contract.

## Blockers / open questions

1. **No accounts/keys were authorized**, so TMDB/Trakt/IGDB/RA/Last.fm/Hardcover
   and Letterboxd API are audited but not connected. TMDB live metadata needs a
   Geode-scoped key.
2. **Letterboxd has no self-serve public API** in this environment; only the
   official export/import path is claimed.
3. **Trakt and Civitai docs were blocked/JS** from this host; their limits and
   scopes are not independently verified. The adapter treats provider headers as
   authoritative and stays disabled.
4. **Records write path is not wired**: the importer emits Records-shaped JSON;
   the host owns the CAS/revision write. No live book was modified.
5. **Open Library has no general reading-log write API claimed**; export/dump is
   the supported direction.
6. **MusicBrainz transient 503**: the adapter retries once and respects 1 req/s;
   batch callers must pace themselves.
7. **Canvas Discover/Library is an example config**, not a deployed workspace;
   the live menu still uses the existing shell. No broad refactor is required to
   ship the Cemu game card.
8. **Provider selection is Settings-only**; `search-provider` must not be used
   by the canonical Search/Discover/Library surfaces.

## Verified receipts

`docs/receipts/`:

- `api-probes.txt` — live read-only endpoint statuses and auth gates.
- `official-docs-excerpts.txt` — quoted official limits/terms with URLs.
- `letterboxd-import-summary.txt` — 16 records, 1 unresolved rating conflict.
- `openlibrary-live.json` — live work + edition mapping.
- `musicbrainz-live.json` — live recording/MBID + rate-limit note.
- `proposal-test.txt` / `tracker-proposal-test.txt` — `soil:tracker@0.1.0`
  parses; it now also asserts aggregated `search`, `search-provider`, and the
  provider-neutral `state`/`control` interfaces.
- `docs/canonical-ux.md` — the canonical UX correction and Cemu mapping.
- `audit-commits.txt` — audited commits.
- `live-library-summary.json`, `mycelium-and-nodup.txt` — prior content audit
  context (50 Records, `gpu`/`storage` resources, no duplicate registry).

Commands:

```sh
python3 scripts/import_letterboxd_export.py \
  --export-dir examples/letterboxd-export \
  --local examples/letterboxd-export/local-records.json --out /tmp/letterboxd-import.json
python3 scripts/openlibrary_lookup.py --query "The Hobbit Tolkien" --out /tmp/ol.json
python3 scripts/musicbrainz_lookup.py --artist Queen --title "Bohemian Rhapsody" --out /tmp/mb.json
cargo test -p soil-abi --test soil_tracker_proposal
```
