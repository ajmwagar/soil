# Epic mcp-ec200d692faf15ba integration contract

Title: **Unified inference and managed harnesses — first vertical slice**  
Epic: `mcp-ec200d692faf15ba`  
Integration task: `mycelium-program-6bd5`  
Loki/Bifrost/Geode task: `bifrost-d4ay`  
UMIE owner task: `FuturePresentLabs/umie-k99j`  
Yggdrasil owner task: `yggdrasil-mrcu`

Reused launch tasks:

```text
mcp-dd6a90bced0169d0  Managed Pi
mcp-e6fd5279260dfa6e  Managed Codex
mcp-6c3eeaf8eb072682  Managed Claude Code
mcp-b516ef0a146257ca  Managed OpenCode
mcp-126c5597af87600b  Loki Bifrost Geode harness integration
```

## Pipeline contract

```
Desktop install
  -> provider registration/discovery
  -> Bifrost authorized route
  -> managed Pi projection
  -> real task
  -> usage attribution
  -> revocation + Desktop isolation
```

| Stage | Contract / artifact | Authority |
| --- | --- | --- |
| Desktop install | `fpl.desktop-spore-install@1`; `spores/installs/<desktop>/<harness>.json` | `profile-manager` / Loam; existing profile registry |
| Provider registration | `fpl.loki.inference-connection.v1`; `inference/connections/<id>.json` | connection manager; no second harness registry |
| Provider discovery | `fpl.loki.catalog.v1`, `fpl.loki.model.v1` | UMIE `/v1/models` + `/v1/umie/capabilities`; Yggdrasil `/node/status` + `/v1/models`; OpenAI-compatible `/v1/models` |
| Endpoint trust | `fpl.loki.endpoint-trust.v1` | `tools/endpoint-trust.mjs`; pinned DNS, no redirects, metadata/private denial |
| Bifrost route | OpenAI-compatible Bifrost endpoint; authorized user key via Geode/env | Bifrost; connection manager stores no key |
| Managed Pi | `fpl.loki.harness-projection.v1` -> Pi `models.json`; env-only `apiKey` | Pi; no global config write |
| Real task | existing Pi agent auth + `pi --provider opencode-go` | existing authorized credential; no new consent |
| Usage | `fpl.loki.inference.usage.v1`; `fpl.bifrost.usage-summary@1` | Bifrost ledger + content-free manager usage |
| Revocation | `fpl.loki.inference-revoke.v1`; projection removes model | connection manager; user work retained |
| Isolation | separate Desktop VFS roots and Pi agent dirs | per-Desktop paths; beta has no alpha connection/catalog |

## Invariants

- No provider token, API key, bearer value, or private key in manifests,
  projections, transcripts, or receipts.
- API-key connections store an opaque `oph_...` handle plus an env variable
  **name**; official-account connections store only a consent request id.
- No global `~/.pi`, `~/.config/opencode`, or other global harness config write.
- Subscription modes are catalog-only; `subscription_widened` is always false.
- No DNS rebinding: validated addresses are pinned into the HTTP lookup.
- No paid call without an existing authorized credential; the real-task receipt
  records cost and confirms no new account consent.

## Review and merge status

| Lane | Status | Integration decision |
| --- | --- | --- |
| Shared consent/entitlement/usage (`mcp-126c...`, `bifrost-d4ay`) | 42 tests pass; real-VFS canary | **merged into this branch** |
| Main managed-harness profiles/normalizer (`e64c1a2a`) | mock-qualified; OpenCode/Theseus profiles and normalizer | **imported/merged** |
| Managed Pi (`mcp-dd6a...`) | vertical-slice canary passed: Pi 0.2.0 install, Bifrost/real Yggdrasil discovery, hosted `fpl/llm` ACP task, attach + followUps, usage, revoke/isolation | **accepted**; owner fix `chat-completions -> chat` applied; 437 Pi models projectable |
| Managed Codex (`mcp-e6fd...`) | commit `7333898` mock-qualified; shared consumption accepted; alignment `d3698ba` fast-forwarded into active `pi/codex-spore-1209`; 6/6 tests | **merged** into Codex active branch; canonical lock pins `44431aa` |
| Managed Claude (`mcp-6c3e...`) | mock-qualified; live CLI absent | reviewed; not merged |
| Managed OpenCode (`mcp-b516...`) | official ACP mock-qualified; 9/9 tests; worktree uncommitted | reviewed; not merged until committed/qualified |
| Catalog compatibility (`a976f96`) | 29/29 tests; real Bifrost discovery; `fpl.provider.projection.v1` compatibility view | reviewed; not merged as a second registry |
| UMIE owner (`FuturePresentLabs/umie-k99j`) | durable Marbles coordination | no live owner response observed |
| Yggdrasil owner (`yggdrasil-mrcu`) | durable Marbles coordination | no live owner response observed |

Only qualified, tested changes are merged. Uncommitted worktrees and separate
repositories are not force-merged.

## Actual receipts

`receipts/epic-mcp-ec200d692faf15ba/`:

- `epic-summary.json`
- `bifrost-health.json`, `test-bifrost.json`
- `test-yggdrasil-real.json` — real Mac Studio Yggdrasil discovery
- `pi-bifrost-inference.json`, `opencode-bifrost-inference.json` — actual
  harness inference through local Bifrost
- `hosted-pi-real-task.json`, `hosted-pi-route-ok.txt` — real coding task via
  existing authorized Pi/opencode-go credential
- `infer-bifrost.json`, `bifrost-usage-summary.json` — usage
- `projection-pi-before.json`, `projection-pi-after-revoke.json` — projection and
  revocation
- `list-beta.json`, `projection-pi-beta.json` — Desktop isolation
- `hosted-bifrost-health.json`, `hosted-bifrost-models.*`,
  `geode-bifrost-client.*` — hosted route/credential blockers
- `tests.txt`, `leak-scan.txt`

## Pi vertical-slice review

Evidence: `/home/ajmwagar/work/fpl-acp-canonical-1211/receipts/vertical-slice/summary.json`

The Pi lane passed the actual chain: managed Pi 0.2.0 Desktop install -> Loki
add/test Bifrost (existing authorized key via env only) + real Mac Studio
Yggdrasil discovery -> projection -> managed Pi ACP hosted task through Bifrost
`fpl/llm` -> attach + two followUps (HOSTED/STEER) -> usage 5628 in / 325 out ->
real local Yggdrasil Qwen decision task -> revoke Bifrost -> Pi models 0 -> beta
isolation 0 connections.

Owner fix applied in canonical `tools/inference-catalog.mjs`:
`chat-completions` is normalized to harness `chat` while `decision` is
preserved. Regression fixture: `fixtures/bifrost-real-models.json`; regression
test: `tests/inference-catalog.test.mjs`. The Pi receipt aliased 423 models and
reported 437 projectable Pi models after normalization.

## Blockers reported to epic

1. Hosted Bifrost (`100.70.187.127:4040`) health is `ok` with 465 models, but
   `/v1/models` returns `401`; the `bifrost-client` Geode profile has no secret
   on this host (`lease refused`). No authorized hosted Bifrost key was
   available, so the Bifrost route was qualified with a disposable local replica.
2. No healthy DGX Spark text model was discovered. Local fixture and the
   existing Mac Studio Qwen decision model were used; DGX-specific hardware
   remains unavailable.
3. Real task used the existing authorized Pi/opencode-go credential; no new
   account consent was requested. Cost was `$0.000235662`.
4. UMIE/Yggdrasil owner coordination is durable in Marbles; no live owner
   response was observed.
5. No canonical git remote/PR target for the scratch integration branch.
6. Codex has no local Responses-capable model; real Bifrost discovery exposed only
   `fpl/llm` chat. One 16-token probe fell back to OpenRouter/Reka before the
   limitation was understood, cost about `$0.00003068`; no further call.
7. Actual Codex device/SIWC login still requires explicit user consent.
8. Local Yggdrasil exposes a decision model, not a chat model; Pi's chat task
   used the authorized hosted Bifrost route. No DGX Spark chat model was found.
