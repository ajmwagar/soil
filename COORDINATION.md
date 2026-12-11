# Coordination record

Marker: `FPL-MANAGED-HARNESS-CONSENT-1209`

- Worker: `be7f1e66-f752-440e-b022-3e6bae1bbbd6` (`Loki-Bifrost-Geode-harness-integration`)
- Main worker: `e64c1a2a-c405-47e3-b246-d66480d31e6b` (`artifact-p0-browser-closure`)
- Founder authorized parallel launch.

## Main worker handoff

The main worker confirmed it is **not** writing shared consent/status/revoke,
entitlement policy, or an account store. It left these paths to this lane:

```text
tools/provider-policy.mjs
tools/harness-account.mjs
tools/vfs-store.mjs
tests/provider-policy.test.mjs
tests/harness-account.test.mjs
tests/usage-ingest.test.mjs
docs/contracts.md
receipts/canary*
```

It asked this lane to consume, not duplicate:

```text
profiles/{pi,theseus,codex,claude,opencode}.json
tools/usage-normalizer.mjs exports
connectors/loki-bifrost-geode.json
connectors/soil-agents-adapters.json
docs/CONSENT-REQUIRED.md
docs/PROVIDER-DOCS-AUDIT.md
```

This worktree imports those registry/profile/normalizer updates and adds only
the shared account/policy/ingestion layer. `tools/profile-manager.mjs` remains
mock-only; its `home/<harness>/auth-state.json` is not treated as the shared
account store.

## Harness workers

Coordination messages were queued to:

```text
2238194  Managed-OpenCode-launch
2237768  Managed-Pi-launch
2237968  Managed-Claude-Code-launch
2237834  Managed-Codex-launch
```

The message asked them to consume this shared contract rather than create a
second consent/entitlement registry, and to report any required field or deny
code.

## Boundaries observed

- No provider login was executed.
- No private CLI credential store was read.
- No global config was overwritten.
- No production promotion or account consent was performed.
- The canary used a disposable `/tmp` root with real `fungos-vfs`.

## Expanded scope: Loki unified inference connection manager

Marker: `FPL-LOKI-INFERENCE-CONNECTIONS-1211`

- Bounded Marbles task: `bifrost-d4ay` (project `bifrost`)
- UMIE owner coordination task: `FuturePresentLabs/umie-k99j`
- Yggdrasil owner coordination task: `yggdrasil-mrcu`
- Main managed-harness worker `e64c1a2a` confirmed the shared account/entitlement
  paths belong to the previous lane; this lane reuses them and does not create a
  second harness or consent registry.
- The connection manager reuses the existing UMIE `/v1/models` +
  `/v1/umie/capabilities` discovery, Yggdrasil `/node/status` + `/v1/models`,
  and Bifrost/Geode boundaries.

No active UMIE/Yggdrasil owner session was present during qualification, so the
coordination is durable in the Marbles tasks above. The canary records the
absence of a healthy DGX Spark text model rather than substituting an
unverified device.
