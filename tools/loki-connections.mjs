#!/usr/bin/env node
/**
 * Loki unified inference connection manager.
 *
 * Desktop-scoped connections for API-key providers, official accounts, and
 * self-hosted UMIE/Yggdrasil endpoints. The manager stores only opaque handles
 * and environment variable *names*. It never reads a provider credential store,
 * writes a global harness config, or widens subscription entitlement.
 *
 * The model catalog is discovered from the provider/UMIE/Yggdrasil surface and
 * projected into per-Desktop managed-harness configs. Subscription harnesses
 * are catalog-only.
 */
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { canonicalJson } from "./provider-policy.mjs";
import {
  getConsentRequest,
  getStatus,
  loadProfile,
  requestConsent,
} from "./harness-account.mjs";
import { inferStore } from "./store-select.mjs";
import { validateEndpoint } from "./endpoint-trust.mjs";
import { requestJson } from "./endpoint-client.mjs";
import {
  CATALOG_SCHEMA,
  PROJECTION_SCHEMA,
  buildHarnessProjection,
  mergeCatalogs,
  normalizeAnthropicCatalog,
  normalizeOpenAiCatalog,
  normalizeUmieCatalog,
  normalizeYggdrasilCatalog,
} from "./inference-catalog.mjs";

export const CONNECTION_SCHEMA = "fpl.loki.inference-connection.v1";
export const TEST_SCHEMA = "fpl.loki.inference-test.v1";
export const USAGE_SCHEMA = "fpl.loki.inference.usage.v1";
export const RESULT_SCHEMA = "fpl.loki.inference.result.v1";

const HARNESSES = ["pi", "opencode", "codex", "claude-code", "theseus"];

const PROVIDER_PRESETS = {
  "opencode-go": {
    provider: "opencode-go",
    protocol: "openai-chat",
    base_url: "https://opencode.ai/inference/go/v1",
    kind: "external-api",
    allowed_hosts: ["opencode.ai"],
  },
  openrouter: {
    provider: "openrouter",
    protocol: "openai-chat",
    base_url: "https://openrouter.ai/api/v1",
    kind: "external-api",
    allowed_hosts: ["openrouter.ai"],
  },
  bifrost: {
    provider: "bifrost",
    protocol: "openai-chat",
    base_url: null,
    kind: "self-hosted",
    custom: true,
  },
  "openai-compatible": {
    provider: "openai-compatible",
    protocol: "openai-chat",
    base_url: null,
    kind: "external-api",
    custom: true,
  },
  "anthropic-compatible": {
    provider: "anthropic-compatible",
    protocol: "anthropic-messages",
    base_url: null,
    kind: "external-api",
    custom: true,
  },
  umie: {
    provider: "umie",
    protocol: "umie-systemone",
    base_url: null,
    kind: "self-hosted",
    custom: true,
  },
  yggdrasil: {
    provider: "yggdrasil",
    protocol: "yggdrasil-openai",
    base_url: null,
    kind: "self-hosted",
    custom: true,
  },
  custom: {
    provider: "custom",
    protocol: "openai-chat",
    base_url: null,
    kind: "self-hosted",
    custom: true,
  },
};

function fail(message, detail = {}) {
  const error = new Error(message);
  error.detail = detail;
  throw error;
}

function sha256(value) {
  return crypto.createHash("sha256").update(value).digest("hex");
}

function nowMs(value) {
  if (value === undefined || value === null) return Date.now();
  const parsed = typeof value === "number" ? value : Date.parse(value);
  if (!Number.isFinite(parsed)) fail("invalid now value", { value });
  return parsed;
}

function iso(ms) {
  return new Date(ms).toISOString();
}

function newId() {
  return `conn_${crypto.randomBytes(10).toString("hex")}`;
}

function connectionPath(id) {
  return `inference/connections/${id}.json`;
}

function catalogPath(id) {
  return `inference/catalog/${id}.json`;
}

function projectionPath(harness) {
  return `inference/projections/${harness}.json`;
}

function indexKey(desktopId) {
  return `inference/index-${desktopId}.json`;
}

function readIndex(store, desktopId) {
  return store.get(indexKey(desktopId)) || { schema: "fpl.loki.inference-index.v1", desktop_id: desktopId, ids: [] };
}

function writeIndex(store, desktopId, ids) {
  store.put(indexKey(desktopId), {
    schema: "fpl.loki.inference-index.v1",
    desktop_id: desktopId,
    ids: [...new Set(ids)],
    updated_at: new Date().toISOString(),
  });
}

function auditPath(atMs, id) {
  return `inference/audit/${iso(atMs).replace(/[:.]/g, "-")}-${id}.json`;
}

function writeAudit(store, action, payload, atMs) {
  store.put(auditPath(atMs, crypto.randomUUID()), {
    schema: "fpl.loki.inference-audit.v1",
    action,
    at: iso(atMs),
    ...payload,
  });
}

function normalizeBaseUrl(value) {
  if (!value) return null;
  const url = new URL(value);
  url.hash = "";
  url.username = "";
  url.password = "";
  return url.toString().replace(/\/$/, "");
}

function endpointFor(baseUrl, suffix) {
  const url = new URL(baseUrl);
  let pathname = url.pathname.replace(/\/$/, "");
  if (pathname.endsWith("/v1")) pathname = pathname.slice(0, -3);
  url.pathname = `${pathname}${suffix}`;
  return url.toString();
}

function modelsUrl(baseUrl) {
  return endpointFor(baseUrl, "/v1/models");
}

function healthUrl(baseUrl) {
  return endpointFor(baseUrl, "/health");
}

function umieCapabilitiesUrl(baseUrl) {
  return endpointFor(baseUrl, "/v1/umie/capabilities");
}

function nodeStatusUrl(baseUrl) {
  return endpointFor(baseUrl, "/node/status");
}

function keyEnv(connection) {
  return connection.auth?.env
    || `FPL_CONN_${String(connection.id).toUpperCase().replace(/[^A-Z0-9]/g, "_")}_KEY`;
}

function authHeaders(connection, secret) {
  if (connection.protocol === "anthropic-messages") {
    if (!secret) return { "anthropic-version": "2023-06-01" };
    return { "x-api-key": secret, "anthropic-version": "2023-06-01" };
  }
  return secret ? { authorization: `Bearer ${secret}` } : {};
}

function resolveSecret(connection, env) {
  if (connection.auth?.mode !== "api-key") return null;
  const name = keyEnv(connection);
  const value = env?.[name];
  if (!value || !String(value).trim()) fail("credential env is not available", { env: name });
  return String(value);
}

function connectionSummary(connection) {
  const copy = JSON.parse(JSON.stringify(connection));
  if (copy.auth) {
    copy.auth = {
      mode: copy.auth.mode,
      harness: copy.auth.harness || null,
      provider_mode: copy.auth.provider_mode || null,
      consent_request_id: copy.auth.consent_request_id || null,
      env: copy.auth.mode === "api-key" ? keyEnv(connection) : null,
      credential_handle: copy.auth.credential_handle || null,
      credential_handle_is_secret: false,
      provider_token_replayed: copy.auth.provider_token_replayed === true,
      value_in_manifest: false,
    };
  }
  return copy;
}

export async function addConnection({
  store,
  desktopId,
  input,
  now = Date.now(),
  resolver,
} = {}) {
  if (!store) fail("store is required");
  if (!desktopId) fail("--desktop-id is required");
  const at = nowMs(now);
  const preset = PROVIDER_PRESETS[input.provider];
  if (!preset) fail(`unknown provider preset: ${input.provider}`, { provider: input.provider });
  const protocol = input.protocol || preset.protocol;
  const kind = input.kind || preset.kind;
  const baseUrl = normalizeBaseUrl(input.baseUrl || preset.base_url);
  const authMode = input.authMode || (kind === "self-hosted" ? "none" : "api-key");

  let trust = null;
  if (authMode !== "official-account") {
    if (!baseUrl) fail("--base-url is required for this provider");
    trust = await validateEndpoint({
      url: baseUrl,
      kind,
      allowCustom: input.allowCustom === true || preset.custom === true,
      allowedHosts: preset.allowed_hosts || [],
      resolver,
    });
    if (!trust.allowed) fail("endpoint trust validation failed", { reasons: trust.reasons, trust });
  }

  let auth = { mode: authMode, value_in_manifest: false };
  let status = "active";
  if (authMode === "api-key") {
    const env = String(input.apiKeyEnv || "").trim();
    if (!/^[A-Z_][A-Z0-9_]*$/.test(env)) fail("--api-key-env must name an environment variable");
    auth = {
      mode: "api-key",
      env,
      credential_handle: `oph_${crypto.randomBytes(32).toString("base64url")}`,
      credential_handle_is_secret: false,
      value_in_manifest: false,
    };
  } else if (authMode === "official-account") {
    if (!input.harness || !input.mode) fail("official-account requires --harness and --mode");
    const profile = loadProfile({ store, harness: input.harness, desktopId });
    const consent = requestConsent({
      store,
      profile,
      desktopId,
      mode: input.mode,
      route: input.route || "official-cli",
      requestedScope: input.scope || "session",
      now: at,
    });
    if (consent.decision === "deny") {
      fail("official account consent was denied by policy", { entitlement: consent.entitlement });
    }
    auth = {
      mode: "official-account",
      harness: input.harness,
      provider_mode: input.mode,
      consent_request_id: consent.request_id,
      account_path: `harnesses/${input.harness}/account.json`,
      provider_token_replayed: false,
      value_in_manifest: false,
    };
    status = "consent-pending";
  } else if (authMode === "none") {
    auth = { mode: "none", credential_handle: null, value_in_manifest: false };
  } else {
    fail(`unknown auth mode: ${authMode}`, { authMode });
  }

  const connection = {
    schema: CONNECTION_SCHEMA,
    id: newId(),
    desktop_id: desktopId,
    name: String(input.name || `${input.provider}-${kind}`),
    provider: preset.provider,
    protocol,
    base_url: baseUrl,
    kind,
    auth,
    endpoint_trust: trust,
    declared_models: Array.isArray(input.models) ? input.models : [],
    declared_capabilities: Array.isArray(input.capabilities) ? input.capabilities : [],
    priority: Number.isFinite(Number(input.priority)) ? Number(input.priority) : 100,
    fallback_to: input.fallbackTo || null,
    status,
    catalog: null,
    created_at: iso(at),
    updated_at: iso(at),
    last_test: null,
  };
  store.put(connectionPath(connection.id), connection);
  const index = readIndex(store, desktopId);
  writeIndex(store, desktopId, [...index.ids, connection.id]);
  writeAudit(store, "connection-added", {
    connection_id: connection.id,
    provider: connection.provider,
    protocol: connection.protocol,
    kind: connection.kind,
    auth_mode: authMode,
    endpoint_trust: trust?.reasons || [],
    value_in_manifest: false,
  }, at);
  return connectionSummary(connection);
}

export function listConnections({ store, desktopId = null, includeRevoked = false } = {}) {
  if (!store || !desktopId) return [];
  const ids = readIndex(store, desktopId).ids;
  return ids
    .map((id) => store.get(connectionPath(id)))
    .filter(Boolean)
    .filter((connection) => connection.desktop_id === desktopId)
    .filter((connection) => includeRevoked || connection.status !== "revoked")
    .sort((a, b) => a.priority - b.priority || a.name.localeCompare(b.name))
    .map(connectionSummary);
}

export async function testConnection({
  store,
  connection,
  desktopId = null,
  env = process.env,
  now = Date.now(),
  resolver,
  fetchImpl = null,
} = {}) {
  if (!store) fail("store is required");
  if (!connection) fail("connection is required");
  if (connection.status === "revoked") fail("connection is revoked", { connection_id: connection.id });
  const at = nowMs(now);

  if (connection.auth?.mode === "official-account") {
    const status = getStatus({ store, harness: connection.auth.harness, desktopId: connection.desktop_id, now: at });
    const granted = status.status === "granted";
    const catalog = {
      schema: CATALOG_SCHEMA,
      connection_id: connection.id,
      source: "official-account",
      tested_at: iso(at),
      health: granted ? "consent-granted" : "consent-required",
      models: connection.declared_models.map((id) => ({
        schema: "fpl.loki.model.v1",
        id,
        connection_id: connection.id,
        provider: connection.provider,
        protocol: "official-cli",
        capabilities: connection.declared_capabilities,
        health: granted ? "healthy" : "unknown",
        context_tokens: null,
        max_output_tokens: null,
        hardware: null,
        placement: null,
        capacity: null,
      })),
      authorization_present: false,
      provider_token_replayed: false,
    };
    const updated = {
      ...connection,
      status: granted ? "active" : "consent-pending",
      catalog: { tested_at: iso(at), health: catalog.health, models: catalog.models.length, latency_ms: null },
      last_test: catalog,
      updated_at: iso(at),
    };
    store.put(connectionPath(connection.id), updated);
    store.put(catalogPath(connection.id), catalog);
    return {
      schema: TEST_SCHEMA,
      connection_id: connection.id,
      status: granted ? "consent-granted" : "consent-required",
      healthy: granted,
      catalog_summary: updated.catalog,
      authorization_present: false,
      provider_token_replayed: false,
      note: "official-account test checks local consent only; no provider credential is read or replayed",
      at: iso(at),
    };
  }

  const secret = resolveSecret(connection, env);
  const trust = await validateEndpoint({
    url: connection.base_url,
    kind: connection.kind,
    allowCustom: true,
    allowedHosts: connection.endpoint_trust?.known_host ? [connection.endpoint_trust.host] : [],
    resolver,
  });
  if (!trust.allowed) fail("endpoint trust validation failed", { reasons: trust.reasons });
  const headers = authHeaders(connection, secret);
  let catalog;
  let healthStatus = "unknown";
  let latency = null;

  if (connection.protocol === "umie-systemone") {
    const modelsResponse = await requestJson({ url: modelsUrl(connection.base_url), headers, trusted: trust, fetchImpl });
    const capsResponse = await requestJson({ url: umieCapabilitiesUrl(connection.base_url), headers, trusted: trust, fetchImpl });
    if (modelsResponse.status >= 400) fail("UMIE models discovery failed", { status: modelsResponse.status });
    healthStatus = capsResponse.status < 400 ? "healthy" : "unhealthy";
    latency = modelsResponse.latency_ms;
    catalog = {
      schema: CATALOG_SCHEMA,
      connection_id: connection.id,
      source: "umie-serve",
      tested_at: iso(at),
      health: healthStatus,
      models: normalizeUmieCatalog(modelsResponse.body, capsResponse.body, {
        connection_id: connection.id,
        desktop_id: connection.desktop_id,
        provider: connection.provider,
        protocol: connection.protocol,
        health: healthStatus,
      }),
      authorization_present: Boolean(secret),
    };
  } else if (connection.protocol === "yggdrasil-openai") {
    const statusResponse = await requestJson({ url: nodeStatusUrl(connection.base_url), headers, trusted: trust, fetchImpl });
    const modelsResponse = await requestJson({ url: modelsUrl(connection.base_url), headers, trusted: trust, fetchImpl });
    if (statusResponse.status >= 400 || modelsResponse.status >= 400) {
      fail("Yggdrasil discovery failed", { status: statusResponse.status, models_status: modelsResponse.status });
    }
    latency = modelsResponse.latency_ms;
    const models = normalizeYggdrasilCatalog(statusResponse.body, modelsResponse.body, {
      connection_id: connection.id,
      desktop_id: connection.desktop_id,
      provider: connection.provider,
      protocol: connection.protocol,
    });
    healthStatus = models.length > 0 && models.every((model) => model.health === "healthy") ? "healthy" : "degraded";
    catalog = {
      schema: CATALOG_SCHEMA,
      connection_id: connection.id,
      source: "yggdrasil",
      tested_at: iso(at),
      health: healthStatus,
      hardware: statusResponse.body?.hardware || null,
      node: statusResponse.body?.node || null,
      models,
      authorization_present: Boolean(secret),
    };
  } else {
    const modelsResponse = await requestJson({ url: modelsUrl(connection.base_url), headers, trusted: trust, fetchImpl });
    if (modelsResponse.status === 401 || modelsResponse.status === 403) {
      fail("endpoint rejected the credential", { status: modelsResponse.status });
    }
    if (modelsResponse.status >= 400) {
      const health = await requestJson({ url: healthUrl(connection.base_url), headers, trusted: trust, fetchImpl });
      if (health.status >= 400) fail("endpoint discovery failed", { status: modelsResponse.status, health_status: health.status });
      healthStatus = "healthy";
      catalog = {
        schema: CATALOG_SCHEMA,
        connection_id: connection.id,
        source: connection.provider,
        tested_at: iso(at),
        health: healthStatus,
        models: connection.declared_models.map((id) => ({
          schema: "fpl.loki.model.v1",
          id,
          connection_id: connection.id,
          provider: connection.provider,
          protocol: connection.protocol,
          capabilities: connection.declared_capabilities,
          health: "healthy",
          context_tokens: null,
          max_output_tokens: null,
          hardware: null,
          placement: null,
          capacity: null,
        })),
        authorization_present: Boolean(secret),
      };
    } else {
      healthStatus = "healthy";
      const normalized = connection.protocol === "anthropic-messages"
        ? normalizeAnthropicCatalog(modelsResponse.body, {
            connection_id: connection.id,
            desktop_id: connection.desktop_id,
            provider: connection.provider,
            protocol: connection.protocol,
            source: connection.provider,
            health: healthStatus,
          })
        : normalizeOpenAiCatalog(modelsResponse.body, {
            connection_id: connection.id,
            desktop_id: connection.desktop_id,
            provider: connection.provider,
            protocol: connection.protocol,
            source: connection.provider,
            health: healthStatus,
          });
      const models = normalized.length > 0
        ? normalized
        : connection.declared_models.map((id) => ({
            schema: "fpl.loki.model.v1",
            id,
            connection_id: connection.id,
            provider: connection.provider,
            protocol: connection.protocol,
            capabilities: connection.declared_capabilities,
            health: healthStatus,
            context_tokens: null,
            max_output_tokens: null,
            hardware: null,
            placement: null,
            capacity: null,
          }));
      catalog = {
        schema: CATALOG_SCHEMA,
        connection_id: connection.id,
        source: connection.provider,
        tested_at: iso(at),
        health: healthStatus,
        models,
        authorization_present: Boolean(secret),
      };
    }
    latency = modelsResponse.latency_ms;
  }

  const updated = {
    ...connection,
    status: "active",
    endpoint_trust: trust,
    catalog: {
      tested_at: catalog.tested_at,
      health: catalog.health,
      models: catalog.models.length,
      latency_ms: latency,
      source: catalog.source,
    },
    last_test: {
      schema: TEST_SCHEMA,
      status: catalog.health,
      at: catalog.tested_at,
      latency_ms: latency,
      models: catalog.models.length,
      authorization_present: Boolean(secret),
    },
    updated_at: iso(at),
  };
  store.put(connectionPath(connection.id), updated);
  store.put(catalogPath(connection.id), catalog);
  writeAudit(store, "connection-tested", {
    connection_id: connection.id,
    status: catalog.health,
    models: catalog.models.length,
    authorization_present: Boolean(secret),
    credential_value_logged: false,
    endpoint_trust: trust.reasons,
  }, at);
  return {
    schema: TEST_SCHEMA,
    connection_id: connection.id,
    status: catalog.health,
    healthy: catalog.health === "healthy",
    catalog_summary: updated.catalog,
    authorization_present: Boolean(secret),
    credential_value_logged: false,
    endpoint_trust: trust,
    at: iso(at),
  };
}

export async function updateConnection({
  store,
  connection,
  patch = {},
  now = Date.now(),
  resolver,
} = {}) {
  if (!store) fail("store is required");
  if (!connection) fail("connection is required");
  if (connection.status === "revoked") fail("cannot update a revoked connection");
  const at = nowMs(now);
  const next = { ...connection };
  if (patch.name) next.name = String(patch.name);
  if (patch.priority !== undefined) next.priority = Number(patch.priority);
  if (patch.fallbackTo !== undefined) next.fallback_to = patch.fallbackTo || null;
  if (patch.baseUrl) {
    next.base_url = normalizeBaseUrl(patch.baseUrl);
    next.endpoint_trust = await validateEndpoint({
      url: next.base_url,
      kind: next.kind,
      allowCustom: true,
      resolver,
    });
    if (!next.endpoint_trust.allowed) fail("updated endpoint trust validation failed", { reasons: next.endpoint_trust.reasons });
  }
  if (patch.apiKeyEnv) {
    if (next.auth?.mode !== "api-key") fail("connection does not use an API-key route");
    if (!/^[A-Z_][A-Z0-9_]*$/.test(patch.apiKeyEnv)) fail("--api-key-env must name an environment variable");
    next.auth = { ...next.auth, env: patch.apiKeyEnv };
  }
  if (patch.rotateCredential) {
    if (next.auth?.mode !== "api-key") fail("connection does not use an API-key route");
    next.auth = { ...next.auth, credential_handle: `oph_${crypto.randomBytes(32).toString("base64url")}` };
  }
  next.updated_at = iso(at);
  store.put(connectionPath(next.id), next);
  writeAudit(store, "connection-updated", {
    connection_id: next.id,
    fields: Object.keys(patch),
    credential_value_logged: false,
  }, at);
  return connectionSummary(next);
}

export function revokeConnection({ store, connection, reason = "user revoked", now = Date.now() } = {}) {
  if (!store) fail("store is required");
  if (!connection) fail("connection is required");
  const at = nowMs(now);
  const updated = {
    ...connection,
    status: "revoked",
    auth: connection.auth
      ? { ...connection.auth, credential_handle: null, value_in_manifest: false }
      : null,
    catalog: null,
    revoked_at: iso(at),
    revoke_reason: reason,
    updated_at: iso(at),
  };
  store.put(connectionPath(updated.id), updated);
  store.remove(catalogPath(updated.id));
  writeAudit(store, "connection-revoked", {
    connection_id: updated.id,
    reason,
    credential_removed: Boolean(connection.auth?.credential_handle),
    value_in_manifest: false,
  }, at);
  return {
    schema: "fpl.loki.inference-revoke.v1",
    connection_id: updated.id,
    status: "revoked",
    credential_removed: Boolean(connection.auth?.credential_handle),
    catalog_removed: true,
    user_work_untouched: true,
    at: iso(at),
  };
}

export async function refreshConnections({ store, connections, desktopId, env, now, resolver, fetchImpl }) {
  const results = [];
  for (const connection of connections) {
    if (connection.status === "revoked") continue;
    try {
      results.push(await testConnection({ store, connection, desktopId, env, now, resolver, fetchImpl }));
    } catch (error) {
      const at = nowMs(now);
      const failed = {
        ...connection,
        status: "error",
        last_test: { schema: TEST_SCHEMA, status: "error", error: error.message, at: iso(at), authorization_present: false },
        updated_at: iso(at),
      };
      store.put(connectionPath(connection.id), failed);
      results.push({
        schema: TEST_SCHEMA,
        connection_id: connection.id,
        status: "error",
        healthy: false,
        error: error.message,
        at: iso(at),
      });
    }
  }
  return { schema: "fpl.loki.inference-refresh.v1", refreshed_at: iso(nowMs(now)), results };
}

export function projectAll({
  store,
  desktopId,
  desktopRoot = null,
  now = Date.now(),
  connections = [],
} = {}) {
  if (!store) fail("store is required");
  const at = nowMs(now);
  const catalogs = connections
    .map((connection) => store.get(catalogPath(connection.id)))
    .filter(Boolean);
  const receipt = { schema: "fpl.loki.projection-batch.v1", desktop_id: desktopId, generated_at: iso(at), harnesses: {}, secret_refs: [] };
  for (const harness of HARNESSES) {
    let profile = null;
    try {
      profile = loadProfile({ store, harness, desktopId });
    } catch {
      profile = null;
    }
    const projection = buildHarnessProjection({
      harness,
      profile,
      connections,
      catalogs,
      now: iso(at),
    });
    store.put(projectionPath(harness), projection);
    if (desktopRoot) {
      const home = path.join(desktopRoot, "home", harness);
      fs.mkdirSync(home, { recursive: true, mode: 0o700 });
      fs.writeFileSync(path.join(home, "inference.projected.json"), `${JSON.stringify(projection, null, 2)}\n`, { mode: 0o600 });
      const config = projection.config;
      if (config?.models) {
        fs.writeFileSync(path.join(home, "models.projected.json"), `${JSON.stringify(config.models, null, 2)}\n`, { mode: 0o600 });
      }
      if (config?.opencode) {
        fs.writeFileSync(path.join(home, "opencode.projected.json"), `${JSON.stringify(config.opencode, null, 2)}\n`, { mode: 0o600 });
      }
    }
    receipt.harnesses[harness] = {
      mode: projection.mode,
      reason: projection.reason,
      models: projection.models.length,
      projectable: projection.mode === "config",
      subscription_widened: false,
      secret_refs: [...new Set(projection.secret_refs)],
    };
    receipt.secret_refs.push(...projection.secret_refs);
  }
  receipt.secret_refs = [...new Set(receipt.secret_refs)];
  writeAudit(store, "catalog-projected", { desktop_id: desktopId, harnesses: Object.keys(receipt.harnesses), secret_refs: receipt.secret_refs, values_logged: false }, at);
  return receipt;
}

function usageRecord({ connection, model, response, at, fallbackFrom = null, latencyMs = null }) {
  const usage = response?.usage || {};
  const input = Number(usage.prompt_tokens ?? usage.input_tokens ?? 0);
  const output = Number(usage.completion_tokens ?? usage.output_tokens ?? 0);
  return {
    schema: USAGE_SCHEMA,
    desktop_id: connection.desktop_id,
    connection_id: connection.id,
    provider: connection.provider,
    protocol: connection.protocol,
    model,
    route: "direct",
    input_tokens: Number.isFinite(input) ? input : 0,
    output_tokens: Number.isFinite(output) ? output : 0,
    cost_usd: Number(usage.cost_usd ?? usage.cost ?? 0) || 0,
    latency_ms: latencyMs,
    fallback_from: fallbackFrom,
    at: iso(at),
    content: "omitted",
  };
}

function responseText(connection, body) {
  if (connection.protocol === "anthropic-messages") {
    return (body?.content || []).filter((item) => item.type === "text").map((item) => item.text).join("");
  }
  if (connection.protocol === "umie-systemone") {
    return JSON.stringify(body?.answers || {});
  }
  return body?.choices?.[0]?.message?.content ?? "";
}

export async function infer({
  store,
  connection,
  model,
  prompt,
  env = process.env,
  now = Date.now(),
  resolver,
  fetchImpl = null,
  includeResponse = false,
  fallbackConnection = null,
} = {}) {
  if (!store) fail("store is required");
  if (!connection) fail("connection is required");
  if (connection.status === "revoked") fail("connection is revoked", { connection_id: connection.id });
  if (connection.auth?.mode === "official-account") {
    fail("official account inference is not replayed through the connection manager", { connection_id: connection.id });
  }
  const at = nowMs(now);
  const chain = [connection];
  if (fallbackConnection) chain.push(fallbackConnection);
  const attempts = [];
  let lastError = null;
  for (const candidate of chain) {
    try {
      const secret = resolveSecret(candidate, env);
      const trust = await validateEndpoint({
        url: candidate.base_url,
        kind: candidate.kind,
        allowCustom: true,
        resolver,
      });
      if (!trust.allowed) fail("endpoint trust validation failed", { reasons: trust.reasons });
      const headers = authHeaders(candidate, secret);
      let body;
      if (candidate.protocol === "anthropic-messages") {
        body = { model, max_tokens: 64, messages: [{ role: "user", content: prompt }] };
      } else if (candidate.protocol === "umie-systemone") {
        body = { model, state: { utterance: prompt }, questions: { fixture: { type: "choice", instructions: "Return the fixture answer.", criteria: { ok: "Fixture answer.", no: "Other." } } } };
      } else {
        body = { model, messages: [{ role: "user", content: prompt }], stream: false, max_tokens: 64 };
      }
      const pathSuffix = candidate.protocol === "anthropic-messages"
        ? "/v1/messages"
        : candidate.protocol === "umie-systemone"
          ? "/v1/systemone"
          : "/v1/chat/completions";
      const response = await requestJson({
        url: endpointFor(candidate.base_url, pathSuffix),
        method: "POST",
        headers,
        body,
        trusted: trust,
        fetchImpl,
      });
      attempts.push({ connection_id: candidate.id, status: response.status, latency_ms: response.latency_ms });
      if (response.status >= 400) {
        const retryable = response.status === 429 || response.status >= 500;
        lastError = new Error(`inference failed with HTTP ${response.status}`);
        lastError.retryable = retryable;
        if (!retryable) break;
        continue;
      }
      const text = responseText(candidate, response.body);
      const usage = usageRecord({ connection: candidate, model, response: response.body, at, fallbackFrom: candidate.id === connection.id ? null : connection.id, latencyMs: response.latency_ms });
      usage.ingest_id = sha256(canonicalJson({
        desktop_id: usage.desktop_id,
        connection_id: usage.connection_id,
        model: usage.model,
        input_tokens: usage.input_tokens,
        output_tokens: usage.output_tokens,
        at: usage.at,
      }));
      const target = `bifrost/usage/${usage.desktop_id}/${usage.ingest_id}.json`;
      if (!store.get(target)) {
        store.put(target, { schema: "fpl.loki.inference.usage-envelope@1", usage, content: "omitted" });
      }
      writeAudit(store, "inference-completed", {
        connection_id: candidate.id,
        model,
        fallback_used: candidate.id !== connection.id,
        usage_ingest_id: usage.ingest_id,
        content_logged: false,
      }, at);
      return {
        schema: RESULT_SCHEMA,
        connection_id: candidate.id,
        model,
        status: "ok",
        response_sha256: sha256(text),
        response_chars: text.length,
        ...(includeResponse ? { response_text: text } : {}),
        usage,
        attempts,
        fallback_used: candidate.id !== connection.id,
        content: "omitted",
        at: iso(at),
      };
    } catch (error) {
      attempts.push({ connection_id: candidate.id, status: "error", error: error.message, retryable: error.retryable !== false });
      lastError = error;
    }
  }
  writeAudit(store, "inference-failed", { connection_id: connection.id, model, attempts, error: lastError?.message || "unknown" }, at);
  fail(`inference failed: ${lastError?.message || "unknown"}`, { attempts });
}

function take(args, flag, fallback = null) {
  const index = args.indexOf(flag);
  if (index < 0) return fallback;
  if (index + 1 >= args.length) fail(`${flag} needs a value`);
  const value = args[index + 1];
  args.splice(index, 2);
  return value;
}

function flag(args, name) {
  const index = args.indexOf(name);
  if (index < 0) return false;
  args.splice(index, 1);
  return true;
}

function loadConnection(store, id) {
  const connection = store.get(connectionPath(id));
  if (!connection) fail(`connection not found: ${id}`);
  return connection;
}

function knownConnections(store, desktopId, extraIds = []) {
  const ids = extraIds.length ? [...new Set(extraIds)] : readIndex(store, desktopId).ids;
  return ids.map((id) => store.get(connectionPath(id))).filter(Boolean)
    .filter((connection) => !desktopId || connection.desktop_id === desktopId);
}

export async function main(argv = process.argv.slice(2)) {
  const command = argv.shift();
  const allowed = ["add", "test", "list", "update", "revoke", "refresh", "project", "infer"];
  if (!allowed.includes(command)) fail(`usage: loki-connections.mjs ${allowed.join("|")} [options]`, { command });
  const desktopId = take(argv, "--desktop-id", "unknown");
  const desktopRoot = take(argv, "--desktop-root");
  const root = take(argv, "--root", desktopRoot ? path.join(desktopRoot, "vfs") : null);
  const vfs = take(argv, "--vfs", undefined);
  const cas = take(argv, "--cas", null);
  const store = inferStore({ vfs, root, cas });
  const now = take(argv, "--now", Date.now());

  if (command === "add") {
    const input = {
      name: take(argv, "--name"),
      provider: take(argv, "--provider", "custom"),
      protocol: take(argv, "--protocol"),
      baseUrl: take(argv, "--base-url"),
      kind: take(argv, "--kind"),
      authMode: take(argv, "--auth"),
      apiKeyEnv: take(argv, "--api-key-env"),
      harness: take(argv, "--harness"),
      mode: take(argv, "--mode"),
      route: take(argv, "--route"),
      scope: take(argv, "--scope"),
      models: argv.filter((value, index) => argv[index - 1] === "--model"),
      capabilities: argv.filter((value, index) => argv[index - 1] === "--capability"),
      priority: Number(take(argv, "--priority", "100")),
      fallbackTo: take(argv, "--fallback"),
      allowCustom: flag(argv, "--allow-custom-endpoint"),
    };
    const result = await addConnection({ store, desktopId, input, now });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return 0;
  }

  const connectionId = take(argv, "--connection");
  const connection = connectionId ? loadConnection(store, connectionId) : null;

  if (command === "test") {
    const result = await testConnection({
      store,
      connection,
      desktopId,
      env: process.env,
      now,
    });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return result.healthy ? 0 : 3;
  }

  if (command === "list") {
    const ids = argv.filter((value, index) => argv[index - 1] === "--id");
    const connections = knownConnections(store, desktopId, ids);
    const result = connections
      .filter((item) => flag(argv, "--include-revoked") || item.status !== "revoked")
      .sort((a, b) => a.priority - b.priority || a.name.localeCompare(b.name))
      .map(connectionSummary);
    process.stdout.write(`${JSON.stringify({ schema: "fpl.loki.inference-connections.v1", desktop_id: desktopId, connections: result }, null, 2)}\n`);
    return 0;
  }

  if (command === "update") {
    const priorityValue = take(argv, "--priority");
    const patch = {
      name: take(argv, "--name"),
      priority: priorityValue === null ? undefined : Number(priorityValue),
      fallbackTo: take(argv, "--fallback"),
      baseUrl: take(argv, "--base-url"),
      apiKeyEnv: take(argv, "--api-key-env"),
      rotateCredential: flag(argv, "--rotate-credential"),
    };
    const result = await updateConnection({ store, connection, patch, now });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return 0;
  }

  if (command === "revoke") {
    const result = revokeConnection({ store, connection, reason: take(argv, "--reason", "user revoked"), now });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return 0;
  }

  if (command === "refresh") {
    const ids = argv.filter((value, index) => argv[index - 1] === "--id");
    const connections = knownConnections(store, desktopId, ids);
    const result = await refreshConnections({ store, connections, desktopId, env: process.env, now });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return 0;
  }

  if (command === "project") {
    const ids = argv.filter((value, index) => argv[index - 1] === "--id");
    const connections = knownConnections(store, desktopId, ids);
    const result = projectAll({ store, desktopId, desktopRoot, connections, now });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return 0;
  }

  if (command === "infer") {
    const ids = argv.filter((value, index) => argv[index - 1] === "--id");
    const connections = knownConnections(store, desktopId, ids);
    const primary = connection || connections[0];
    if (!primary) fail("--connection or --id is required");
    const fallbackId = take(argv, "--fallback-connection");
    const fallbackConnection = fallbackId ? loadConnection(store, fallbackId) : null;
    const result = await infer({
      store,
      connection: primary,
      fallbackConnection,
      model: take(argv, "--model", primary.declared_models[0]),
      prompt: take(argv, "--prompt", "Reply with MOCK_OK only."),
      env: process.env,
      now,
      includeResponse: flag(argv, "--include-response"),
    });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return 0;
  }

  fail("unreachable");
}

if (import.meta.url === `file://${process.argv[1]}`) {
  try {
    process.exitCode = await main();
  } catch (error) {
    process.stderr.write(`${JSON.stringify({ error: error.message, detail: error.detail || null }, null, 2)}\n`);
    process.exitCode = 1;
  }
}
