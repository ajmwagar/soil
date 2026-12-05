# Consent broker

`soil-consent` is the host-owned, blocking consent boundary. It is not a second
ACL and it is not Unibus-only.

```text
Unibus grant request ─┐
Spore Store install  ─┤
outbound mail/chat   ─┼─> ConsentBroker ─> system consent surface
Spore capability ask ─┘         │
                                └─ blocks until allow/deny/timeout
```

The caller checks for an existing valid grant first. The broker is used only
when a grant is missing, stale, escalated, or explicitly per-use.

## Request

A request carries the exact action, host-attested principal, payload digest,
effects, scopes, resources, requested lifetime and an optional preview.

The preview is untrusted presentation data. Approval binds to the payload
digest, never to the rendered preview. The host frames the preview with a
trusted header, canonical facts and the decision controls.

## Decision

The broker blocks until one of:

```text
allow once
allow session
allow persistent
deny
timeout
cancel
```

No UI, no decision, a closed surface or a timeout all deny.

## Boundaries

- The broker does not sign grants.
- The broker does not store the Unibus or Mycelium grant table.
- Unibus still verifies and enforces its own grants.
- Mycelium still owns signed identity/scopes/revocation.
- Spore Store approves installation capability sets; it does not become an ACL.
- The consent surface gets one request and cannot enumerate or approve others.

The first adapter is `unibus-consent`, which lowers an approved request into a
normal `NodeGrant`. A `ScopedGrant`/MCP adapter and Mycelium scope adapter use
the same decision.

## Bound request and decision (additive)

`soil-consent::bound` adds a typed, exact-binding request/decision path without
changing the existing broker or popup wire shape. It binds:

```text
request_id, requester, requester_kind, requester_device, principal, target,
resource, action, payload_digest, effects, scope, audience, nonce,
issued_at_ms, expires_at_ms
```

A `BoundDecision` carries the same binding plus the approver device, principal,
actor, presence method and decision time. `authorize_decision` checks expiry,
single-use nonce, exact binding, approver grant and revocation, scope, and
human presence. The host supplies canonical grant/revocation evidence through
the `ConsentTrust` trait; this module does not issue or persist grants.

The smallest step-up increment accepts only `LocalHostPresence`, verified by the
host. WebAuthn UV and TOTP are represented but rejected as `StepUpUnavailable`
until an fpl-auth relying-party verifier and independent user verification are
wired. No OTP code is accepted, no credential is forwarded, and an agent cannot
approve its own request. A human on the requester's same trusted device can
approve only through distinct verified presence; other trusted devices are
eligible without target-host access.

Denials return a `DenialCode` plus `remediation` so callers can tell the user
what to do (new request, different device, narrower scope, re-enroll, etc.).

`ReplayCache` is in-memory for tests and single-process use. `FileReplayCache`
is an optional root-owned, atomically replaced journal of request id/nonce/expiry
entries; a failed write removes the in-memory allow and returns
`StorageUnavailable`, so a decision cannot be accepted without durable replay
protection.
