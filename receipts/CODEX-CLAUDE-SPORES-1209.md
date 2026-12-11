# Managed Codex and Claude Code harness profiles

Status: **mock-qualified only**, 2026-12-11. No production, global config,
provider login, token access, proxy, TLS interception, DNS, or website P0
change. No claim of provider ToS compliance is made.

## What was verified first

Official provider docs/terms were fetched and checked before implementation:

- Codex auth: <https://learn.chatgpt.com/docs/auth>
- Codex device-code beta:
  <https://learn.chatgpt.com/docs/auth#preferred-device-code-authentication-beta>
- Codex SIWC app-server:
  <https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server>
- Codex SIWC sign-in:
  <https://developers.openai.com/siwc/token-sharing-open-source/sign-in>
- Codex access tokens:
  <https://learn.chatgpt.com/docs/enterprise/access-tokens>
- OpenAI Terms of Use: <https://openai.com/policies/terms-of-use/>
- OpenAI Services Agreement: <https://openai.com/policies/services-agreement/>
- Claude Code authentication:
  <https://code.claude.com/docs/en/authentication>
- Claude Code monitoring:
  <https://code.claude.com/docs/en/monitoring-usage>
- Anthropic Consumer Terms: <https://www.anthropic.com/legal/consumer-terms>

Full audit: `docs/PROVIDER-DOCS-AUDIT.md`.

Key verified facts:

- Codex device-code login is official beta and must be enabled in ChatGPT
  security/workspace permissions.
- Codex app OAuth for app-server is a separate documented SIWC flow. Its
  access token is app-owned and supplied to app-server; it is not a private CLI
  token.
- Codex CLI auth is cached by the official CLI; copying/replaying that cache is
  not part of this implementation.
- OpenAI terms prohibit sharing account credentials and circumventing rate or
  usage limits.
- Claude Code subscription login is the official `claude auth login` browser
  flow; inference remains through the unmodified official client.
- Claude Code OTel content logging is off by default and can be explicitly
  disabled.
- Anthropic consumer terms prohibit sharing account credentials and, outside
  API-key use or explicit permission, automated/non-human access and bypassing
  protective measures.

## Implemented

Worktree: `/home/ajmwagar/work/fpl-managed-harnesses-1209`

```text
profiles/pi.json       existing Pi Spore profile
profiles/codex.json    official Codex login/app-OAuth/API profiles
profiles/claude.json   official Claude Code login + OTel profile
tools/profile-manager.mjs
tools/usage-normalizer.mjs
tests/normalizer.test.mjs
connectors/loki-bifrost-geode.json
connectors/soil-agents-adapters.json
docs/CONSENT-REQUIRED.md
receipts/qualification/
```

The profile manager writes a Desktop-scoped installation record to VFS under
`spores/installs/<desktop>/<harness>.json` and creates an isolated
`home/<harness>` directory. It does not write a global registry. The account
directories are separate per Desktop:

```text
CODEX_HOME=<desktop>/home/codex
CLAUDE_CONFIG_DIR=<desktop>/home/claude
```

`actual-login` returns the exact official command and consent text but exits 2
without executing it. `mock-login` writes only a mock state record with
`credentials: none`.

The usage normalizer accepts Codex turn usage and Claude Code OTLP metrics and
emits `fpl.provider.usage.v1` plus Prometheus series. It rejects prompt,
response, tool-content, and credential fields. Prometheus labels are limited to
`provider`, `harness`, `desktop`, `model`, `route`, and `direction`; session and
user identifiers are not labels.

## Mock qualification results

Evidence: `receipts/qualification/`

- Codex and Claude profiles installed into Alpha and Beta Desktop roots; no
  global profiles written.
- Mock login in Alpha produced mock state only; Beta remained logged out.
- The two Desktops had distinct home paths and no cross-Desktop auth state.
- `actual-login` for Codex device code returned:
  `codex login --device-auth`, `executed=false`, exit 2.
- `actual-login` for Claude returned:
  `claude auth login`, `executed=false`, exit 2.
- Mock logout removed only Alpha's mock state.
- User work in the Alpha Codex home survived logout and uninstall.
- Exact consent-mode outputs were captured for Codex device code, SIWC app
  OAuth, API key, and enterprise access token, and Claude official/API routes;
  every one reported `executed=false` and exit 2.
- Codex usage normalized 1 record; Claude OTLP normalized 3 records.
- No prompt/authorization/session label appeared in normalized output.
- Official Codex and Claude CLIs are not installed on Agora:
  `codex:not-installed`, `claude:not-installed`.

## Receipt hashes

```text
consent doc    76318c96e8ad11afa654dc91de8eda12d0b91bc810217666c859e31172dc3cd1
provider docs  339b0d6916d4470ec83a9e4962ccddda7d3576a708a35fb65b06a5bf01a1b485
summary        22c99d1d3475429e29d9878611f386c0d9acf908c3e5578159b005efcc8465f2
```

## Blocked / requires user authorization

- **Codex live login:** user/workspace must enable device code and complete the
  browser one-time code; or app owner must register/authorize the separate SIWC
  OAuth app and its ChatGPT-plan scopes; or use an authorized API key/enterprise
  access token. None was attempted.
- **Claude live login:** user must complete the official `claude auth login`
  browser flow with their own account; OTel endpoint/headers require user/admin
  consent. No token extraction or proxy was attempted.
- **Actual Spore adapter packages:** Codex and Claude official CLIs are not
  installed, so there is no live harness adapter to qualify. The profiles are
  installation records, not a claim that a Codex/Claude binary is present.
- **Loki consent/status/refresh:** current Loki is a wire adapter and does not
  own these provider lifecycles. Owner task `loki-consent-1209`; Claude
  subscription must not route through Loki.
- **Bifrost usage ingestion:** normalizer exists, but Bifrost owner must accept
  the normalized schema/collector path. Task `bifrost-usage-1209`.
- **Geode scoped handles:** owner must provision opaque handles and revocation.
  Task `geode-handles-1209`.
- **Director harness selection:** current Director has no official harness
  selector. No core Director change was made. Task `director-harness-1209`.
- **ACP where supported:** Pi ACP is qualified; Codex app-server and Claude
  Code are not ACP harnesses. They need official adapters, not a synthetic ACP
  shim.

## Exact next consent

See `docs/CONSENT-REQUIRED.md`. In short:

1. Codex device code: enable in ChatGPT settings/workspace, then authorize
   `codex login --device-auth` in a browser.
2. Codex SIWC app OAuth: separately approve the app and its
   `chatgpt.tokens.use.direct`/`resource.invoke` scopes; app-server gets its own
   app-owned token.
3. Claude Code: complete official `claude auth login`; subscription inference
   stays in official Claude Code; OTel content flags off.
4. Loki/Bifrost/Geode owners approve the lifecycle, normalized usage schema,
   and scoped handles.

## Not changed

- No provider login, token read/copy, auth cache read, proxy, TLS interception,
  or credential-store change.
- No global `~/.codex` or `~/.claude` change.
- No production service, DNS, website P0, or Director core change.
- No new harness registry or second task/annotation store.
