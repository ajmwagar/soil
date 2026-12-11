import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  buildHarnessProjection,
  normalizeOpenAiCatalog,
  normalizeUmieCatalog,
  normalizeYggdrasilCatalog,
} from "../tools/inference-catalog.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const codex = JSON.parse(fs.readFileSync(path.join(root, "profiles/codex.json"), "utf8"));
const pi = JSON.parse(fs.readFileSync(path.join(root, "profiles/pi.json"), "utf8"));
const opencode = JSON.parse(fs.readFileSync(path.join(root, "profiles/opencode.json"), "utf8"));
const theseus = JSON.parse(fs.readFileSync(path.join(root, "profiles/theseus.json"), "utf8"));

const openaiPayload = {
  object: "list",
  data: [{ id: "mock/echo", object: "model", owned_by: "fixture", context_length: 8192, max_output_tokens: 512, capabilities: ["chat"] }],
};

const yggStatus = {
  node: { name: "fixture-node" },
  hardware: {
    os: "linux",
    arch: "x86_64",
    accelerators: [{ name: "fixture-accelerator", vendor: "fixture", memory_bytes: 0, memory_kind: "unified", utilization_pct: 0 }],
  },
  runtimes: [{
    name: "mock-runtime",
    kind: "custom",
    up: true,
    active_requests: 2,
    served_models: [{ id: "mock/echo", kind: "chat", family: "fixture" }],
    cache: { kv_cache_capacity_tokens: 8192, kv_cache_usage_ratio: 0.25, cached_sessions: 1 },
    observed_latency_ms: 7,
  }],
};

const yggModels = {
  object: "list",
  data: [{
    id: "mock/echo",
    object: "model",
    owned_by: "fixture",
    yggdrasil: { runtime: "mock-runtime", up: true, desired: "running", served_model: { id: "mock/echo", kind: "chat", family: "fixture" } },
  }],
};

const connection = {
  schema: "fpl.loki.inference-connection.v1",
  id: "conn_fixture",
  desktop_id: "alpha",
  name: "fixture",
  provider: "openai-compatible",
  protocol: "openai-chat",
  base_url: "http://127.0.0.1:1234/v1",
  kind: "self-hosted",
  auth: { mode: "api-key", env: "FPL_FIXTURE_KEY", credential_handle: "oph_fixture" },
  status: "active",
  priority: 1,
};

test("OpenAI-compatible catalog preserves discovered context, output and capabilities", () => {
  const models = normalizeOpenAiCatalog(openaiPayload, {
    connection_id: connection.id,
    desktop_id: "alpha",
    provider: connection.provider,
    protocol: connection.protocol,
    source: "fixture",
    health: "healthy",
  });
  assert.equal(models.length, 1);
  assert.equal(models[0].id, "mock/echo");
  assert.equal(models[0].context_tokens, 8192);
  assert.equal(models[0].max_output_tokens, 512);
  assert.deepEqual(models[0].capabilities, ["chat"]);
  assert.equal(models[0].health, "healthy");
});

test("UMIE catalog merges /v1/models and /v1/umie/capabilities", () => {
  const models = normalizeUmieCatalog(openaiPayload, {
    runtime_id: "umie-fixture",
    models: ["mock/echo"],
    input_kinds: ["text"],
    output_kinds: ["text", "decision"],
    supports_streaming: false,
    supports_sessions: false,
    supports_batch: false,
  }, { connection_id: connection.id, desktop_id: "alpha", provider: "umie" });
  assert.equal(models.length, 1);
  assert.ok(models[0].capabilities.includes("chat"));
  assert.ok(models[0].capabilities.includes("decision"));
  assert.equal(models[0].protocol, "umie-systemone");
  assert.equal(models[0].capacity.supports_streaming, false);
});

test("Yggdrasil catalog carries hardware placement and capacity metadata", () => {
  const models = normalizeYggdrasilCatalog(yggStatus, yggModels, {
    connection_id: connection.id,
    desktop_id: "alpha",
    provider: "yggdrasil",
    protocol: "yggdrasil-openai",
  });
  assert.equal(models.length, 1);
  assert.equal(models[0].health, "healthy");
  assert.equal(models[0].hardware.node, "fixture-node");
  assert.equal(models[0].hardware.accelerators[0].name, "fixture-accelerator");
  assert.equal(models[0].placement.runtime, "mock-runtime");
  assert.equal(models[0].capacity.active_requests, 2);
  assert.equal(models[0].capacity.kv_cache_capacity_tokens, 8192);
  assert.deepEqual(models[0].capabilities, ["chat"]);

  const decision = normalizeYggdrasilCatalog(yggStatus, {
    data: [{ id: "mock/decision", yggdrasil: { runtime: "mock-runtime", up: true, served_model: { kind: "decision" } } }],
  }, { connection_id: "conn_decision", desktop_id: "alpha", provider: "yggdrasil", protocol: "yggdrasil-openai" });
  assert.deepEqual(decision[0].capabilities, ["decision"]);
});

test("projection gives Pi/OpenCode config with env references and no secret value", () => {
  const catalog = {
    schema: "fpl.loki.catalog.v1",
    connection_id: connection.id,
    models: normalizeOpenAiCatalog(openaiPayload, {
      connection_id: connection.id,
      desktop_id: "alpha",
      provider: connection.provider,
      protocol: connection.protocol,
      health: "healthy",
    }),
  };
  for (const [harness, profile] of [["pi", pi], ["opencode", opencode]]) {
    const projection = buildHarnessProjection({
      harness,
      profile,
      connections: [connection],
      catalogs: [catalog],
      now: "2026-12-11T00:00:00.000Z",
    });
    assert.equal(projection.mode, "config");
    assert.equal(projection.subscription_widened, false);
    assert.deepEqual(projection.secret_refs, ["FPL_FIXTURE_KEY"]);
    assert.equal(projection.config.models.providers.openai_compatible.apiKey, "$FPL_FIXTURE_KEY");
    assert.equal(projection.config.opencode.provider.openai_compatible.options.apiKey, "{env:FPL_FIXTURE_KEY}");
    assert.doesNotMatch(JSON.stringify(projection), /fixture-secret-value/);
    assert.equal(projection.connections[0].credential.value_in_manifest, false);
  }
});

test("real Bifrost wire capabilities map chat-completions to chat and keep decision", () => {
  const payload = JSON.parse(fs.readFileSync(path.join(root, "fixtures/bifrost-real-models.json"), "utf8"));
  const models = normalizeOpenAiCatalog(payload, {
    connection_id: "conn_bifrost_real",
    desktop_id: "alpha",
    provider: "bifrost",
    protocol: "openai-chat",
    source: "bifrost",
    health: "healthy",
  });
  const llm = models.find((model) => model.id === "fpl/llm");
  assert.deepEqual(llm.capabilities, ["chat", "decision"]);
  assert.equal(llm.capabilities.includes("chat-completions"), false);
  const chat = models.find((model) => model.id === "fpl/chat");
  assert.deepEqual(chat.capabilities, ["chat"]);
  const decide = models.find((model) => model.id === "fpl/decide");
  assert.deepEqual(decide.capabilities, ["decision"]);

  const connection = {
    schema: "fpl.loki.inference-connection.v1",
    id: "conn_bifrost_real",
    desktop_id: "alpha",
    name: "bifrost-real",
    provider: "bifrost",
    protocol: "openai-chat",
    base_url: "https://ai.fpl.dev/v1",
    kind: "self-hosted",
    auth: { mode: "api-key", env: "FPL_BIFROST_KEY", credential_handle: "oph_bifrost" },
    status: "active",
    priority: 1,
  };
  const projection = buildHarnessProjection({
    harness: "pi",
    profile: pi,
    connections: [connection],
    catalogs: [{ schema: "fpl.loki.catalog.v1", connection_id: connection.id, models }],
  });
  assert.equal(projection.mode, "config");
  assert.ok(projection.models.some((model) => model.id === "fpl/llm"));
  assert.ok(projection.models.some((model) => model.id === "or/openai/gpt-6.2-sol"));
  assert.equal(projection.models.some((model) => model.id === "fpl/decide"), false);
  assert.equal(projection.subscription_widened, false);
});

test("Codex projects only an authorized Responses connection into config", () => {
  const responsesConnection = {
    ...connection,
    id: "conn_responses",
    provider: "bifrost",
    protocol: "openai-responses",
    auth: { mode: "api-key", env: "FPL_CODEX_RESPONSES_KEY", credential_handle: "oph_responses" },
  };
  const responsesCatalog = {
    schema: "fpl.loki.catalog.v1",
    connection_id: responsesConnection.id,
    models: normalizeOpenAiCatalog(openaiPayload, {
      connection_id: responsesConnection.id,
      desktop_id: "alpha",
      provider: responsesConnection.provider,
      protocol: "openai-responses",
      health: "healthy",
    }),
  };
  const projectable = buildHarnessProjection({
    harness: "codex",
    profile: codex,
    connections: [responsesConnection],
    catalogs: [responsesCatalog],
    now: "2026-12-11T00:00:00.000Z",
  });
  assert.equal(projectable.mode, "config");
  assert.equal(projectable.subscription_widened, false);
  assert.equal(projectable.models.length, 1);
  assert.equal(projectable.models[0].protocol, "openai-responses");
  assert.equal(projectable.config.models.providers.bifrost.apiKey, "$FPL_CODEX_RESPONSES_KEY");

  const chatOnly = buildHarnessProjection({
    harness: "codex",
    profile: codex,
    connections: [connection],
    catalogs: [{
      schema: "fpl.loki.catalog.v1",
      connection_id: connection.id,
      models: normalizeOpenAiCatalog(openaiPayload, {
        connection_id: connection.id,
        desktop_id: "alpha",
        provider: connection.provider,
        protocol: "openai-chat",
        health: "healthy",
      }),
    }],
  });
  assert.equal(chatOnly.mode, "catalog-only");
  assert.equal(chatOnly.config, null);
  assert.equal(chatOnly.models.length, 0);
});

test("subscription harnesses are catalog-only and never widened", () => {
  const catalog = {
    schema: "fpl.loki.catalog.v1",
    connection_id: connection.id,
    models: normalizeOpenAiCatalog(openaiPayload, {
      connection_id: connection.id,
      desktop_id: "alpha",
      provider: connection.provider,
      protocol: connection.protocol,
      health: "healthy",
    }),
  };
  const codexProjection = buildHarnessProjection({ harness: "codex", profile: codex, connections: [connection], catalogs: [catalog] });
  assert.equal(codexProjection.mode, "catalog-only");
  assert.equal(codexProjection.config, null);
  assert.equal(codexProjection.subscription_widened, false);
  assert.match(codexProjection.reason, /catalog-only/);

  const theseusModel = normalizeYggdrasilCatalog(yggStatus, {
    data: [{ id: "mock/decision", yggdrasil: { runtime: "mock-runtime", up: true, served_model: { kind: "decision" } } }],
  }, { connection_id: "conn_decision", desktop_id: "alpha", provider: "yggdrasil", protocol: "yggdrasil-openai" });
  const theseusProjection = buildHarnessProjection({
    harness: "theseus",
    profile: theseus,
    connections: [{ ...connection, id: "conn_decision", provider: "yggdrasil", protocol: "yggdrasil-openai" }],
    catalogs: [{ schema: "fpl.loki.catalog.v1", connection_id: "conn_decision", models: theseusModel }],
  });
  assert.equal(theseusProjection.mode, "catalog-only");
  assert.equal(theseusProjection.models.length, 1);
  assert.ok(theseusProjection.models[0].capabilities.includes("decision"));
});
