# Disposable managed-harness canary

- started: 2026-12-11T15:14:48Z
- host: agora-one
- git: 11985fef712a51e43e51d5a0862ca550f4c5549d
- disposable root: /tmp/fpl-consent-canary.k127fr
- VFS: /home/ajmwagar/.local/bin/fungos-vfs
- global HOME redirected to: /tmp/fpl-consent-canary.k127fr/fake-home

## Result

`canary-summary.json` is the machine-readable result. The canary used real
`fungos-vfs` instances under two disposable Desktop roots, fake CLI homes,
and no provider login.

## What was proven

- consent created a pending request and never executed login
- grant wrote an opaque, expiring, non-exportable, non-replayable handle
- status reported granted/revoked/unauthenticated per Desktop and harness
- revoke removed the handle and preserved the user work file
- refresh re-checked entitlement without refreshing a provider token
- Codex, Claude, and OpenCode usage normalized, ingested, and deduplicated on retry
- OpenCode Go and OpenCode Bifrost host-handle routes were distinct; Loki was denied
- Theseus used its existing native session boundary
- subscription proxy/replay, cross-Desktop, pooling, and quota bypass were denied
- no planted provider token, credential key, bearer value, or private key appeared in receipts or VFS

## Tests

- `tests.txt`: full lane suite
- `normalizer-test.txt`: base normalizer test
- `leak-scan.txt`: receipt and VFS leak scan

## Gaps

- live `soil-consent` broker/UI adapter not exercised; local VFS canary only
- live Geode secret resolution not exercised; opaque handle shape only
- actual provider login not executed; requires explicit user authorization
- no canonical remote/PR target discovered; local branch/bundle/patch
