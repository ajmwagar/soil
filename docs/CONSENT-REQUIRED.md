# Exact consent required before actual login

Retrieved official docs 2026-12-11. This is a technical provider-boundary
review, not legal advice and not a claim of provider ToS compliance.

## Codex / OpenAI

### Device code (official, beta)

Official doc: <https://learn.chatgpt.com/docs/auth#preferred-device-code-authentication-beta>

User/workspace admin consent required:

1. Enable device-code login in ChatGPT security settings for a personal
   account, or in workspace permissions for a workspace.
2. Run the official CLI command:
   ```sh
   codex login --device-auth
   ```
3. Open the displayed verification link in a browser, sign in with the user's
   own ChatGPT account, and enter the one-time code.

FPL must not read or copy `~/.codex/auth.json`, copy the CLI auth cache, or
replay a private CLI token. The login belongs to the official CLI's own
credential store.

### Sign in with ChatGPT app OAuth (separate integration)

Official doc:
<https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server>

This is not the CLI login. It requires an app OAuth client flow:

- initial `client_id=dynamic_agent_client`;
- stable per-host `ext_agent_host_id`;
- PKCE, state, nonce, loopback `http://127.0.0.1:<port>/auth/callback`;
- scopes `openid profile email offline_access resource.invoke
  chatgpt.tokens.use.direct`;
- `resource=https://api.openai.com/v1`;
- user approval of the app and ChatGPT plan usage;
- app-owned token storage and refresh; app-server receives its own
  `ACCESS_TOKEN`, never a private CLI token.

Exact consent: the user must approve the FPL/OpenAI OAuth app and its requested
ChatGPT-plan usage scopes. The app must retain an issued `client_id` per account
and must not combine registrations or replay CLI credentials.

### API key / enterprise access token

Separate routes only:

```sh
printenv OPENAI_API_KEY | codex login --with-api-key
printenv CODEX_ACCESS_TOKEN | codex login --with-access-token
```

The API-key route is billed through the OpenAI Platform account; the Codex
access-token route is for trusted non-interactive workspaces and requires the
workspace access-token permission plus local Codex permission. Do not use these
as a subscription workaround.

## Claude Code / Anthropic

Official authentication doc:
<https://code.claude.com/docs/en/authentication>

Official monitoring doc:
<https://code.claude.com/docs/en/monitoring-usage>

Consent required:

1. Run the unmodified official Claude Code login:
   ```sh
   claude auth login
   ```
   or start `claude` and complete the official browser login.
2. The user signs in with their own claude.ai, Teams/Enterprise, or Console
   account. Subscription inference remains exclusively through the official
   Claude Code client.
3. If usage export is requested, the user/admin must set the official OTLP
   endpoint and headers. FPL will explicitly set content flags off:
   `OTEL_LOG_USER_PROMPTS=0`, `OTEL_LOG_ASSISTANT_RESPONSES=0`,
   `OTEL_LOG_TOOL_DETAILS=0`, `OTEL_LOG_TOOL_CONTENT=0`,
   `OTEL_LOG_RAW_API_BODIES=0`.
4. FPL must not extract subscription tokens, impersonate the user, intercept
   TLS, add a proxy, or route subscription inference through Loki/Bifrost.

API-key/Console routes are separately authorized; setting `ANTHROPIC_API_KEY`
is not subscription access.

## Loki / Bifrost / Geode

- **Loki:** current Loki is a wire adapter, not an OAuth consent/status/refresh
  authority. It must not replay CLI tokens or Claude subscription tokens.
  Consent/status/refresh support is owner task `loki-consent-1209`.
- **Bifrost:** accepts normalized direct-connection usage; no prompt/content or
  credential ingestion; bounded Prometheus labels; owner task
  `bifrost-usage-1209`.
- **Geode:** profiles may reference opaque scoped handles only. Revoke/logout is
  per Desktop principal; no token material in profiles or receipts; owner task
  `geode-handles-1209`.
- **Desktop isolation:** each Desktop gets its own official CLI config/home;
  no cross-user pooling, shared accounts, or quota/rate-limit evasion.

## Status

Actual login was **not** attempted. The mock qualification only proves profile
install, per-Desktop isolation, mock status/login/logout, consent text, and
usage normalization. The founder/user must explicitly authorize the exact
provider login above before any real credential is created.

## OpenCode

Official docs: <https://opencode.ai/docs/acp/> and
<https://opencode.ai/docs/sdk/>.

Consent required:

1. Use the official login:
   ```sh
   opencode auth login
   ```
   OpenCode owns its credential store. FPL does not read, copy, or replay it.
2. For **OpenCode Go**, the user/workspace must have an entitled OpenCode
   Console subscription and complete the official account connection. Respect
   the monthly, weekly, and 5-hour limits; do not pool accounts or evade quotas.
3. For **Bifrost**, the Bifrost owner must authorize the logical endpoint/model
   and provider policy. The profile references `bifrost-client` /
   `geode://fungos/bifrost/local-key`; Geode leases an opaque handle at launch
   and no key is written into OpenCode config.
4. For MCP, pass stdio/HTTP servers through ACP `session/new`; no MCP-over-ACP
   and no credential in the profile.
5. For a per-task GitMyc worktree, create the worktree before `session/new` and
   use its absolute path as ACP `cwd`.

No OpenCode login, account connection, or quota-affecting dispatch was executed
in the mock qualification. The mock used a local OpenAI-compatible provider.
