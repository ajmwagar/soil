# Official provider documentation audit

Retrieved 2026-12-11. Technical review only; not legal advice or a compliance
certification.

## Codex / OpenAI

- <https://learn.chatgpt.com/docs/auth>
  - Two local sign-in methods: Sign in with ChatGPT (subscription) and API key
    (usage-based).
  - Device code authentication is documented beta: enable it in ChatGPT
    security settings or workspace permissions, run `codex login --device-auth`,
    open the link, and enter the one-time code.
  - CLI credentials are cached by the official CLI; treat `~/.codex/auth.json`
    like a password.
- <https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server>
  - App-server uses an OAuth access token authorized for the user's ChatGPT plan.
  - The app supplies its own token as `ACCESS_TOKEN`; Codex sends it to the
    Responses API. The app manages refresh and resumes with `thread/resume`.
- <https://developers.openai.com/siwc/token-sharing-open-source/sign-in>
  - App OAuth uses `dynamic_agent_client` for first registration, a stable
    `ext_agent_host_id`, PKCE, state, nonce, loopback callback, and scopes
    including `chatgpt.tokens.use.direct`.
- <https://learn.chatgpt.com/docs/enterprise/access-tokens>
  - Codex access tokens are separate workspace credentials for trusted
    non-interactive workflows; scopes are separate from general API access.
- <https://openai.com/policies/terms-of-use/>
  - Do not share account credentials or make an account available to others.
  - Do not circumvent rate limits or protective measures.
- <https://openai.com/policies/services-agreement/>
  - Do not share account access credentials or individual login credentials
    between users; do not resell/lease access; do not circumvent usage limits.

## Claude Code / Anthropic

- <https://code.claude.com/docs/en/authentication>
  - Official login supports claude.ai Pro/Max/Ultra, Teams/Enterprise, Console,
    cloud providers, and gateway. The unmodified official client manages
    credentials.
  - Multiple accounts are separated with `CLAUDE_CONFIG_DIR`.
- <https://code.claude.com/docs/en/monitoring-usage>
  - Official OTel export supports metrics, logs/events, and optional traces.
  - `OTEL_LOG_USER_PROMPTS`, `OTEL_LOG_ASSISTANT_RESPONSES`,
    `OTEL_LOG_TOOL_DETAILS`, `OTEL_LOG_TOOL_CONTENT`, and
    `OTEL_LOG_RAW_API_BODIES` default to disabled; this implementation pins
    them off.
  - Custom `OTEL_RESOURCE_ATTRIBUTES` become metric labels and increase
    cardinality; this implementation does not use user identifiers as labels.
- <https://www.anthropic.com/legal/consumer-terms>
  - Do not share account login information or credentials; do not make an
    account available to others.
  - Outside API-key use or explicit permission, do not access the Services via
    automated/non-human means; do not bypass systems or protective measures.
  - Console/API use is governed by Commercial Terms, not the consumer terms.

## Consequence for this implementation

- No private CLI auth cache is read, copied, replayed, or shared.
- Codex device code and app OAuth are separate modes.
- Claude subscription inference remains in official Claude Code; no proxy,
  token extraction, impersonation, or TLS interception.
- API-key/enterprise routes are separate and explicitly authorized.
- Loki does not replay subscription tokens; current lifecycle/consent support is
  an owner task.
- Bifrost receives only normalized usage, including direct connections.
- Geode references are opaque and scoped per Desktop principal.
