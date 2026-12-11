#!/usr/bin/env node
/**
 * Normalized provider usage ingestion.
 *
 * Reuses `usage-normalizer.mjs` rather than defining a second normalizer. This
 * layer adds entitlement checks, a strict allowlist of emitted fields, and an
 * idempotent VFS inbox for Bifrost accounting. It never accepts prompts,
 * responses, tool content, headers, or credentials.
 */
import crypto from "node:crypto";
import { normalizeClaudeOtlp, normalizeCodex, normalizeOpenCode, prometheus } from "./usage-normalizer.mjs";
import { canonicalJson, evaluateUsage } from "./provider-policy.mjs";

const ALLOWED_RECORD_KEYS = new Set([
  "schema",
  "provider",
  "harness",
  "desktop_id",
  "session_id",
  "model",
  "route",
  "source",
  "at",
  "tokens",
  "cost_usd",
  "content",
  "auth_mode",
  "inference",
  "source_event_id",
]);

const CONTENT_MARKERS = [
  "prompt",
  "response",
  "content",
  "tool_input",
  "tool_output",
  "authorization",
  "access_token",
  "refresh_token",
  "id_token",
  "api_key",
  "client_secret",
  "raw_headers",
  "headers",
];

function fail(message, detail = {}) {
  const error = new Error(message);
  error.detail = detail;
  throw error;
}

export function assertNoSecretBearingFields(record) {
  for (const key of Object.keys(record || {})) {
    if (!ALLOWED_RECORD_KEYS.has(key)) {
      fail(`usage record field is not allowed: ${key}`, { key });
    }
    if (key !== "content" && CONTENT_MARKERS.includes(key.toLowerCase())) {
      fail(`content or credential field is not allowed: ${key}`, { key });
    }
  }
  if (record.content !== "omitted") fail("usage record must omit content");
  const tokens = record.tokens || {};
  for (const key of Object.keys(tokens)) {
    if (!["input", "output", "cache_read", "cache_creation"].includes(key)) {
      fail(`usage token field is not allowed: ${key}`, { key });
    }
  }
}

export function usageIdentity(record) {
  // `at` is deliberately excluded for sources whose normalizer stamps receipt
  // time; otherwise a retry would create a new accounting row. Sources with a
  // stable event timestamp keep it so distinct events remain distinct.
  const stableTime = record.source === "official-claude-code-otel" ? record.at : null;
  return canonicalJson({
    provider: record.provider,
    harness: record.harness,
    desktop_id: record.desktop_id,
    session_id: record.session_id,
    model: record.model,
    route: record.route,
    source: record.source,
    source_event_id: record.source_event_id || null,
    tokens: record.tokens,
    cost_usd: record.cost_usd,
    at: stableTime,
  });
}

export function ingestId(record) {
  return crypto.createHash("sha256").update(usageIdentity(record)).digest("hex");
}

export function normalizeFor(kind, payload, options = {}) {
  if (kind === "codex") {
    return [normalizeCodex(options.route ? { ...payload, route: options.route } : payload)];
  }
  if (kind === "opencode") {
    return [normalizeOpenCode(options.route ? { ...payload, route: options.route } : payload)];
  }
  if (kind === "claude-otlp" || kind === "claude") {
    return normalizeClaudeOtlp(payload, { desktop_id: options.desktop_id, route: options.route || "direct" });
  }
  fail(`unknown usage source: ${kind}`);
}

export function prepareBatch(records, { profile, desktop_id = "unknown", mode = null, now = new Date().toISOString() } = {}) {
  if (!profile) fail("profile is required for usage ingestion");
  const prepared = [];
  const denied = [];
  const seen = new Set();
  const duplicates = [];

  for (const input of records) {
    const record = { ...input };
    const desktopMismatch = Boolean(
      desktop_id && record.desktop_id && String(record.desktop_id) !== String(desktop_id),
    );
    if (!record.desktop_id) record.desktop_id = desktop_id;
    if (mode) record.auth_mode = mode;
    if (!record.auth_mode) record.auth_mode = profile.auth?.default;
    assertNoSecretBearingFields(record);
    const policy = desktopMismatch
      ? {
          schema: "fpl.provider.usage.policy@1",
          decision: "deny",
          allowed: false,
          reasons: ["usage_desktop_mismatch"],
          provider: record.provider || null,
          harness: record.harness || null,
          desktop_id: record.desktop_id || null,
          route: record.route || null,
          direct_connection: record.route === "direct",
        }
      : evaluateUsage(record, profile);
    if (!policy.allowed) {
      denied.push({ record, policy });
      continue;
    }
    const id = ingestId(record);
    record.ingest_id = id;
    record.policy = policy;
    if (seen.has(id)) {
      duplicates.push({ ingest_id: id, reason: "duplicate-in-batch" });
      continue;
    }
    seen.add(id);
    prepared.push(record);
  }

  if (denied.length > 0) {
    fail("usage record denied by provider policy", {
      denied: denied.map(({ policy }) => ({
        decision: policy.decision,
        reasons: policy.reasons,
        provider: policy.provider,
        harness: policy.harness,
        route: policy.route,
      })),
    });
  }

  const batch = {
    schema: "fpl.provider.usage.batch@1",
    batch_id: crypto.createHash("sha256").update(canonicalJson(prepared)).digest("hex"),
    created_at: now,
    desktop_id,
    harness: profile.harness,
    provider: profile.provider,
    mode: profile.auth?.default || null,
    records: prepared,
    duplicates,
    content: "omitted",
    prometheus: prometheus(prepared),
  };
  return batch;
}

export function ingestToStore(store, batch) {
  const written = [];
  const duplicates = [...(batch.duplicates || [])];
  for (const record of batch.records) {
    const target = `bifrost/usage/${record.desktop_id}/${record.ingest_id}.json`;
    const existing = store.get(target);
    if (existing !== null) {
      duplicates.push({ ingest_id: record.ingest_id, reason: "already-ingested", target });
      continue;
    }
    const envelope = {
      schema: "fpl.provider.usage.envelope@1",
      batch_id: batch.batch_id,
      record,
      prometheus: prometheus([record]),
      content: "omitted",
    };
    store.put(target, envelope);
    written.push({ ingest_id: record.ingest_id, target });
  }
  return {
    schema: "fpl.provider.usage.ingest@1",
    batch_id: batch.batch_id,
    desktop_id: batch.desktop_id,
    harness: batch.harness,
    provider: batch.provider,
    records: batch.records.length,
    written,
    duplicates,
    content: "omitted",
    direct_connection: batch.records.every((record) => record.route === "direct"),
    prometheus: batch.prometheus,
  };
}

export function ingestNormalized(store, records, options) {
  return ingestToStore(store, prepareBatch(records, options));
}
