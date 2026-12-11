#!/usr/bin/env node
/**
 * Unified provider/model catalog and Desktop-scoped projection.
 *
 * This is the producer side of the Loki/Bifrost catalog. It stores only
 * provider facts and opaque credential references. It never stores or reads a
 * provider secret, never proxies a subscription credential, and never writes a
 * harness's global config.
 *
 * The projected file is consumed by each harness launcher. A consumer must
 * verify revision, digest, expiry, revocation, protocol, and entitlement before
 * using it; unsupported routes are omitted and denied, not guessed.
 */
import crypto from "node:crypto";
import dns from "node:dns/promises";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import { evaluateEntitlement, canonicalJson } from "./provider-policy.mjs";
import { inferStore } from "./store-select.mjs";

export const CATALOG_SCHEMA = "fpl.provider.catalog.v1";
export const PROVIDER_SCHEMA = "fpl.provider.catalog.provider.v1";
export const PROJECTION_SCHEMA = "fpl.provider.projection.v1";
export const PROJECTION_MAX_AGE_MS = 5 * 60 * 1000;
const MAX_BODY = 4 * 1024 * 1024;
const FETCH_TIMEOUT_MS = 8000;
const PROTOCOLS = new Set(["openai-chat", "openai-responses", "anthropic-messages"]);
const KINDS = new Set(["api-key", "self-hosted-bifrost"]);
const HARNESSES = {
  codex: { profile: "codex", mode: "api-key", route: "bifrost", protocols: ["openai-responses"] },
  opencode: { profile: "opencode", mode: "bifrost-openai-compatible", route: "bifrost", protocols: ["openai-chat", "openai-responses"] },
  "claude-code": { profile: "claude", mode: "api-key", route: "bifrost", protocols: ["anthropic-messages"], unsupported: "bifrost_protocol_unsupported" },
  pi: { profile: "pi", unsupported: "no_compatible_host_mode" },
  theseus: { profile: "theseus", unsupported: "native_session_not_catalog_routed" },
};

function fail(message, detail = {}) { const error = new Error(message); error.detail = detail; throw error; }
function sha256(value) { return crypto.createHash("sha256").update(value).digest("hex"); }
function nowIso() { return new Date().toISOString(); }
function idxPath(desktopId) { return `providers/${desktopId}/index.json`; }
function providerPath(desktopId, id) { return `providers/${desktopId}/providers/${id}.json`; }
function projectionPath(desktopId) { return `providers/${desktopId}/projection.json`; }
function cleanId(value) { return String(value || "").toLowerCase().replace(/[^a-z0-9_.-]/g, "-").replace(/^-+|-+$/g, "").slice(0, 64); }
function cleanLabel(value, fallback = "unknown") { return String(value || fallback).replace(/[^A-Za-z0-9_.:/@+-]/g, "_").slice(0, 128) || fallback; }
function bounded(value, limit = 200) { return String(value ?? "").slice(0, limit); }

function loadIndex(store, desktopId) {
  return store.get(idxPath(desktopId)) || { schema: CATALOG_SCHEMA, desktop_id: desktopId, revision: 0, providers: [], updated_at: null };
}
function saveIndex(store, desktopId, value) {
  value.schema = CATALOG_SCHEMA;
  value.desktop_id = desktopId;
  value.revision = Number(value.revision || 0) + 1;
  value.updated_at = nowIso();
  store.put(idxPath(desktopId), value);
  return value;
}
function getProvider(store, desktopId, id) { return store.get(providerPath(desktopId, cleanId(id))); }
function putProvider(store, desktopId, provider) { store.put(providerPath(desktopId, provider.id), provider); }

function isPrivateIp(value) {
  const ip = String(value || "").toLowerCase();
  if (!net.isIP(ip)) return false;
  if (ip === "::1" || ip === "0:0:0:0:0:0:0:1") return true;
  if (ip.startsWith("fc") || ip.startsWith("fd") || ip.startsWith("fe80:")) return true;
  if (ip.startsWith("127.") || ip === "0.0.0.0" || ip === "::") return true;
  if (ip.startsWith("10.") || ip.startsWith("192.168.")) return true;
  const match = /^172\.(\d+)\./.exec(ip);
  if (match && Number(match[1]) >= 16 && Number(match[1]) <= 31) return true;
  if (ip.startsWith("169.254.") || ip.startsWith("100.64.") || ip.startsWith("100.65.")) return true;
  return false;
}

export async function validateEndpoint(raw, { allow_private = false, allowed_hosts = [] } = {}) {
  let url;
  try { url = new URL(String(raw)); } catch { fail("provider endpoint is not a valid URL", { raw }); }
  if (!["https:", "http:"].includes(url.protocol)) fail("provider endpoint must be http(s)", { raw });
  if (url.username || url.password) fail("provider endpoint must not contain credentials", { raw });
  if (url.search || url.hash) fail("provider endpoint must not contain query or fragment", { raw });
  const host = url.hostname.toLowerCase();
  const allowHosts = new Set((allowed_hosts || []).map((value) => String(value).toLowerCase()));
  if (allowHosts.size && !allowHosts.has(host)) fail("provider host is not in the explicit allowlist", { host });
  if (url.protocol === "http:" && !allow_private) fail("plain HTTP is only allowed for an explicitly private endpoint");
  if (net.isIP(host)) {
    if (isPrivateIp(host) && !allow_private) fail("private provider endpoint requires allow_private", { host });
  } else {
    let rows = [];
    try { rows = await dns.lookup(host, { all: true }); } catch (error) { fail("provider host did not resolve", { host, error: String(error?.message || error) }); }
    if (rows.some((row) => isPrivateIp(row.address)) && !allow_private) fail("provider resolves to a private address; allow_private is required", { host });
  }
  return { url: url.toString().replace(/\/$/, ""), host, protocol: url.protocol, allow_private };
}

function normalizeModel(input = {}, provider = {}) {
  const id = cleanLabel(input.id || input.model || input.name, "");
  if (!id) fail("model id is required");
  const protocol = String(input.protocol || provider.protocol || "openai-chat");
  if (!PROTOCOLS.has(protocol)) fail(`unsupported model protocol: ${protocol}`, { model: id });
  return {
    id,
    display_name: cleanLabel(input.display_name || input.name || id, id),
    protocol,
    capabilities: [...new Set((input.capabilities || []).map((value) => cleanLabel(value, "")).filter(Boolean))].slice(0, 32),
    context_window: Number(input.context_window || input.context_length || 0) || 0,
    max_output_tokens: Number(input.max_output_tokens || input.max_completion_tokens || 0) || 0,
    hardware: input.hardware || null,
    placement: input.placement || null,
    capacity: input.capacity || null,
    health: input.health || "unknown",
    source: cleanLabel(input.source || provider.source || "catalog", "catalog"),
  };
}

export async function addProvider({ store, desktopId, spec }) {
  if (!store) fail("store is required");
  if (!desktopId) fail("desktop id is required");
  const id = cleanId(spec.id);
  if (!id) fail("provider id is required");
  const kind = String(spec.kind || "");
  if (!KINDS.has(kind)) fail(`unsupported provider kind: ${kind}`);
  const protocol = String(spec.protocol || "openai-chat");
  if (!PROTOCOLS.has(protocol)) fail(`unsupported provider protocol: ${protocol}`);
  const endpoint = await validateEndpoint(spec.base_url, {
    allow_private: spec.trust?.allow_private === true,
    allowed_hosts: spec.trust?.allowed_hosts || [],
  });
  if (!spec.credential?.handle || String(spec.credential.handle).includes("://") === false) {
    fail("provider requires an opaque credential handle reference", { provider: id });
  }
  if (spec.credential.exportable === true || spec.credential.replayable === true) {
    fail("catalog credentials must not be exportable or replayable", { provider: id });
  }
  if (spec.subscription === true || /official|cli-owned/i.test(String(spec.credential.kind || ""))) {
    fail("subscription credentials are not catalog-routed; use the official harness", { provider: id });
  }
  const models = (spec.models || []).map((model) => normalizeModel(model, { ...spec, source: spec.source || kind }));
  if (!models.length) fail("provider needs at least one model");
  const at = nowIso();
  const provider = {
    schema: PROVIDER_SCHEMA,
    id,
    display_name: cleanLabel(spec.display_name || id, id),
    kind,
    enabled: spec.enabled !== false,
    protocol,
    base_url: endpoint.url,
    trust: { scheme: endpoint.protocol.replace(":", ""), allow_private: endpoint.allow_private, allowed_hosts: spec.trust?.allowed_hosts || [] },
    credential: {
      handle: bounded(spec.credential.handle, 512),
      kind: cleanLabel(spec.credential.kind || "host-mediated", "host-mediated"),
      exportable: false,
      replayable: false,
    },
    discovery: spec.discovery
      ? {
          url: bounded(spec.discovery.url, 2048),
          token_env: spec.discovery.token_env ? cleanLabel(spec.discovery.token_env, "") : null,
          include_backends: (spec.discovery.include_backends || []).map((value) => bounded(value, 128)),
          include_protocols: (spec.discovery.include_protocols || ["openai-chat", "openai-responses"]).filter((value) => PROTOCOLS.has(value)),
        }
      : null,
    models,
    health: { status: "unverified", checked_at: null },
    revision: 1,
    created_at: at,
    updated_at: at,
  };
  const previous = getProvider(store, desktopId, id);
  if (previous) provider.revision = Number(previous.revision || 0) + 1;
  putProvider(store, desktopId, provider);
  const index = loadIndex(store, desktopId);
  index.providers = [...new Set([...(index.providers || []), id])].sort();
  saveIndex(store, desktopId, index);
  return provider;
}

async function fetchJson(url, { allow_private = false, token_env = null } = {}) {
  const checked = await validateEndpoint(url, { allow_private });
  const headers = { accept: "application/json" };
  if (token_env) {
    const token = process.env[String(token_env)];
    if (!token) fail(`discovery token env is not set: ${token_env}`);
    headers.authorization = `Bearer ${token}`;
  }
  const response = await fetch(checked.url, {
    method: "GET",
    headers,
    redirect: "error",
    signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
  });
  const text = await response.text();
  if (text.length > MAX_BODY) fail("discovery response exceeds limit", { url: checked.url });
  if (!response.ok) fail(`discovery failed: HTTP ${response.status}`, { url: checked.url });
  try { return JSON.parse(text); } catch { fail("discovery response is not JSON", { url: checked.url }); }
}

function modelsFromBifrost(payload, provider) {
  const rows = Array.isArray(payload?.data) ? payload.data : Array.isArray(payload?.models) ? payload.models : [];
  const includeBackends = provider.discovery?.include_backends || [];
  const includeProtocols = provider.discovery?.include_protocols || ["openai-chat", "openai-responses"];
  return rows.map((row) => {
    const id = cleanLabel(row.id || row.model || row.name, "");
    if (!id) return null;
    if (row.routable === false || row.catalog === false) return null;
    const backends = Array.isArray(row.backends) ? row.backends : [row.backend].filter(Boolean);
    if (includeBackends.length && !backends.some((backend) => includeBackends.some((prefix) => String(backend).startsWith(prefix)))) return null;
    const capabilities = Array.isArray(row.capabilities) ? row.capabilities : [];
    const meta = row._meta || row.yggdrasil || row.metadata || {};
    const responseCapable = meta.wire_api === "responses" || capabilities.includes("responses") || capabilities.includes("openai-responses");
    const chatCapable = capabilities.length === 0 || capabilities.includes("chat-completions") || capabilities.includes("chat") || responseCapable;
    if (!chatCapable) return null;
    const protocol = responseCapable ? "openai-responses" : "openai-chat";
    if (!includeProtocols.includes(protocol)) return null;
    return normalizeModel({
      id,
      display_name: row.name || id,
      protocol,
      capabilities,
      context_window: row.context_length || row.context_window || meta.context_window,
      max_output_tokens: row.max_completion_tokens || row.max_tokens || meta.max_output_tokens,
      hardware: meta.hardware || row.hardware || null,
      placement: meta.placement || null,
      capacity: meta.capacity || null,
      health: row.up === false ? "down" : "up",
      source: "bifrost-discovery",
    }, provider);
  }).filter(Boolean);
}

export async function discoverProvider({ store, desktopId, id }) {
  const provider = getProvider(store, desktopId, id);
  if (!provider) fail(`provider not found: ${id}`);
  if (!provider.discovery?.url) fail(`provider has no discovery URL: ${id}`);
  try {
    const payload = await fetchJson(provider.discovery.url, { allow_private: provider.trust.allow_private, token_env: provider.discovery.token_env || null });
    const models = modelsFromBifrost(payload, provider);
    if (!models.length) throw new Error("discovery returned no models");
    provider.models = models;
    provider.health = { status: "up", checked_at: nowIso(), count: models.length };
  } catch (error) {
    provider.models = provider.models.map((model) => ({ ...model, health: "down" }));
    provider.health = { status: "down", checked_at: nowIso(), error: bounded(error?.message || error, 500) };
  }
  provider.updated_at = nowIso();
  provider.revision = Number(provider.revision || 0) + 1;
  putProvider(store, desktopId, provider);
  const index = loadIndex(store, desktopId);
  saveIndex(store, desktopId, index);
  return provider;
}

function profileFor(profileDir, harness) {
  if (!profileDir) return null;
  const name = HARNESSES[harness]?.profile;
  if (!name) return null;
  try { return JSON.parse(fs.readFileSync(path.join(profileDir, `${name}.json`), "utf8")); } catch { return null; }
}

export function buildProjection({ store, desktopId, profileDir = null, now = Date.now() }) {
  if (!store) fail("store is required");
  const index = loadIndex(store, desktopId);
  const providers = (index.providers || []).map((id) => getProvider(store, desktopId, id)).filter(Boolean);
  const enabled = providers.filter((provider) => provider.enabled !== false && provider.health?.status !== "down");
  const harnesses = {};
  const denied = [];
  for (const [harness, rule] of Object.entries(HARNESSES)) {
    if (rule.unsupported) {
      denied.push({ harness, provider: null, model: null, reason: rule.unsupported });
      harnesses[harness] = { mode: null, route: null, entries: [], models: [], denied_reason: rule.unsupported };
      continue;
    }
    const profile = profileFor(profileDir, harness);
    if (!profile) {
      denied.push({ harness, provider: null, model: null, reason: "missing_harness_profile" });
      harnesses[harness] = { mode: rule.mode || null, route: rule.route || null, entries: [], models: [], denied_reason: "missing_harness_profile" };
      continue;
    }
    const entries = [];
    for (const provider of enabled) {
      for (const model of provider.models) {
        if (!(rule.protocols || []).includes(model.protocol)) continue;
        if (model.health === "down") continue;
        const entitlement = evaluateEntitlement(profile, {
          desktop_id: desktopId,
          mode: rule.mode,
          route: rule.route,
          requested: {},
        });
        if (!entitlement.allowed) {
          denied.push({ harness, provider: provider.id, model: model.id, reason: "entitlement_denied", codes: entitlement.reasons });
          continue;
        }
        entries.push({
          provider_id: provider.id,
          provider: provider.display_name,
          kind: provider.kind,
          model: model.id,
          protocol: model.protocol,
          base_url: provider.base_url,
          credential: { handle: provider.credential.handle, kind: provider.credential.kind, exportable: false, replayable: false },
          mode: rule.mode,
          route: rule.route,
          context_window: model.context_window,
          max_output_tokens: model.max_output_tokens,
          capabilities: model.capabilities,
          hardware: model.hardware,
          placement: model.placement,
          capacity: model.capacity,
          health: model.health,
          source: model.source,
          entitlement: { decision: entitlement.decision, reasons: entitlement.reasons, credential_kind: entitlement.credential.kind },
        });
      }
    }
    entries.sort((a, b) => `${a.provider_id}/${a.model}`.localeCompare(`${b.provider_id}/${b.model}`));
    harnesses[harness] = {
      mode: rule.mode,
      route: rule.route,
      entries,
      models: entries.map((entry) => entry.model),
    };
  }
  const body = {
    schema: PROJECTION_SCHEMA,
    desktop_id: desktopId,
    source: "loki-provider-catalog",
    catalog_revision: index.revision,
    generated_at: new Date(now).toISOString(),
    expires_at: new Date(now + PROJECTION_MAX_AGE_MS).toISOString(),
    providers: enabled.map((provider) => ({ id: provider.id, display_name: provider.display_name, kind: provider.kind, base_url: provider.base_url, health: provider.health, revision: provider.revision })),
    harnesses,
    denied,
  };
  return { ...body, digest: `sha256:${sha256(canonicalJson(body))}` };
}

export function refreshProjection({ store, desktopId, profileDir = null }) {
  const projection = buildProjection({ store, desktopId, profileDir });
  store.put(projectionPath(desktopId), projection);
  return projection;
}

export function revokeProvider({ store, desktopId, id }) {
  const provider = getProvider(store, desktopId, id);
  if (!provider) fail(`provider not found: ${id}`);
  provider.enabled = false;
  provider.revoked_at = nowIso();
  provider.updated_at = nowIso();
  provider.revision = Number(provider.revision || 0) + 1;
  putProvider(store, desktopId, provider);
  const index = loadIndex(store, desktopId);
  saveIndex(store, desktopId, index);
  return provider;
}

export function status({ store, desktopId }) {
  const index = loadIndex(store, desktopId);
  return {
    schema: CATALOG_SCHEMA,
    desktop_id: desktopId,
    revision: index.revision,
    updated_at: index.updated_at,
    providers: (index.providers || []).map((id) => getProvider(store, desktopId, id)).filter(Boolean).map((provider) => ({
      id: provider.id,
      kind: provider.kind,
      enabled: provider.enabled !== false,
      protocol: provider.protocol,
      models: provider.models.length,
      health: provider.health,
      credential_handle: provider.credential.handle,
      revision: provider.revision,
    })),
  };
}

function parseArgs(argv) {
  const args = [...argv];
  const command = args.shift();
  const take = (name, fallback = null) => {
    const index = args.indexOf(name);
    if (index === -1) return fallback;
    const value = args[index + 1];
    args.splice(index, 2);
    return value;
  };
  const has = (name) => {
    const index = args.indexOf(name);
    if (index === -1) return false;
    args.splice(index, 1);
    return true;
  };
  return { command, args, take, has };
}

export async function main(argv = process.argv.slice(2)) {
  const { command, args, take, has } = parseArgs(argv);
  const vfs = take("--vfs", process.env.FPL_VFS || null);
  const root = take("--root", null);
  const desktopId = take("--desktop-id", "alpha");
  const profileDir = take("--profile-dir", null);
  const store = inferStore({ vfs: vfs || (root ? null : "memory"), root, cas: take("--cas", process.env.FPL_VFS_CAS || null) });
  if (!["add", "discover", "refresh", "project", "revoke", "status"].includes(command)) {
    fail("usage: provider-catalog.mjs add|discover|refresh|project|revoke|status [--root DIR] [--desktop-id ID]");
  }
  if (command === "add") {
    const specFile = take("--spec");
    if (!specFile) fail("add requires --spec FILE");
    const spec = JSON.parse(fs.readFileSync(specFile, "utf8"));
    const provider = await addProvider({ store, desktopId, spec });
    process.stdout.write(`${JSON.stringify(provider, null, 2)}\n`);
    return provider;
  }
  if (command === "discover") {
    const id = take("--provider", take("--id", null));
    if (!id) fail("discover requires --provider ID");
    const provider = await discoverProvider({ store, desktopId, id });
    process.stdout.write(`${JSON.stringify(provider, null, 2)}\n`);
    return provider;
  }
  if (command === "revoke") {
    const id = take("--provider", take("--id", null));
    if (!id) fail("revoke requires --provider ID");
    const provider = revokeProvider({ store, desktopId, id });
    const projection = refreshProjection({ store, desktopId, profileDir });
    process.stdout.write(`${JSON.stringify({ provider, projection }, null, 2)}\n`);
    return provider;
  }
  if (command === "refresh" || command === "project") {
    if (has("--discover")) {
      for (const id of loadIndex(store, desktopId).providers || []) {
        if (getProvider(store, desktopId, id)?.discovery?.url) await discoverProvider({ store, desktopId, id });
      }
    }
    const projection = refreshProjection({ store, desktopId, profileDir });
    process.stdout.write(`${JSON.stringify(projection, null, 2)}\n`);
    return projection;
  }
  if (command === "status") {
    const value = status({ store, desktopId });
    process.stdout.write(`${JSON.stringify(value, null, 2)}\n`);
    return value;
  }
  if (args.length) fail(`unknown arguments: ${args.join(" ")}`);
}

if (import.meta.url === `file://${process.argv[1]}`) {
  main().catch((error) => {
    process.stderr.write(`${JSON.stringify({ error: error.message, detail: error.detail || null }, null, 2)}\n`);
    process.exit(1);
  });
}
