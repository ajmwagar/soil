# PR: Epic mcp-ec200d692faf15ba vertical slice

Epic: `mcp-ec200d692faf15ba`  
Integration task: `mycelium-program-6bd5`  
Branch: `feat/loki-connection-manager`  
Worktree: `/home/ajmwagar/work/loki-inference-connections-1211`

## Summary

Adds the integration contract and actual route receipts for:

```
Desktop install -> provider registration/discovery -> Bifrost
-> managed Pi -> real task -> usage -> revocation/isolation
```

The branch reuses the existing managed-harness profiles, shared consent/status/
revoke lifecycle, UMIE/Yggdrasil discovery, Bifrost routes, and Geode boundary.
It adds the Loki connection manager, endpoint trust/SSRF checks, catalog
normalization/projection, and the epic vertical-slice canary.

## Evidence

See `receipts/epic-mcp-ec200d692faf15ba/`:

- local Bifrost health and model route
- real Mac Studio Yggdrasil discovery
- actual managed Pi and OpenCode inference through Bifrost
- real coding task via the existing authorized Pi/opencode-go credential
- content-free usage from manager and Bifrost
- revocation and beta Desktop isolation
- hosted Bifrost/Geode credential blocker evidence
- full tests and leak scan

`epic-summary.json` reports `status: pass`; tests are 42/42; leak scan finds no
canary key, credential key, bearer value, or private key.

## Review / merge

- Shared consent/entitlement and Loki connection manager are merged.
- Main worker's qualified OpenCode/Theseus profiles and normalizer are imported.
- Pi/Codex/Claude/OpenCode lane receipts were reviewed. Codex is a separate
  mycelium repo commit; OpenCode is uncommitted. They are not force-merged.
- UMIE/Yggdrasil coordination is in Marbles.

## Blockers

1. Hosted Bifrost model catalog is 401 and the `bifrost-client` Geode lease is
   unavailable on this host; local Bifrost replica used instead.
2. No healthy DGX Spark text model; local fixture and Mac Studio Qwen used.
3. Real task used the existing authorized Pi/opencode-go credential; cost
   `$0.000235662`, no new account consent.
4. No live UMIE/Yggdrasil owner response; durable Marbles tasks exist.
5. Codex has no local Responses-capable model; real Bifrost exposed only
   `fpl/llm` chat. One 16-token probe fell back to OpenRouter/Reka, cost about
   `$0.00003068`; no further call. Device/SIWC login still needs user consent.
6. Local Yggdrasil exposes a decision model, not a chat model; Pi's chat task
   used the authorized hosted Bifrost route. No DGX Spark chat model was found.
5. No canonical remote/PR target for this scratch branch; local bundle/patch.

No production promotion, global config write, secret in receipts, or
subscription entitlement widening.
