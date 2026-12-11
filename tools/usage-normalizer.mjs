#!/usr/bin/env node
/**
 * Normalize direct Codex and Claude Code usage into one bounded record and
 * Prometheus series. Only allowlisted numeric/metadata fields are read.
 * Prompt, response, tool-content, and credential fields are never emitted.
 */
import fs from "node:fs";

const CONTENT_KEYS = new Set(["prompt", "response", "content", "tool_input", "tool_output", "authorization", "access_token", "refresh_token", "id_token", "api_key", "headers"]);
const MAX_LABEL = 64;
function fail(message) { throw new Error(message); }
function num(value) { return Number.isFinite(Number(value)) ? Number(value) : 0; }
function cleanLabel(value) {
  const text = String(value ?? "unknown").replace(/[^A-Za-z0-9_.:-]/g, "_").slice(0, MAX_LABEL);
  if (text.length > MAX_LABEL) fail("label too long");
  return text || "unknown";
}
function assertNoContent(value, path = "$") {
  if (!value || typeof value !== "object") return;
  if (typeof value.key === "string" && CONTENT_KEYS.has(value.key.toLowerCase())) {
    fail(`content or credential attribute is not accepted: ${path}.key=${value.key}`);
  }
  for (const [key, child] of Object.entries(value)) {
    if (CONTENT_KEYS.has(key.toLowerCase())) fail(`content or credential field is not accepted: ${path}.${key}`);
    assertNoContent(child, `${path}.${key}`);
  }
}
function base({ provider, harness, desktop_id, session_id, model, route, source, at }) {
  return {
    schema: "fpl.provider.usage.v1",
    provider,
    harness,
    desktop_id: cleanLabel(desktop_id),
    session_id: session_id ? String(session_id).slice(0, 128) : null,
    model: model ? cleanLabel(model) : "unknown",
    route: route || "direct",
    source,
    at: at || new Date().toISOString(),
    tokens: { input: 0, output: 0, cache_read: 0, cache_creation: 0 },
    cost_usd: 0,
    content: "omitted",
  };
}
export function normalizeCodex(input) {
  assertNoContent(input);
  const usage = input.usage || input.turn?.usage || input.response?.usage || {};
  const record = base({
    provider: "openai",
    harness: "codex",
    desktop_id: input.desktop_id || input.desktopId,
    session_id: input.session_id || input.sessionId || input.thread_id,
    model: input.model || input.turn?.model,
    route: input.route || "direct",
    source: input.source || "official-codex",
    at: input.completed_at || input.at,
  });
  record.tokens = {
    input: num(usage.input_tokens ?? usage.prompt_tokens),
    output: num(usage.output_tokens ?? usage.completion_tokens),
    cache_read: num(usage.cached_input_tokens ?? usage.cache_read_tokens),
    cache_creation: num(usage.cache_creation_tokens),
  };
  record.cost_usd = num(input.cost_usd ?? usage.cost_usd);
  return record;
}
function attrMap(attributes = []) {
  const out = {};
  for (const item of attributes) {
    const key = item.key;
    const value = item.value || {};
    const raw = value.stringValue ?? value.intValue ?? value.doubleValue ?? value.boolValue;
    if (key && raw !== undefined) out[key] = raw;
  }
  return out;
}
export function normalizeClaudeOtlp(payload, { desktop_id, route = "direct" } = {}) {
  assertNoContent(payload);
  const records = [];
  for (const resourceMetric of payload.resourceMetrics || []) {
    const resource = attrMap(resourceMetric.resource?.attributes);
    for (const scope of resourceMetric.scopeMetrics || []) {
      for (const metric of scope.metrics || []) {
        const name = metric.name;
        if (!["claude_code.token.usage", "claude_code.cost.usage", "claude_code.session.count", "claude_code.active_time.total"].includes(name)) continue;
        for (const point of metric.sum?.dataPoints || metric.gauge?.dataPoints || []) {
          const attrs = { ...resource, ...attrMap(point.attributes) };
          const record = base({
            provider: "anthropic",
            harness: "claude-code",
            desktop_id: desktop_id || attrs["desktop.id"] || attrs["fpl.desktop.id"],
            session_id: attrs["session.id"],
            model: attrs.model || attrs["gen_ai.request.model"],
            route,
            source: "official-claude-code-otel",
            at: point.timeUnixNano ? new Date(Number(point.timeUnixNano) / 1e6).toISOString() : undefined,
          });
          const value = num(point.asInt ?? point.asDouble ?? point.sum);
          const type = String(attrs.type || "").toLowerCase();
          if (name === "claude_code.token.usage") {
            if (type.includes("input") || type.includes("prompt")) record.tokens.input += value;
            else if (type.includes("output") || type.includes("completion")) record.tokens.output += value;
            else if (type.includes("cache_read")) record.tokens.cache_read += value;
            else if (type.includes("cache_creation")) record.tokens.cache_creation += value;
            else record.tokens.input += value;
          } else if (name === "claude_code.cost.usage") {
            record.cost_usd += value;
          } else {
            continue;
          }
          records.push(record);
        }
      }
    }
  }
  return records;
}
export function normalizeOpenCode(input) {
  assertNoContent(input);
  const usage = input.usage || input.promptResponse?.usage || {};
  const record = base({
    provider: "opencode",
    harness: "opencode",
    desktop_id: input.desktop_id || input.desktopId,
    session_id: input.session_id || input.sessionId,
    model: input.model,
    route: input.route || "direct",
    source: input.source || "official-opencode-acp",
    at: input.completed_at || input.at,
  });
  record.tokens = {
    input: num(usage.inputTokens ?? usage.input_tokens ?? usage.prompt_tokens),
    output: num(usage.outputTokens ?? usage.output_tokens ?? usage.completion_tokens),
    cache_read: num(usage.cacheReadTokens ?? usage.cache_read_tokens),
    cache_creation: num(usage.cacheCreationTokens ?? usage.cache_creation_tokens),
  };
  record.cost_usd = num(input.cost_usd ?? input.cost?.amount ?? usage.cost?.amount);
  return record;
}
export function aggregate(records) {
  const by = new Map();
  for (const record of records) {
    const key = [record.provider, record.harness, record.desktop_id, record.model, record.route].map(cleanLabel).join("/");
    const row = by.get(key) || { provider: record.provider, harness: record.harness, desktop_id: record.desktop_id, model: record.model, route: record.route, input: 0, output: 0, cache_read: 0, cache_creation: 0, cost_usd: 0 };
    row.input += record.tokens.input; row.output += record.tokens.output; row.cache_read += record.tokens.cache_read; row.cache_creation += record.tokens.cache_creation; row.cost_usd += record.cost_usd;
    by.set(key, row);
  }
  return [...by.values()];
}
export function prometheus(records) {
  const labels = (row) => `provider="${cleanLabel(row.provider)}",harness="${cleanLabel(row.harness)}",desktop="${cleanLabel(row.desktop_id)}",model="${cleanLabel(row.model)}",route="${cleanLabel(row.route)}"`;
  const lines = [];
  for (const row of aggregate(records)) {
    const l = labels(row);
    lines.push(`fpl_provider_tokens_total{${l},direction="input"} ${row.input}`);
    lines.push(`fpl_provider_tokens_total{${l},direction="output"} ${row.output}`);
    lines.push(`fpl_provider_tokens_total{${l},direction="cache_read"} ${row.cache_read}`);
    lines.push(`fpl_provider_tokens_total{${l},direction="cache_creation"} ${row.cache_creation}`);
    lines.push(`fpl_provider_cost_usd_total{${l}} ${row.cost_usd}`);
  }
  return `${lines.join("\n")}\n`;
}
function main() {
  const [, , kind, file, desktopId = "unknown"] = process.argv;
  if (!kind || !file) fail("usage: usage-normalizer.mjs codex|claude-otlp|opencode FILE [DESKTOP_ID]");
  const payload = JSON.parse(fs.readFileSync(file, "utf8"));
  const records = kind === "codex" ? [normalizeCodex(payload)] : kind === "opencode" ? [normalizeOpenCode(payload)] : normalizeClaudeOtlp(payload, { desktop_id: desktopId });
  process.stdout.write(`${JSON.stringify({ schema: "fpl.provider.usage.batch@1", records, prometheus: prometheus(records) }, null, 2)}\n`);
}
if (import.meta.url === `file://${process.argv[1]}`) { try { main(); } catch (e) { process.stderr.write(`${e.message}\n`); process.exit(1); } }
