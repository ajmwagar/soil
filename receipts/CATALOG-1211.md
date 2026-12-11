# Unified Loki provider catalog — Desktop projection

Status: **implemented and disposable-canary qualified**, 2026-12-12.
No production promotion, provider login, paid call, credential read/write, or
global harness config change.

## Contract

```text
providers/<desktop>/index.json                  catalog provider ids/revision
providers/<desktop>/providers/<id>.json         provider facts + opaque handle
providers/<desktop>/projection.json             canonical projection
```

`fpl.provider.projection.v1` carries:

- Desktop id, catalog revision, generated/expiry time, digest;
- provider health and model metadata (context, max output, capabilities,
  hardware, placement, capacity);
- per-harness mode/route entries with entitlement decision;
- only opaque `geode://` credential handles, never provider keys;
- explicit denied harnesses/reasons.

## Provider coverage

- API-key providers: OpenRouter, OpenCodeGo, OpenAI/Anthropic-compatible and
  extensible custom endpoint/protocol.
- Self-hosted UMIE/Yggdrasil models through Bifrost discovery, with hardware,
  placement, capacity and capability metadata.
- Subscription inference is excluded from catalog routing. Codex subscription
  remains on the official CLI/app-server login; Claude subscription remains on
  the official Claude Code client; OpenCodeGo subscription remains official.

## Compatibility / fail-closed behavior

- Codex accepts only `openai-responses` on the authorized Bifrost/API-key route.
- OpenCode accepts chat/responses host routes.
- Pi/Theseus currently fail closed because they have no catalog host mode; this
  avoids widening subscription entitlement.
- Claude Code fails closed on Bifrost because no Anthropic Messages route is
  asserted by this catalog.
- Unknown provider, model protocol, route, missing profile, down/revoked model,
  exportable/replayable credential, private endpoint without explicit opt-in,
  public plain HTTP, and credential-bearing URLs are denied.
- Refresh advances catalog revision/digest. Revoke removes the provider from
  the next projection.

## Canary evidence

`receipts/catalog-canary/summary.json`

- 4 providers added into disposable VFS; Bifrost fixture discovered
  `fpl/coder` (DGX Spark, vllm, 256K context), `fpl/local-chat` (M1 Max, MLX),
  and excluded `fpl/down`.
- Initial Codex models: `fpl/coder`, `custom/agent` (Responses-compatible only).
- OpenCode models included chat and responses, including OpenRouter/OpenCodeGo.
- Pi/Claude/Theseus denied with explicit reasons.
- Update advanced revision `5 -> 6` and changed digest.
- Revoke advanced revision `6 -> 7` and removed OpenRouter from projection.
- Public HTTP endpoint was denied (`trust_negative_status = 1`).
- No secret material present; only opaque handles.

Tests: `node --test tests/*.test.mjs` — **29 pass**.

## Consumers

The Codex lane consumes this projection through
`/home/ajmwagar/work/fpl-codex-spore-1209/tools/codex-spore/provider-projection.mjs`:

- verifies Desktop/schema/revision/digest/expiry/revocation;
- selects only compatible Responses entries;
- generates `CODEX_CONFIG` with an opaque host handle, no secret;
- polls changes and denies prompts on revoked/expired projections;
- optional auto-restart applies a changed valid projection after in-flight work.

Codex test receipt:
`/home/ajmwagar/work/fpl-codex-spore-1209/receipts/codex-spore/qualification/projection-test.txt`.

## Blockers

1. No canonical remote/PR target for this scratch lane; review is a local
   branch/bundle/patch.
2. Live Bifrost/UMIE/Yggdrasil production discovery was not used; canary uses a
   local fixture because DGX/Studio health and authorization were not guaranteed.
3. No paid provider call, login, or credential resolution was attempted.
4. Live Geode handle resolution remains the host's launch-time responsibility.
5. No production harness config write or promotion was performed.

## Reproduction

```sh
cd /home/ajmwagar/work/fpl-loki-catalog-1211
node --test tests/*.test.mjs
./scripts/catalog-canary.sh
```
