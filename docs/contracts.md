# Managed harness consent, entitlement, credentials, and usage

This lane adds the shared provider boundary to the existing managed-harness
mock lane. It does not create a second harness registry: `profiles/*.json` and
the Desktop VFS install records remain the registry of record.

## Contract map

| FPL contract | Implementation | Canonical host contract |
| --- | --- | --- |
| `fpl.provider.entitlement.v1` | `tools/provider-policy.mjs` | provider policy; no host WIT required |
| `fpl.provider.consent-request.v1` | `tools/harness-account.mjs` | lowers to `soil-consent` `Request` (broker blocks; no UI means deny) |
| `fpl.managed-harness.account@1` | `tools/harness-account.mjs` | account record; stays on the Desktop VFS |
| opaque credential handle | `tools/harness-account.mjs` | shape matches `soil:creds@1.0.0` `handle` (`id`, `purpose`, `expires-at-ms`) |
| `fpl.provider.usage.v1` | `tools/usage-normalizer.mjs` | normalized provider usage |
| `fpl.provider.usage.batch@1` | `tools/usage-ingest.mjs` | Bifrost direct-connection accounting |
| `fpl.provider.usage.ingest@1` | `tools/usage-ingest.mjs` | idempotent VFS inbox under `bifrost/usage/` |

### Consent request

`consent` creates a pending request with:

- host-attested desktop and principal fields (the caller supplies `--desktop-id`;
  production must derive it from the Desktop, not trust a guest)
- the exact action, mode, route, and payload digest
- the profile's consent text, unchanged
- a host-selected timeout, not a provider-selected one
- `executed: false` and `login_executed: false`

The canary deliberately uses the VFS store. A production adapter must lower the
same request into the host `soil-consent` broker and grant only after the broker
returns an allowed `Decision`. The broker still owns blocking, deny/timeout, and
the bounded decision history; this module never signs a grant and never writes a
second ACL.

### Opaque handles

`grant` writes an opaque `oph_...` handle. It is an FPL correlation id:

- `provider_token: false`
- `exportable: false`
- `replayable: false`
- bounded `purpose`, `scope`, and `expires_at_ms`
- it is not a Claude/OpenAI token and cannot be used as one

For a real secret operation the guest must resolve a **separate** Geode-backed
`soil:creds` handle. The local handle only proves that FPL consent and
entitlement were checked for this Desktop and harness.

### Status and revoke

`status` reports `granted`, `expired`, `revoked`, `denied`, or
`unauthenticated`, plus the bounded credential metadata. It never contacts a
provider.

`revoke` removes the opaque handle, marks the consent revoked, writes an audit
record, and preserves the Desktop home, installed profile, and user work. It
does **not** run provider logout. Provider logout remains an explicit official
CLI action with the user present.

`refresh` re-evaluates FPL entitlement only. It never refreshes, reads, or
replays a provider token.

## Harness coverage

The shared lifecycle and policy cover the profiles in the registry:

| Harness | Official/subscription route | Separate route | Notes |
| --- | --- | --- | --- |
| Codex | `device-code` on official CLI | `siwc-app-oauth`, `api-key`, `enterprise-access-token` | no CLI auth-cache replay |
| Claude Code | `official-login` on official CC | `console-oauth`, `api-key` | OTEL usage only; no proxy |
| Pi | `pi-fleetd-session` | none | existing fleet session |
| OpenCode | `opencode-login`, `opencode-go` | `bifrost-openai-compatible` host handle, `api-key` | Go is entitled subscription; Bifrost is host-mediated |
| Theseus | `theseus-session` | existing native policy | Records-owned session |

OpenCode Go is not a general API route. The Bifrost mode is a host-mediated
Geode handle and is distinct from subscription inference. Theseus is the
existing native harness; this lane does not create a second Theseus registry.

## Unified provider catalog projection

The provider catalog is a Desktop-scoped projection, not a second harness
registry. `tools/provider-catalog.mjs` stores provider facts and opaque
credential references under `providers/<desktop>/`, then emits
`providers/<desktop>/projection.json` (`fpl.provider.projection.v1`).

- API-key providers: OpenRouter, OpenCodeGo, OpenAI/Anthropic-compatible, and
  custom endpoints/protocols.
- Self-hosted UMIE/Yggdrasil models through Bifrost discovery, including
  hardware, placement, capacity, context, and capability metadata.
- Subscription inference is excluded from catalog routing. The official
  harness remains authoritative for Codex, Claude Code, and OpenCode
  subscription modes.
- The projection contains only opaque `geode://` handles; no provider key.
- Consumers verify Desktop id, schema, revision, digest, expiry, revocation,
  protocol, route, and entitlement. Unsupported harnesses receive an explicit
  deny reason instead of an optimistic model.
- Refresh advances revision/digest. Revoke removes the provider on the next
  projection.

The Codex lane is the first consumer: it admits only `openai-responses` entries
on the authorized Bifrost/API-key route, generates `CODEX_CONFIG`, and fails
closed on revoked/expired projections.

## Provider policy invariants

The policy is fail-closed. It denies:

- private CLI token replay, including subscription inference through Loki or
  Bifrost for an official-login mode
- subscription inference through a general API route or unsupported proxy
- cross-Desktop access and cross-user/shared-account pooling
- quota or rate-limit circumvention
- token extraction, export, TLS interception, and credential fields in usage
- unknown provider, harness, auth mode, route, or credential material
- API-key/enterprise modes without separate billing metadata
- SIWC app OAuth without a separate integration and explicit scopes

Official routes are kept on the unmodified official harness. API-key and
enterprise routes are separate authorization and billing paths. Usage
accounting is allowed on a direct connection, but the normalized record may not
carry prompts, responses, tool content, headers, or credentials.

## Usage ingestion

`tools/usage-ingest.mjs` reuses `tools/usage-normalizer.mjs`; there is no second
normalizer. It adds:

- a strict top-level allowlist
- policy evaluation per record
- idempotent identity (Codex receipt time is excluded; Claude event time is kept)
- VFS envelopes at `bifrost/usage/<desktop>/<ingest_id>.json`
- bounded Prometheus labels only (`provider`, `harness`, `desktop`, `model`,
  `route`, `direction`); no session id or user email label

## Gaps and blockers

1. **Live `soil-consent` adapter is not wired in this disposable canary.** The
   request shape is compatible, but the canary uses the local VFS store so no
   live consent socket or UI is touched. A production adapter must call the
   broker and fail closed on timeout.
2. **Live Geode handle resolution is not used.** The canary proves the handle is
   opaque, scoped, expiring, non-exportable, and non-replayable. It does not
   resolve a real secret through Geode.
3. **Actual provider login is intentionally not executed.** It requires the
   user's explicit authorization and an installed official CLI. Exact commands
   and consent text are emitted by `consent`; `login_executed` is always false.
4. **Loki consent/status/refresh is not claimed.** The existing connector says
   current Loki does not own this lifecycle. This lane therefore does not call
   Loki for consent, status, or refresh and does not treat it as an authority.
5. **No canonical remote/PR target was discovered for this scratch lane.** The
   deliverable is a local git branch, bundle, and patch. Publishing a real PR
   requires the owner to name the target repository.
