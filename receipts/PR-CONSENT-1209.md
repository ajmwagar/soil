# PR: shared harness consent, entitlement, opaque handles, and usage ingestion

Marker: `FPL-MANAGED-HARNESS-CONSENT-1209`

Branch: `feat/consent-entitlement-usage`
Code commit: `11985fe`
Base: `fe8e54f` (snapshot of the main managed-harness mock lane; then updated
with the main worker's OpenCode/Theseus profile and normalizer handoff)
Worktree: `/home/ajmwagar/work/fpl-managed-harnesses-consent-1209`

## Summary

This lane adds the shared provider boundary for managed harnesses:

- one consent -> status -> revoke -> refresh lifecycle for Codex, Claude Code,
  Pi, OpenCode, and Theseus
- fail-closed provider entitlement policy that denies private CLI token replay,
  subscription proxying, cross-Desktop/pooling, quota evasion, token extraction,
  and TLS interception
- scoped, opaque, expiring, non-exportable, non-replayable local handles
- normalized, idempotent usage ingestion into a Bifrost VFS inbox
- no second harness/profile registry and no global config writes

The lifecycle is shaped to lower into the canonical host contracts:

- `soil-consent` `Request` / blocking broker decision
- `soil:creds@1.0.0` opaque handle shape (Geode)

The disposable canary uses the local VFS store, not a live consent socket or
live Geode secret.

## Files added or changed

```text
tools/provider-policy.mjs          new: fail-closed provider entitlement policy
tools/harness-account.mjs          new: shared consent/status/revoke/refresh + ingest
tools/usage-ingest.mjs             new: normalized/idempotent VFS ingestion
tools/vfs-store.mjs                new: VFS + in-memory store interface
tools/store-select.mjs             new: explicit store selection
tests/provider-policy.test.mjs     new: allow/deny matrix
tests/harness-account.test.mjs     new: consent/grant/status/revoke/isolation
tests/usage-ingest.test.mjs        new: normalization, idempotence, desktop mismatch
docs/contracts.md                  new: contract map and blockers
connectors/loki-bifrost-geode.json policy + consent lifecycle references
profiles/opencode.json             imported from the main worker lane
profiles/theseus.json              imported from the main worker lane
fixtures/opencode-usage.json       imported from the main worker lane
tools/usage-normalizer.mjs         imported OpenCode normalizer
tests/normalizer.test.mjs          imported OpenCode coverage
scripts/canary.sh                  new: disposable real-VFS canary
receipts/canary/                   actual canary receipts + SHA256SUMS
```

## Tests

```text
node --test tests/*.test.mjs
# 24 tests, 24 pass, 0 fail
```

The canary also reproduces the base normalizer test. See
`receipts/canary/tests.txt` and `receipts/canary/normalizer-test.txt`.

## Receipts

- `receipts/canary/RECEIPT.md`
- `receipts/canary/canary-summary.json`
- `receipts/canary/leak-scan.txt`
- `receipts/canary/vfs-alpha-usage.txt`
- `receipts/canary/vfs-beta-usage.txt`
- `receipts/canary/SHA256SUMS`

The canary used:

- two disposable Desktop roots (`alpha`, `beta`) with real `fungos-vfs`
- fake CLI homes containing planted canary credentials
- no provider login
- `HOME` redirected to the fake disposable home

It proved:

- consent request is pending and never executes login
- grant writes `oph_...` with `provider_token=false`, `exportable=false`,
  `replayable=false`
- status is granted/revoked/unauthenticated per Desktop and harness
- revoke removes the handle and preserves user work
- refresh re-checks entitlement without refreshing a provider token
- Codex, Claude, and OpenCode usage normalize and ingest; retry is idempotent
- OpenCode Go, OpenCode Bifrost host-handle, and Loki-denied routes are distinct
- cross-Desktop usage injection is denied
- leak scan finds no planted token, credential key, bearer value, or private key
  in receipts or VFS

## Blockers

1. **No canonical remote/PR target was discovered for this scratch lane.**
   The deliverable is a local branch plus `dist/*.bundle` and `dist/*.patch`.
   Publishing a real PR requires the owner to name the target repository.
2. **Live `soil-consent` broker/UI adapter is not exercised.** The request shape
   is compatible; the canary uses the local VFS store. Production must call the
   broker and fail closed on timeout.
3. **Live Geode secret resolution is not exercised.** The canary proves the
   handle is opaque/scoped/expiring/non-exportable/non-replayable only.
4. **Actual provider login is not executed.** It requires explicit user
   authorization and an installed official CLI. `consent` emits the exact
   command and consent text; `login_executed` is always false.
5. **Loki consent/status/refresh remains an owner task.** Current Loki does not
   own this lifecycle, so this lane does not call it as an authority.
6. **No production promotion or new account consent** was performed.

## Coordination

- Main worker `e64c1a2a` confirmed no conflict and left these paths to this lane.
- Messages were queued to the four managed harness workers to consume this
  contract instead of creating a duplicate registry.
- See `COORDINATION.md`.
