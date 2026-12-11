#!/usr/bin/env node
/**
 * Provider entitlement policy for managed harnesses.
 *
 * The harness profile is the registry of record. This module adds only the
 * provider-level rules that cannot be expressed by a per-harness profile:
 *
 *   - subscription inference stays on the unmodified official client
 *   - a private CLI token is never read, copied, replayed, or proxied
 *   - app OAuth is a separate integration with explicit scopes
 *   - API key / enterprise routes have separate authorization and billing
 *   - no cross-Desktop, cross-user pooling, quota evasion, TLS interception
 *
 * It is deliberately fail-closed: an unknown provider, mode, route, or token
 * material yields a deny decision rather than an optimistic allow.
 */

export const POLICY_SCHEMA = "fpl.provider.entitlement.v1";
export const POLICY_VERSION = 1;

/** Provider policy is not the harness registry; profiles supply harness facts. */
const PROVIDERS = new Map([
  [
    "anthropic",
    {
      harnesses: ["claude-code"],
      subscription_modes: ["official-login", "console-oauth"],
      api_modes: ["api-key"],
      official_inference: "official-claude-code",
      usage_source: "official-claude-code-otel",
    },
  ],
  [
    "openai",
    {
      harnesses: ["codex"],
      subscription_modes: ["device-code", "siwc-app-oauth"],
      api_modes: ["api-key", "enterprise-access-token"],
      official_inference: "official-codex-cli-or-app-server",
      usage_source: "official-codex-app-server-or-cli",
    },
  ],
  [
    "opencode-go",
    {
      harnesses: ["pi"],
      subscription_modes: ["pi-fleetd-session"],
      api_modes: [],
      official_inference: "pi-fleetd-session",
      usage_source: "pi-fleet-transcript",
    },
  ],
  [
    "opencode",
    {
      harnesses: ["opencode"],
      subscription_modes: ["opencode-login", "opencode-go"],
      api_modes: ["api-key"],
      host_modes: ["bifrost-openai-compatible"],
      official_inference: "official-opencode-acp",
      usage_source: "official-opencode-acp",
    },
  ],
  [
    "theseus",
    {
      harnesses: ["theseus"],
      subscription_modes: ["theseus-session"],
      api_modes: [],
      official_inference: "native-theseus",
      usage_source: "canonical-theseus-records",
    },
  ],
]);

const SUBSCRIPTION_ROUTES = new Set(["official-cli", "official", "app-oauth", "fleet-session", "opencode-go"]);
const API_ROUTES = new Set(["api-key", "enterprise-access-token", "direct", "bifrost", "loki"]);
const USAGE_ROUTES = new Set([
  "direct",
  "bifrost",
  "official-cli",
  "official",
  "app-oauth",
  "api-key",
  "enterprise-access-token",
  "fleet-session",
  "opencode-go",
  "loki",
]);

function add(reasons, code) {
  if (!reasons.includes(code)) reasons.push(code);
}

function subscriptionMode(providerPolicy, mode) {
  return providerPolicy.subscription_modes.includes(mode);
}

function apiMode(providerPolicy, mode) {
  return providerPolicy.api_modes.includes(mode);
}

function hostMode(providerPolicy, mode) {
  return (providerPolicy.host_modes || []).includes(mode);
}

function tokenKind(tokenMaterial) {
  const text = String(tokenMaterial || "").toLowerCase();
  if (/owned by official|official .* owned|official .*-owned|official .* managed|never read, copied/.test(text)) {
    return "official-cli-owned";
  }
  if (/host-mediated|workspace access token|trusted non-interactive/.test(text)) return "host-mediated";
  if (/app-owned/.test(text)) return "app-owned-oauth";
  if (/fleet-owned|fleet owned|records-owned/.test(text)) return "fleet-owned";
  return "unknown";
}

export function canonicalJson(value) {
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  return `{${Object.keys(value)
    .sort()
    .map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`)
    .join(",")}}`;
}

export function evaluateEntitlement(profile, options = {}) {
  const reasons = [];
  const provider = String(profile?.provider || "");
  const harness = String(profile?.harness || "");
  const desktopId = options.desktop_id || profile?.desktop_id || "unknown";
  const providerPolicy = PROVIDERS.get(provider);
  if (!providerPolicy) add(reasons, "unknown_provider");
  if (providerPolicy && !providerPolicy.harnesses.includes(harness)) add(reasons, "unknown_harness");

  const modeName = options.mode || profile?.auth?.default;
  const mode = profile?.auth?.modes?.[modeName];
  if (!modeName) add(reasons, "unknown_mode");
  if (modeName && !mode) add(reasons, "unknown_mode");
  if (mode && mode.supported !== true) add(reasons, "unsupported_mode");

  const isSubscription = Boolean(modeName && providerPolicy && subscriptionMode(providerPolicy, modeName));
  const isApi = Boolean(modeName && providerPolicy && apiMode(providerPolicy, modeName));
  const isHost = Boolean(modeName && providerPolicy && hostMode(providerPolicy, modeName));
  const defaultRoute = isSubscription
    ? (modeName === "opencode-go" ? "opencode-go" : "official-cli")
    : isApi
      ? "api-key"
      : isHost
        ? "bifrost"
        : "official-cli";
  const route = options.route || defaultRoute;
  if (!USAGE_ROUTES.has(route)) add(reasons, "unknown_route");

  const requested = options.requested || {};
  if (requested.cross_desktop) add(reasons, "cross_desktop_denied");
  if (requested.cross_user_pooling || requested.shared_account_pooling) add(reasons, "cross_user_pooling_denied");
  if (requested.quota_bypass || requested.quota_evasion) add(reasons, "quota_evasion_denied");
  if (requested.token_extraction || requested.export_token) add(reasons, "token_extraction_denied");
  if (requested.intercept_tls) add(reasons, "tls_interception_denied");
  if (requested.proxy && isSubscription) add(reasons, "unsupported_proxy_denied");
  if (requested.general_api && isSubscription) add(reasons, "subscription_general_api_denied");

  if (mode && isSubscription) {
    if (route === "loki") {
      add(reasons, "private_cli_token_replay");
      add(reasons, "subscription_proxy_denied");
    } else if (route === "bifrost") {
      add(reasons, "subscription_proxy_denied");
    } else if (route === "general-api" || route === "api-key") {
      add(reasons, "subscription_general_api_denied");
    } else if (route === "direct" || !SUBSCRIPTION_ROUTES.has(route)) {
      add(reasons, "official_inference_required");
    }
    if (String(profile?.inference?.subscription || "").toLowerCase().includes("proxy")
      && !String(profile?.inference?.subscription || "").toLowerCase().includes("no ")) {
      add(reasons, "profile_allows_subscription_proxy");
    }
  }

  if (mode && isApi) {
    if (!API_ROUTES.has(route)) add(reasons, "route_mismatch");
    if (mode.separate_billing !== true) add(reasons, "separate_billing_required");
    if (String(profile?.inference?.subscription || "").toLowerCase().includes("only")
      && route === "official-cli") {
      add(reasons, "api_key_not_subscription");
    }
  }

  const kind = tokenKind(mode?.token_material);

  if (mode && isHost) {
    if (!["bifrost", "direct"].includes(route)) add(reasons, "route_mismatch");
    if (kind !== "host-mediated") add(reasons, "host_handle_required");
  }

  if (modeName === "siwc-app-oauth") {
    if (mode.separate_integration !== true) add(reasons, "separate_integration_required");
    if (!Array.isArray(mode.scopes) || mode.scopes.length === 0) add(reasons, "explicit_scopes_required");
    if (route === "official-cli" || route === "official") add(reasons, "app_oauth_not_cli");
  }

  if (mode && !isSubscription && !isApi && !isHost && modeName !== "siwc-app-oauth") {
    add(reasons, "unknown_auth_class");
  }

  if (kind === "unknown") add(reasons, "credential_material_unknown");
  if (kind === "official-cli-owned" && requested.export_token) add(reasons, "token_extraction_denied");

  if (profile?.desktop_scope?.cross_desktop === "deny" && requested.cross_desktop) {
    add(reasons, "cross_desktop_denied");
  }
  if (profile?.desktop_scope?.cross_user_pooling === "deny" && requested.cross_user_pooling) {
    add(reasons, "cross_user_pooling_denied");
  }

  const allowed = reasons.length === 0;
  return {
    schema: POLICY_SCHEMA,
    version: POLICY_VERSION,
    provider,
    harness,
    desktop_id: desktopId,
    mode: modeName || null,
    route,
    decision: allowed ? "allow" : "deny",
    allowed,
    reasons,
    credential: {
      kind,
      exportable: false,
      replayable: false,
      handle: kind === "official-cli-owned" ? "local-correlation-only" : "opaque-host-handle",
      token_material: mode?.token_material || null,
    },
    restrictions: {
      cross_desktop: false,
      cross_user_pooling: false,
      quota_evasion: false,
      token_extraction: false,
      tls_interception: false,
      unsupported_proxy: false,
      subscription_proxy: false,
      general_api_from_subscription: false,
    },
    inference: {
      subscription: profile?.inference?.subscription || null,
      route,
      allowed: allowed && (isSubscription || isApi || isHost || modeName === "siwc-app-oauth"),
    },
    usage: {
      allowed: allowed,
      normalized_only: true,
      direct_connection: true,
      route,
      source: providerPolicy?.usage_source || null,
    },
    consent: {
      required: true,
      texts: Array.isArray(mode?.consent) ? mode.consent : [],
      separate: mode?.separate_billing === true || mode?.separate_integration === true,
    },
    evidence: {
      official_harness: providerPolicy?.official_inference || null,
      profile_schema: profile?.schema || null,
      mode_status: mode?.status || null,
    },
  };
}

/**
 * Usage ingestion is allowed even when the harness connects directly, but only
 * for a normalized, content-free record on a route that does not substitute a
 * private CLI token for an API route.
 */
export function evaluateUsage(record, profile) {
  const reasons = [];
  if (record?.schema !== "fpl.provider.usage.v1") add(reasons, "usage_schema_invalid");
  if (record?.content !== "omitted") add(reasons, "usage_content_present");
  if (!record?.desktop_id) add(reasons, "usage_desktop_missing");
  if (!record?.provider || !record?.harness) add(reasons, "usage_identity_missing");
  if (!USAGE_ROUTES.has(record?.route)) add(reasons, "usage_unknown_route");
  if (String(record?.desktop_id).length > 64) add(reasons, "usage_label_too_long");
  for (const label of [record?.provider, record?.harness, record?.model, record?.route]) {
    if (String(label ?? "").length > 64) add(reasons, "usage_label_too_long");
  }

  const modeName = record?.auth_mode || profile?.auth?.default;
  const providerPolicy = PROVIDERS.get(record?.provider);
  if (!providerPolicy) add(reasons, "unknown_provider");
  if (providerPolicy && !providerPolicy.harnesses.includes(record?.harness)) add(reasons, "unknown_harness");
  if (modeName && !profile?.auth?.modes?.[modeName]) add(reasons, "unknown_mode");
  const isSubscription = Boolean(modeName && providerPolicy && subscriptionMode(providerPolicy, modeName));
  if (record?.route === "loki" && isSubscription) add(reasons, "private_cli_token_replay");
  if (record?.route === "general-api" && isSubscription) add(reasons, "subscription_general_api_denied");
  if (record?.route === "bifrost" && isSubscription) {
    add(reasons, "subscription_proxy_denied");
  }

  for (const direction of ["input", "output", "cache_read", "cache_creation"]) {
    const value = Number(record?.tokens?.[direction] ?? 0);
    if (!Number.isFinite(value) || value < 0 || value > 1e12) add(reasons, "usage_token_invalid");
  }
  const cost = Number(record?.cost_usd ?? 0);
  if (!Number.isFinite(cost) || cost < 0 || cost > 1e9) add(reasons, "usage_cost_invalid");

  return {
    schema: "fpl.provider.usage.policy@1",
    decision: reasons.length === 0 ? "allow" : "deny",
    allowed: reasons.length === 0,
    reasons,
    provider: record?.provider || null,
    harness: record?.harness || null,
    desktop_id: record?.desktop_id || null,
    route: record?.route || null,
    direct_connection: record?.route === "direct",
  };
}

export function profilesByHarness(profiles) {
  const out = new Map();
  for (const profile of profiles) out.set(profile.harness, profile);
  return out;
}
