import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { getConsentRequest, grantConsent } from "../tools/harness-account.mjs";
import {
  addConnection,
  infer,
  listConnections,
  projectAll,
  revokeConnection,
  testConnection,
  updateConnection,
} from "../tools/loki-connections.mjs";
import { createMemoryStore } from "../tools/vfs-store.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const profiles = Object.fromEntries(
  ["pi", "opencode", "codex", "claude", "theseus"].map((name) => [
    name,
    JSON.parse(fs.readFileSync(path.join(root, `profiles/${name}.json`), "utf8")),
  ]),
);
const loopbackResolver = async () => [{ address: "127.0.0.1", family: 4 }];
const publicResolver = async () => [{ address: "104.18.2.1", family: 4 }];

function seededStore() {
  return createMemoryStore({
    "harnesses/pi.json": profiles.pi,
    "harnesses/opencode.json": profiles.opencode,
    "harnesses/codex.json": profiles.codex,
    "harnesses/claude-code.json": profiles.claude,
    "harnesses/theseus.json": profiles.theseus,
  });
}

function modelsPayload(id = "mock/echo") {
  return {
    object: "list",
    data: [{ id, object: "model", owned_by: "fixture", context_length: 8192, max_output_tokens: 512, capabilities: ["chat"] }],
  };
}

function fetchForModels() {
  return async ({ url }) => {
    if (url.endsWith("/v1/models")) {
      return { status: 200, headers: {}, body: modelsPayload(), latency_ms: 2, text: "", bytes: 0 };
    }
    return { status: 200, headers: {}, body: { status: "ok" }, latency_ms: 1, text: "", bytes: 0 };
  };
}

async function fixtureConnection(store, overrides = {}, resolver = loopbackResolver) {
  const { resolver: resolverOverride, ...input } = overrides;
  return addConnection({
    store,
    desktopId: "alpha",
    input: {
      name: "fixture",
      provider: "openai-compatible",
      baseUrl: "http://127.0.0.1:1234/v1",
      kind: "self-hosted",
      authMode: "api-key",
      apiKeyEnv: "FPL_FIXTURE_KEY",
      models: ["mock/echo"],
      capabilities: ["chat"],
      allowCustom: true,
      ...input,
    },
    resolver: resolverOverride || resolver,
  });
}

test("add stores an opaque handle and env name, never a secret value", async () => {
  const store = seededStore();
  const connection = await fixtureConnection(store);
  assert.equal(connection.schema, "fpl.loki.inference-connection.v1");
  assert.match(connection.auth.credential_handle, /^oph_/);
  assert.equal(connection.auth.env, "FPL_FIXTURE_KEY");
  assert.equal(connection.auth.value_in_manifest, false);
  assert.equal(connection.endpoint_trust.allowed, true);
  assert.equal(connection.endpoint_trust.trust, "loopback");
  assert.doesNotMatch(JSON.stringify(connection), /fixture-secret-value/);
  assert.equal(listConnections({ store, desktopId: "alpha" }).length, 1);
});

test("test discovers a catalog and stores no credential value", async () => {
  const store = seededStore();
  const connection = await fixtureConnection(store);
  const result = await testConnection({
    store,
    connection: store.get(`inference/connections/${connection.id}.json`),
    env: { FPL_FIXTURE_KEY: "fixture-secret-value" },
    resolver: loopbackResolver,
    fetchImpl: fetchForModels(),
  });
  assert.equal(result.healthy, true);
  assert.equal(result.authorization_present, true);
  assert.equal(result.credential_value_logged, false);
  assert.equal(result.catalog_summary.models, 1);
  const catalog = store.get(`inference/catalog/${connection.id}.json`);
  assert.equal(catalog.models[0].id, "mock/echo");
  assert.equal(catalog.models[0].context_tokens, 8192);
  assert.doesNotMatch(JSON.stringify(catalog), /fixture-secret-value/);
});

test("missing credential env fails closed without contacting the endpoint", async () => {
  const store = seededStore();
  const connection = await fixtureConnection(store);
  await assert.rejects(
    testConnection({
      store,
      connection: store.get(`inference/connections/${connection.id}.json`),
      env: {},
      resolver: loopbackResolver,
      fetchImpl: async () => { throw new Error("should not be called"); },
    }),
    /credential env is not available/,
  );
});

test("API-key providers can be updated, rotated and revoked", async () => {
  const store = seededStore();
  const connection = await fixtureConnection(store);
  const updated = await updateConnection({
    store,
    connection: store.get(`inference/connections/${connection.id}.json`),
    patch: { name: "renamed", priority: 5, rotateCredential: true },
    resolver: loopbackResolver,
  });
  assert.equal(updated.name, "renamed");
  assert.equal(updated.priority, 5);
  assert.notEqual(updated.auth.credential_handle, connection.auth.credential_handle);
  const revoked = revokeConnection({
    store,
    connection: store.get(`inference/connections/${connection.id}.json`),
    reason: "test revoke",
  });
  assert.equal(revoked.status, "revoked");
  assert.equal(revoked.credential_removed, true);
  assert.equal(store.get(`inference/catalog/${connection.id}.json`), null);
  assert.equal(listConnections({ store, desktopId: "alpha" }).length, 0);
  assert.equal(listConnections({ store, desktopId: "alpha", includeRevoked: true }).length, 1);
});

test("external custom endpoint with private DNS is rejected before save", async () => {
  const store = seededStore();
  await assert.rejects(
    addConnection({
      store,
      desktopId: "alpha",
      input: {
        name: "ssrf",
        provider: "openai-compatible",
        baseUrl: "https://api.example.com/v1",
        kind: "external-api",
        authMode: "api-key",
        apiKeyEnv: "FPL_SSRF_KEY",
        allowCustom: true,
      },
      resolver: async () => [{ address: "10.0.0.8", family: 4 }],
    }),
    /endpoint trust validation failed/,
  );
  const external = await fixtureConnection(store, {
    name: "external",
    baseUrl: "https://openrouter.ai/api/v1",
    kind: "external-api",
    provider: "openrouter",
  }, publicResolver);
  assert.equal(external.endpoint_trust.trust, "public");
});

test("official-account connection uses shared consent, not a replayed token", async () => {
  const store = seededStore();
  const connection = await addConnection({
    store,
    desktopId: "alpha",
    input: {
      name: "codex-official",
      provider: "openai-compatible",
      kind: "self-hosted",
      authMode: "official-account",
      harness: "codex",
      mode: "device-code",
      models: ["gpt-6-sol"],
      capabilities: ["chat"],
    },
  });
  assert.equal(connection.status, "consent-pending");
  assert.equal(connection.auth.provider_token_replayed, false);
  const pending = await testConnection({ store, connection: store.get(`inference/connections/${connection.id}.json`) });
  assert.equal(pending.status, "consent-required");
  assert.equal(pending.provider_token_replayed, false);

  const request = getConsentRequest({ store, harness: "codex", requestId: connection.auth.consent_request_id });
  const granted = grantConsent({
    store,
    profile: profiles.codex,
    request,
    decision: "allow-session",
    grantedBy: "test-user",
  });
  assert.equal(granted.allowed, true);
  const active = await testConnection({ store, connection: store.get(`inference/connections/${connection.id}.json`) });
  assert.equal(active.status, "consent-granted");
  assert.equal(active.authorization_present, false);
});

test("projection produces Pi/OpenCode config and catalog-only subscription harnesses", async () => {
  const store = seededStore();
  const connection = await fixtureConnection(store);
  await testConnection({
    store,
    connection: store.get(`inference/connections/${connection.id}.json`),
    env: { FPL_FIXTURE_KEY: "fixture-secret-value" },
    resolver: loopbackResolver,
    fetchImpl: fetchForModels(),
  });
  const receipt = projectAll({
    store,
    desktopId: "alpha",
    connections: [store.get(`inference/connections/${connection.id}.json`)],
    now: 1000,
  });
  assert.equal(receipt.harnesses.pi.mode, "config");
  assert.equal(receipt.harnesses.opencode.mode, "config");
  assert.equal(receipt.harnesses.codex.mode, "catalog-only");
  assert.equal(receipt.harnesses["claude-code"].mode, "catalog-only");
  assert.equal(receipt.secret_refs.includes("FPL_FIXTURE_KEY"), true);
  const piProjection = store.get("inference/projections/pi.json");
  assert.equal(piProjection.subscription_widened, false);
  assert.equal(piProjection.config.models.providers.openai_compatible.apiKey, "$FPL_FIXTURE_KEY");
  assert.doesNotMatch(JSON.stringify(piProjection), /fixture-secret-value/);
});

test("inference records content-free usage and falls back on a transient failure", async () => {
  const store = seededStore();
  const primary = await fixtureConnection(store, { name: "primary", priority: 1 });
  const fallback = await fixtureConnection(store, { name: "fallback", priority: 2 });
  let calls = 0;
  const fetchImpl = async ({ url, body }) => {
    calls += 1;
    if (calls === 1) {
      return { status: 503, headers: {}, body: { error: { message: "fixture down" } }, latency_ms: 1, text: "", bytes: 0 };
    }
    assert.match(url, /\/v1\/chat\/completions$/);
    assert.equal(body.stream, false);
    return {
      status: 200,
      headers: {},
      body: {
        id: "chatcmpl-fixture",
        choices: [{ index: 0, message: { role: "assistant", content: "MOCK_OK" } }],
        usage: { prompt_tokens: 12, completion_tokens: 3, total_tokens: 15 },
      },
      latency_ms: 4,
      text: "",
      bytes: 0,
    };
  };
  const result = await infer({
    store,
    connection: store.get(`inference/connections/${primary.id}.json`),
    fallbackConnection: store.get(`inference/connections/${fallback.id}.json`),
    model: "mock/echo",
    prompt: "Reply with MOCK_OK only.",
    env: { FPL_FIXTURE_KEY: "fixture-secret-value" },
    resolver: loopbackResolver,
    fetchImpl,
  });
  assert.equal(result.status, "ok");
  assert.equal(result.fallback_used, true);
  assert.equal(result.usage.input_tokens, 12);
  assert.equal(result.usage.output_tokens, 3);
  assert.equal(result.content, "omitted");
  assert.match(result.response_sha256, /^[0-9a-f]{64}$/);
  assert.equal(result.response_chars, 7);
  assert.equal(result.attempts.length, 2);
  assert.equal(result.attempts[0].status, 503);
  assert.equal(result.attempts[1].status, 200);
  const usageTarget = `bifrost/usage/alpha/${result.usage.ingest_id}.json`;
  const envelope = store.get(usageTarget);
  assert.equal(envelope.schema, "fpl.loki.inference.usage-envelope@1");
  assert.equal(envelope.content, "omitted");
  assert.equal(envelope.usage.content, "omitted");
  assert.equal(JSON.stringify(envelope).includes("Reply with MOCK_OK"), false);
  assert.equal(JSON.stringify(envelope).includes("fixture-secret-value"), false);
});
