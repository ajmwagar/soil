# PR: Loki unified inference connection manager

Marker: `FPL-LOKI-INFERENCE-CONNECTIONS-1211`  
Marbles: `bifrost-d4ay`  
Branch: `feat/loki-connection-manager`  
Worktree: `/home/ajmwagar/work/loki-inference-connections-1211`

## Summary

Adds a Desktop-scoped inference connection manager above the managed harnesses:

- add/test/list/update/revoke for API-key providers
  (`opencode-go`, `openrouter`, OpenAI/Anthropic-compatible, extensible custom)
- official-account consent via the shared `harness-account` lifecycle, with no
  provider token replay
- self-hosted UMIE and Yggdrasil catalog discovery with model health, context,
  hardware placement, capacity, and capability metadata
- endpoint trust/SSRF validation with pinned DNS answers and no redirects
- scoped credential delivery via opaque handles and environment-variable names
- model catalog projection to Pi/OpenCode config and catalog-only
  Codex/Claude/Theseus
- bounded inference with fallback and content-free usage receipts
- revoke/reprojection and refresh

No provider login, paid call, model download, global config overwrite, or
subscription entitlement widening was performed.

## Files

```text
tools/loki-connections.mjs       connection lifecycle, catalog, projection, infer
tools/endpoint-trust.mjs         SSRF/endpoint classification and DNS checks
tools/endpoint-client.mjs        bounded pinned-DNS HTTP client
tools/inference-catalog.mjs      UMIE/Yggdrasil/OpenAI catalog normalization
fixtures/mock-openai-server.mjs  deterministic explicit fixture
tests/endpoint-trust.test.mjs
tests/inference-catalog.test.mjs
tests/loki-connections.test.mjs
scripts/loki-canary.sh
docs/loki-inference-connections.md
receipts/loki-canary/
```

## Tests

```text
node --test tests/*.test.mjs
# 42 tests, 42 pass, 0 fail
```

The suite includes the shared consent/entitlement lane plus new endpoint trust,
catalog, projection, SSRF, official consent, update/rotate/revoke, and
fallback/usage tests.

## Actual canary receipts

`receipts/loki-canary/` contains:

- `canary-summary.json`
- `RECEIPT.md`
- `host-discovery.json` — no healthy DGX Spark text model; explicit fixture used
- `actual-self-hosted-inference.json` — real Mac Studio Qwen decision inference
- `pi-inference.json`, `opencode-inference.json` — sanitized actual harness
  inference through the projected config
- `mock-requests.jsonl` — fixture request log with no prompt/credential values
- `vfs-connections.txt`, `vfs-catalog.txt`, `vfs-projections.txt`, `vfs-usage.txt`
- `leak-scan.txt`
- `SHA256SUMS`

The canary proves:

- API-key connection add/test/list/update/revoke
- official consent pending -> granted, no token replay
- UMIE and Yggdrasil catalog health/hardware/placement/capacity
- SSRF denials for metadata, private external DNS, and unauthorized custom hosts
- projection to Pi/OpenCode with env references and catalog-only subscription
  harnesses
- actual Pi and OpenCode inference (`MOCK_OK`) with usage
- manager fallback from a dead primary to a healthy connection
- revoke and reprojection remove the model
- leak scan finds no fixture key, credential key, bearer value, or private key

## Blockers

1. No healthy DGX Spark text model was discovered. The canary used the explicit
   local fixture. A DGX-specific receipt remains blocked.
2. External paid providers were not called. No paid call or new account consent
   was authorized.
3. Live Geode secret resolution was not exercised; env-held fixture key and
   opaque handles were used.
4. UMIE/Yggdrasil owner coordination is durable in Marbles
   (`FuturePresentLabs/umie-k99j`, `yggdrasil-mrcu`); no live owner response was
   observed.
5. No canonical git remote/PR target was found for this scratch lane; review
   artifacts are local bundle/patch files.
