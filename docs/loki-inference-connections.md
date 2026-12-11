# Loki unified inference connection manager

Marker: `FPL-LOKI-INFERENCE-CONNECTIONS-1211`  
Marbles: `bifrost-d4ay`  
Coordination: `FuturePresentLabs/umie-k99j`, `yggdrasil-mrcu`

The connection manager is a Desktop-scoped layer above the managed harnesses.
It owns provider connections and the model catalog; it does **not** own a second
harness registry. Harness profiles remain the registry of record.

## Connection lifecycle

```
add -> test -> list -> project -> infer -> refresh -> revoke
```

The CLI is `tools/loki-connections.mjs`:

```sh
node tools/loki-connections.mjs add \
  --desktop-root /tmp/desktop-alpha --desktop-id alpha \
  --name openrouter --provider openrouter \
  --auth api-key --api-key-env FPL_OPENROUTER_KEY

node tools/loki-connections.mjs test \
  --desktop-root /tmp/desktop-alpha --desktop-id alpha --connection conn_...

node tools/loki-connections.mjs project \
  --desktop-root /tmp/desktop-alpha --desktop-id alpha --id conn_...
```

### Provider presets

| Preset | Protocol | Kind | Notes |
| --- | --- | --- | --- |
| `opencode-go` | `openai-chat` | `external-api` | official OpenCode Go endpoint |
| `openrouter` | `openai-chat` | `external-api` | OpenRouter API |
| `openai-compatible` | `openai-chat` | custom | explicit custom endpoint required |
| `anthropic-compatible` | `anthropic-messages` | custom | explicit custom endpoint required |
| `umie` | `umie-systemone` | `self-hosted` | UMIE `/v1/models` + `/v1/umie/capabilities` |
| `yggdrasil` | `yggdrasil-openai` | `self-hosted` | Yggdrasil `/node/status` + `/v1/models` |
| `custom` | caller-selected | custom | extensible endpoint/protocol |

`add` reuses the existing `profile-manager` registry records
(`harnesses/<harness>.json`) and writes connections at:

```text
inference/connections/<connection_id>.json
inference/index-<desktop_id>.json
inference/catalog/<connection_id>.json
inference/projections/<harness>.json
bifrost/usage/<desktop_id>/<ingest_id>.json
```

## Credentials

No provider token is written to a manifest, receipt, transcript, or catalog.

- API-key routes store an opaque `oph_...` handle and the **name** of an
  environment variable. The value is resolved only in memory for `test`/`infer`.
- Official-account routes reuse `tools/harness-account.mjs` consent. They store
  only the consent request id and account path. They never replay a provider
  token.
- Self-hosted routes may use no credential or the same opaque/env delivery.
- Projection emits `$FPL_..._KEY` (Pi) and `{env:FPL_..._KEY}` (OpenCode), never
  the value.

The canary plants a random fixture key in the environment and scans both the
receipts and the VFS for that value and for credential-shaped fields; it finds
none.

## Endpoint trust and SSRF

`tools/endpoint-trust.mjs` distinguishes:

- `external-api`: HTTPS only, public DNS only, metadata/private/link-local/
  loopback/mixed DNS answers denied. A custom host needs explicit authorization.
- `self-hosted`: HTTP/HTTPS loopback/private/Tailscale allowed, but metadata
  addresses are always denied.

Userinfo, fragments, secret query parameters, invalid ports, and redirects are
denied. The validated addresses are pinned into the HTTP client lookup so DNS
rebinding cannot change the destination after validation.

## Catalog

The normalized catalog schema is `fpl.loki.catalog.v1`, with model records
`fpl.loki.model.v1`:

- `context_tokens`, `max_output_tokens`
- `capabilities` (`chat`, `decision`, …)
- `hardware` (node, OS/arch, accelerators, memory)
- `placement` (Yggdrasil node/runtime/desired/served model)
- `capacity` (active requests, KV cache tokens/usage, sessions, latency)
- health and source

Unknown values stay `null`; the manager does not fabricate context windows or
hardware facts.

## Projection

`project` writes per-Desktop projection records to
`inference/projections/<harness>.json` and, when `--desktop-root` is supplied,
to `<desktop>/home/<harness>/inference.projected.json` plus harness-specific
config files. It never writes `~/.config` or a global harness config.

- **Pi:** `models.projected.json` with OpenAI-compatible providers and
  `apiKey: "$ENV_NAME"`.
- **OpenCode:** `opencode.projected.json` with
  `apiKey: "{env:ENV_NAME}"`.
- **Codex / Claude Code / Theseus:** catalog-only. Their subscription modes are
  never widened; `subscription_widened` is always `false`.

## Inference and fallback

`infer` performs a bounded, content-free request through a connection and falls
back to `--fallback-connection` on network/429/5xx failures. It records
`fpl.loki.inference.usage.v1` with token counts, latency, fallback origin, and
`content: "omitted"`. Prompts and responses are not stored in usage.

## Canary

`scripts/loki-canary.sh` uses:

- real `fungos-vfs`
- a deterministic local OpenAI/UMIE/Yggdrasil fixture
- isolated Pi and OpenCode config/data homes
- a random env-held fixture key
- no provider login, paid call, model download, or global config write

It also records honest host discovery: no healthy DGX Spark text model was
found, so the explicit fixture was used. The existing Mac Studio Yggdrasil node
and its Qwen decision model were queried for real self-hosted health/inference.

## Boundaries and blockers

- No live DGX Spark text model was discovered; this is a blocker for a
  DGX-specific inference receipt.
- External OpenRouter/OpenCodeGo/OpenAI/Anthropic calls were not made: no paid
  calls and no new account consent.
- Live Geode secret resolution was not exercised; the canary used an env-held
  fixture key and opaque handles.
- UMIE/Yggdrasil owner coordination is durable via Marbles tasks, not a live
  owner session; no owner response was observed during the canary.
- No global config overwrite, production promotion, model download, or
  subscription entitlement widening.
