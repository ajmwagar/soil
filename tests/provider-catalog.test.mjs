import assert from "node:assert/strict";
import http from "node:http";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  addProvider,
  buildProjection,
  discoverProvider,
  refreshProjection,
  revokeProvider,
  validateEndpoint,
} from "../tools/provider-catalog.mjs";
import { createMemoryStore } from "../tools/vfs-store.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const profileDir = path.join(root, "profiles");
const desktopId = "alpha";

function baseProvider(id, overrides = {}) {
  return {
    id,
    display_name: id,
    kind: "api-key",
    protocol: "openai-chat",
    base_url: "https://1.1.1.1/v1",
    trust: { allowed_hosts: ["1.1.1.1"] },
    credential: { handle: `geode://providers/${id}`, kind: "host-mediated", exportable: false, replayable: false },
    models: [{ id: `${id}/coder`, protocol: "openai-chat", context_window: 128000, max_output_tokens: 8192 }],
    ...overrides,
  };
}

test("provider endpoint trust rejects public HTTP, private addresses, and credential URLs", async () => {
  await assert.rejects(() => validateEndpoint("http://1.1.1.1/v1", { allowed_hosts: ["1.1.1.1"] }), /plain HTTP/);
  await assert.rejects(() => validateEndpoint("http://127.0.0.1:9999/v1"), /private|plain HTTP/);
  await assert.rejects(() => validateEndpoint("https://user:pass@1.1.1.1/v1", { allowed_hosts: ["1.1.1.1"] }), /credentials/);
  await assert.rejects(() => validateEndpoint("https://8.8.8.8/v1", { allowed_hosts: ["1.1.1.1"] }), /allowlist/);
  const ok = await validateEndpoint("https://1.1.1.1/v1", { allowed_hosts: ["1.1.1.1"] });
  assert.equal(ok.protocol, "https:");
});

test("catalog projects only compatible authorized routes and denies the rest", async () => {
  const store = createMemoryStore();
  await addProvider({ store, desktopId, spec: baseProvider("openrouter", {
    display_name: "OpenRouter",
    models: [
      { id: "openrouter/coder", protocol: "openai-chat", context_window: 128000 },
      { id: "openrouter/responses", protocol: "openai-responses", context_window: 200000 },
    ],
  }) });
  await addProvider({ store, desktopId, spec: baseProvider("opencode-go", {
    display_name: "OpenCode Go",
    models: [{ id: "opencode-go/coder", protocol: "openai-chat" }],
  }) });
  const projection = refreshProjection({ store, desktopId, profileDir });
  assert.equal(projection.schema, "fpl.provider.projection.v1");
  assert.match(projection.digest, /^sha256:[0-9a-f]{64}$/);
  const codex = projection.harnesses.codex;
  assert.equal(codex.mode, "api-key");
  assert.equal(codex.route, "bifrost");
  assert.deepEqual(codex.models, ["openrouter/responses"]);
  assert.equal(codex.entries[0].credential.exportable, false);
  assert.equal(codex.entries[0].credential.replayable, false);
  const opencode = projection.harnesses.opencode;
  assert.ok(opencode.models.includes("openrouter/coder"));
  assert.ok(opencode.models.includes("opencode-go/coder"));
  assert.ok(opencode.models.includes("openrouter/responses"));
  assert.ok(opencode.entries.every((entry) => entry.protocol !== "anthropic-messages"));
  assert.equal(projection.harnesses.pi.entries.length, 0);
  assert.ok(projection.denied.some((row) => row.harness === "pi" && row.reason === "no_compatible_host_mode"));
  assert.ok(projection.denied.some((row) => row.harness === "claude-code" && row.reason === "bifrost_protocol_unsupported"));
});

test("discovery imports UMIE/Yggdrasil metadata through Bifrost and excludes down models", async () => {
  const server = http.createServer((req, res) => {
    assert.equal(req.url, "/v1/models");
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify({
      object: "list",
      data: [
        {
          id: "fpl/coder",
          name: "FPL Coder",
          capabilities: ["chat", "tools", "responses"],
          context_length: 262144,
          yggdrasil: { hardware: { accelerator: "DGX Spark", vram_bytes: 137438953472 }, placement: "dgx-spark-01", capacity: { active_requests: 1, max_in_flight: 4 } },
        },
        {
          id: "fpl/local-chat",
          name: "Local Chat",
          capabilities: ["chat"],
          context_length: 32768,
          yggdrasil: { hardware: { accelerator: "M1 Max" }, placement: "studio", capacity: { active_requests: 0 } },
        },
        { id: "fpl/down", capabilities: ["chat"], up: false },
      ],
    }));
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  const store = createMemoryStore();
  try {
    await addProvider({ store, desktopId, spec: {
      id: "bifrost",
      display_name: "Bifrost self-hosted",
      kind: "self-hosted-bifrost",
      protocol: "openai-chat",
      base_url: `http://127.0.0.1:${port}/v1`,
      trust: { allow_private: true, allowed_hosts: ["127.0.0.1"] },
      credential: { handle: "geode://fungos/bifrost/local-key", kind: "host-mediated" },
      discovery: { url: `http://127.0.0.1:${port}/v1/models` },
      models: [{ id: "floor", protocol: "openai-chat" }],
    } });
    const provider = await discoverProvider({ store, desktopId, id: "bifrost" });
    assert.equal(provider.health.status, "up");
    assert.equal(provider.models.find((model) => model.id === "fpl/coder").protocol, "openai-responses");
    assert.equal(provider.models.find((model) => model.id === "fpl/local-chat").protocol, "openai-chat");
    assert.equal(provider.models.find((model) => model.id === "fpl/coder").hardware.accelerator, "DGX Spark");
    assert.equal(provider.models.find((model) => model.id === "fpl/coder").placement, "dgx-spark-01");
    assert.equal(provider.models.find((model) => model.id === "fpl/down").health, "down");
    const projection = buildProjection({ store, desktopId, profileDir });
    assert.ok(projection.harnesses.codex.models.includes("fpl/coder"));
    assert.ok(!projection.harnesses.codex.models.includes("fpl/local-chat"));
    assert.ok(projection.harnesses.opencode.models.includes("fpl/local-chat"));
    assert.ok(!projection.harnesses.opencode.models.includes("fpl/down"));
    const codex = projection.harnesses.codex.entries.find((entry) => entry.model === "fpl/coder");
    assert.equal(codex.hardware.accelerator, "DGX Spark");
    assert.equal(codex.placement, "dgx-spark-01");
    assert.equal(codex.capacity.max_in_flight, 4);
    assert.equal(codex.capabilities.includes("tools"), true);
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test("refresh and revoke advance revision and remove the provider from projection", async () => {
  const store = createMemoryStore();
  await addProvider({ store, desktopId, spec: baseProvider("openrouter") });
  const first = refreshProjection({ store, desktopId, profileDir });
  await addProvider({ store, desktopId, spec: baseProvider("openrouter", { display_name: "OpenRouter v2" }) });
  const second = refreshProjection({ store, desktopId, profileDir });
  assert.ok(second.catalog_revision > first.catalog_revision);
  assert.notEqual(second.digest, first.digest);
  revokeProvider({ store, desktopId, id: "openrouter" });
  const third = refreshProjection({ store, desktopId, profileDir });
  assert.ok(third.catalog_revision > second.catalog_revision);
  assert.ok(!third.providers.some((provider) => provider.id === "openrouter"));
  assert.ok(!third.harnesses.opencode.models.includes("openrouter/coder"));
});

test("subscription credentials and exportable handles are rejected", async () => {
  const store = createMemoryStore();
  await assert.rejects(() => addProvider({ store, desktopId, spec: baseProvider("subscription", { subscription: true }) }), /subscription/);
  await assert.rejects(() => addProvider({ store, desktopId, spec: baseProvider("exportable", {
    credential: { handle: "geode://providers/exportable", kind: "host-mediated", exportable: true },
  }) }), /exportable/);
});
