#!/usr/bin/env node
/**
 * Normalize provider, UMIE, and Yggdrasil discovery responses into one model
 * catalog and project only compatible models into managed harness configs.
 *
 * Metadata is conservatively derived. Unknown context/capacity/hardware stays
 * null rather than being invented. Subscription profiles are never widened:
 * projection for Codex/Claude/Theseus is catalog-only unless the connection is
 * an explicitly authorized non-subscription route.
 */

export const CATALOG_SCHEMA = "fpl.loki.catalog.v1";
export const MODEL_SCHEMA = "fpl.loki.model.v1";
export const PROJECTION_SCHEMA = "fpl.loki.harness-projection.v1";

function fail(message, detail = {}) {
  const error = new Error(message);
  error.detail = detail;
  throw error;
}

function num(value) {
  return Number.isFinite(Number(value)) ? Number(value) : null;
}

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function unique(values) {
  return [...new Set(values.filter(Boolean))];
}

const CAPABILITY_ALIASES = new Map([
  ["chat-completions", "chat"],
  ["chat_completions", "chat"],
  ["chat.completions", "chat"],
  ["chat-completion", "chat"],
]);

function normalizeCapabilityList(values) {
  return unique(asArray(values)
    .filter((item) => typeof item === "string")
    .map((item) => CAPABILITY_ALIASES.get(item.toLowerCase()) || item));
}

function capabilitiesFrom(value, protocol) {
  // Bifrost/OpenRouter advertise wire capabilities (`chat-completions`) while
  // harness compatibility is expressed as `chat`. Normalize the wire alias here
  // while preserving non-chat capabilities such as `decision`.
  const explicit = normalizeCapabilityList(value?.capabilities);
  if (explicit.length) return explicit;
  const kind = String(value?.kind || "").toLowerCase();
  if (kind === "decision" || kind === "systemone") return ["decision"];
  if (protocol === "umie-systemone") return ["decision"];
  if (protocol === "anthropic-messages") return ["chat"];
  if (protocol === "openai-chat" || protocol === "openai-responses" || protocol === "yggdrasil-openai") return ["chat"];
  return [];
}

function contextFrom(value) {
  return num(
    value?.context_length
      ?? value?.context_window
      ?? value?.context_tokens
      ?? value?.limit?.context
      ?? value?.served_model?.context_length
      ?? value?.served_model?.context_tokens,
  );
}

function maxOutputFrom(value) {
  return num(
    value?.max_output_tokens
      ?? value?.max_completion_tokens
      ?? value?.limit?.output
      ?? value?.served_model?.max_output_tokens,
  );
}

export function normalizeModel(value, context = {}) {
  if (!value || typeof value !== "object") return null;
  const id = value.id || value.model || value.name;
  if (!id) return null;
  const protocol = context.protocol || "openai-chat";
  const served = value.served_model || value.serving || {};
  return {
    schema: MODEL_SCHEMA,
    id: String(id),
    object: value.object || "model",
    connection_id: context.connection_id || null,
    desktop_id: context.desktop_id || null,
    provider: context.provider || null,
    protocol,
    source: context.source || null,
    owned_by: value.owned_by || served.owned_by || null,
    health: context.health || "unknown",
    context_tokens: contextFrom(value),
    max_output_tokens: maxOutputFrom(value),
    capabilities: capabilitiesFrom(value, protocol),
    hardware: context.hardware || null,
    placement: context.placement || null,
    capacity: context.capacity || null,
    family: served.family || value.family || null,
    base_model: served.base_model || value.base_model || null,
    deployment_state: served.deployment_state || value.deployment_state || null,
    upstream_id: served.upstream_id || value.upstream_id || null,
    raw_source: context.source || null,
  };
}

export function normalizeOpenAiCatalog(payload, context = {}) {
  const data = asArray(payload?.data ?? payload?.models ?? payload);
  return data.map((value) => normalizeModel(value, context)).filter(Boolean);
}

export function normalizeAnthropicCatalog(payload, context = {}) {
  return normalizeOpenAiCatalog(payload, { ...context, protocol: context.protocol || "anthropic-messages" });
}

export function normalizeUmieCatalog(modelsPayload, capabilitiesPayload, context = {}) {
  const caps = capabilitiesPayload || {};
  const models = asArray(modelsPayload?.data ?? modelsPayload?.models ?? caps.models);
  const modelIds = models.length ? models : asArray(caps.models).map((id) => ({ id }));
  const capabilities = unique([...asArray(caps.input_kinds), ...asArray(caps.output_kinds)]);
  return modelIds.map((value, index) => normalizeModel(
    typeof value === "string" ? { id: value } : value,
    {
      ...context,
      protocol: "umie-systemone",
      source: context.source || "umie-serve",
      health: context.health || (capabilitiesPayload ? "healthy" : "unknown"),
      capacity: {
        active_requests: null,
        supports_streaming: caps.supports_streaming === true,
        supports_sessions: caps.supports_sessions === true,
        supports_batch: caps.supports_batch === true,
        advertised_input: asArray(caps.input_kinds),
        advertised_output: asArray(caps.output_kinds),
      },
      placement: {
        runtime_id: caps.runtime_id || "umie-serve",
        model_index: index,
      },
    },
  )).filter(Boolean).map((model) => ({
    ...model,
    capabilities: unique([...model.capabilities, ...normalizeCapabilityList(capabilities.filter((item) => item === "text" ? "chat" : item))]),
  }));
}

function yggHardware(status) {
  const hardware = status?.hardware || {};
  const accelerators = asArray(hardware.accelerators).map((accelerator) => ({
    name: accelerator.name || null,
    vendor: accelerator.vendor || null,
    memory_bytes: num(accelerator.memory_bytes),
    memory_kind: accelerator.memory_kind || null,
    utilization_pct: num(accelerator.utilization_pct),
  }));
  return {
    node: status?.node?.name || null,
    os: hardware.os || null,
    arch: hardware.arch || null,
    accelerators,
  };
}

export function normalizeYggdrasilCatalog(status, modelsPayload, context = {}) {
  const hardware = yggHardware(status);
  const runtimes = asArray(status?.runtimes);
  const runtimeByName = new Map(runtimes.map((runtime) => [runtime.name, runtime]));
  const data = asArray(modelsPayload?.data ?? modelsPayload);
  return data.map((value) => {
    const ygg = value.yggdrasil || {};
    const runtime = runtimeByName.get(ygg.runtime) || {};
    const served = ygg.served_model || {};
    return normalizeModel(value, {
      ...context,
      protocol: context.protocol || "yggdrasil-openai",
      source: "yggdrasil",
      health: ygg.up === true && runtime.up === true ? "healthy" : "unhealthy",
      capabilitySource: served.kind,
      hardware: {
        ...hardware,
        placement_node: status?.node?.name || null,
      },
      placement: {
        node: status?.node?.name || null,
        runtime: ygg.runtime || null,
        runtime_kind: runtime.kind || null,
        desired: ygg.desired || runtime.desired || null,
        served_model: served,
        base_url: runtime.base_url || null,
      },
      capacity: {
        active_requests: num(runtime.active_requests),
        kv_cache_capacity_tokens: num(runtime.cache?.kv_cache_capacity_tokens),
        kv_cache_usage_ratio: num(runtime.cache?.kv_cache_usage_ratio),
        cached_sessions: num(runtime.cache?.cached_sessions),
        observed_latency_ms: num(runtime.observed_latency_ms),
      },
    });
  }).filter(Boolean).map((model) => {
    const kind = String(model.placement?.served_model?.kind || "").toLowerCase();
    const capabilities = kind === "decision"
      ? ["decision"]
      : kind && kind !== "chat"
        ? unique([kind, ...model.capabilities])
        : model.capabilities;
    return { ...model, capabilities };
  });
}

export function mergeCatalogs(catalogs) {
  const by = new Map();
  for (const catalog of catalogs) {
    for (const model of asArray(catalog.models)) {
      const key = `${model.connection_id || "none"}/${model.id}`;
      by.set(key, model);
    }
  }
  return [...by.values()];
}

const HARNESS_PROTOCOLS = {
  pi: ["openai-chat", "openai-responses"],
  opencode: ["openai-chat", "openai-responses"],
  codex: ["openai-responses"],
  "claude-code": ["anthropic-messages"],
  theseus: ["umie-systemone", "yggdrasil-openai"],
};

const METADATA_ONLY = new Set(["claude-code", "theseus"]);

export function modelsForHarness(catalog, harness, profile = null) {
  const protocols = HARNESS_PROTOCOLS[harness] || [];
  const compatible = mergeCatalogs([catalog]).filter((model) => {
    if (!protocols.includes(model.protocol)) return false;
    if (harness === "theseus") return model.capabilities.includes("decision");
    return model.capabilities.includes("chat");
  });
  const officialOnly = Boolean(profile?.auth?.default && String(profile.auth.default).includes("official"));
  const projectable = !METADATA_ONLY.has(harness);
  return {
    schema: PROJECTION_SCHEMA,
    harness,
    projectable,
    mode: projectable ? "config" : "catalog-only",
    reason: projectable
      ? "compatible non-subscription harness"
      : officialOnly
        ? "subscription harness is catalog-only; no entitlement widening"
        : "harness is catalog-only in this lane",
    models: compatible,
  };
}

function providerKey(connection) {
  return String(connection.provider || "custom").replace(/[^A-Za-z0-9_]/g, "_");
}

function keyEnv(connection) {
  return connection.auth?.env || `FPL_CONN_${String(connection.id).toUpperCase().replace(/[^A-Z0-9]/g, "_")}_KEY`;
}

export function buildHarnessProjection({
  harness,
  profile,
  connections,
  catalogs,
  now = new Date().toISOString(),
} = {}) {
  const catalog = { schema: CATALOG_SCHEMA, models: mergeCatalogs(catalogs) };
  const selection = modelsForHarness(catalog, harness, profile);
  const activeConnections = connections.filter((connection) => connection.status === "active");
  const eligibleConnections = activeConnections.filter((connection) => {
    if (harness !== "codex") return true;
    // Codex's official adapter speaks Responses. Only an explicitly authorized
    // API-key/Bifrost connection is eligible; official subscription sessions are
    // catalog-only and must never be widened into a provider config.
    return connection.protocol === "openai-responses" && connection.auth?.mode === "api-key";
  });
  const providers = {};
  const projectedModels = [];

  for (const connection of eligibleConnections) {
    const models = selection.models.filter((model) => model.connection_id === connection.id);
    if (models.length === 0) continue;
    const envName = connection.auth?.mode === "api-key" ? keyEnv(connection) : null;
    const baseUrl = connection.base_url;
    const api = connection.protocol === "anthropic-messages" ? "anthropic-messages" : "openai-completions";
    providers[providerKey(connection)] = {
      baseUrl,
      api,
      ...(envName ? { apiKey: `$${envName}` } : { apiKey: "none" }),
      models: models.map((model) => ({
        id: model.id,
        ...(model.context_tokens ? { contextWindow: model.context_tokens } : {}),
        ...(model.max_output_tokens ? { maxTokens: model.max_output_tokens } : {}),
        input: ["text"],
        capabilities: model.capabilities,
        connection_id: connection.id,
        placement: model.placement,
      })),
    };
    projectedModels.push(...models);
  }

  const projectable = selection.projectable && projectedModels.length > 0;
  const config = projectable
    ? {
        models: {
          $schema: "https://pi.dev/schemas/models.schema.json",
          providers,
        },
        opencode: {
          $schema: "https://opencode.ai/config.json",
          provider: Object.fromEntries(
            Object.entries(providers).map(([name, provider]) => [
              name,
              {
                npm: "@ai-sdk/openai-compatible",
                name,
                options: {
                  baseURL: provider.baseUrl,
                  apiKey: provider.apiKey.startsWith("$")
                    ? `{env:${provider.apiKey.slice(1)}}`
                    : provider.apiKey,
                },
                models: Object.fromEntries(
                  provider.models.map((model) => [
                    model.id,
                    {
                      name: model.id,
                      ...(model.contextWindow ? { limit: { context: model.contextWindow, output: model.maxTokens || 512 } } : {}),
                    },
                  ]),
                ),
              },
            ]),
          ),
        },
      }
    : null;

  return {
    schema: PROJECTION_SCHEMA,
    desktop_id: connections[0]?.desktop_id || null,
    harness,
    generated_at: now,
    mode: projectable ? "config" : "catalog-only",
    reason: projectable
      ? selection.reason
      : harness === "codex" && selection.models.length === 0
        ? "catalog-only: no authorized Responses-capable Codex connection"
        : selection.reason,
    models: projectedModels,
    connections: eligibleConnections
      .filter((connection) => projectedModels.some((model) => model.connection_id === connection.id))
      .map((connection) => ({
        id: connection.id,
        provider: connection.provider,
        protocol: connection.protocol,
        base_url: connection.base_url,
        credential: connection.auth?.mode === "api-key"
          ? { kind: "env", env: keyEnv(connection), value_in_manifest: false }
          : { kind: "none", value_in_manifest: false },
        subscription_widened: false,
      })),
    secret_refs: eligibleConnections
      .filter((connection) => connection.auth?.mode === "api-key")
      .map((connection) => keyEnv(connection)),
    config,
    subscription_widened: false,
  };
}
