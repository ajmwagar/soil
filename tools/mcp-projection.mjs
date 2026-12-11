#!/usr/bin/env node
/**
 * Desktop-scoped MCP capability projection.
 *
 * This consumes the existing MCP server catalog and the existing Desktop
 * context/grant. It does not create a second MCP registry, credential store, or
 * blanket grant. A projection carries tool metadata plus env *names*; the live
 * image path uses the canonical `mcp.tool_list` / `mcp.tool_call` wrappers.
 */
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { canonicalJson } from "./provider-policy.mjs";
import { inferStore } from "./store-select.mjs";

export const MCP_PROJECTION_SCHEMA = "fpl.loki.mcp-projection.v1";

function fail(message, detail = {}) {
  const error = new Error(message);
  error.detail = detail;
  throw error;
}

function sha256(value) {
  return crypto.createHash("sha256").update(value).digest("hex");
}

function nowIso(value) {
  if (value === undefined || value === null) return new Date().toISOString();
  return typeof value === "number" ? new Date(value).toISOString() : value;
}

function parseContext(file) {
  const text = fs.readFileSync(file, "utf8");
  const out = {};
  for (const line of text.split("\n")) {
    const match = line.match(/^\s*([A-Za-z0-9_.-]+)\s*=\s*"(.*)"\s*$/);
    if (match) out[match[1]] = match[2];
  }
  return {
    id: out.id || path.basename(file, ".toml"),
    principal: out.principal_actor || null,
    desktop: out.desktop || null,
    projection_target: out.projection_target || null,
    source: file,
  };
}

function mcpEndpoint(url) {
  const parsed = new URL(url);
  if (!["http:", "https:"].includes(parsed.protocol)) fail("MCP endpoint must be HTTP(S)");
  return parsed.toString();
}

async function rpc({ url, token = null, method, params = {}, timeoutMs = 15_000, fetchImpl = null } = {}) {
  const body = { jsonrpc: "2.0", id: crypto.randomUUID(), method, params };
  const headers = { "content-type": "application/json", accept: "application/json" };
  if (token) headers.authorization = `Bearer ${token}`;
  const started = process.hrtime.bigint();
  if (fetchImpl) {
    const result = await fetchImpl({ url, method: "POST", headers, body });
    const text = typeof result === "string" ? result : JSON.stringify(result.body ?? result);
    const parsed = typeof result === "string" ? JSON.parse(result) : (result.body ?? result);
    return { value: parsed, latency_ms: 0, bytes: Buffer.byteLength(text), status: result.status ?? 200 };
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(mcpEndpoint(url), {
      method: "POST",
      headers,
      body: JSON.stringify(body),
      redirect: "error",
      signal: controller.signal,
    });
    const text = await response.text();
    const value = text ? JSON.parse(text) : null;
    return {
      value,
      status: response.status,
      bytes: Buffer.byteLength(text),
      latency_ms: Math.round(Number(process.hrtime.bigint() - started) / 1e6 * 1000) / 1000,
    };
  } finally {
    clearTimeout(timer);
  }
}

function requireResult(envelope, label) {
  if (!envelope || envelope.error) {
    fail(`${label} failed: ${envelope?.error?.message || "unknown error"}`, { error: envelope?.error || null });
  }
  return envelope.result || {};
}

export async function discoverMcp({
  url,
  desktopId,
  principal = null,
  contextFile = null,
  tokenEnv = "MYCELIUM_MCP_TOKEN",
  token = process.env[tokenEnv] || null,
  now = Date.now(),
  fetchImpl = null,
} = {}) {
  if (!url) fail("MCP endpoint is required");
  if (!desktopId) fail("Desktop id is required");
  const context = contextFile ? parseContext(contextFile) : null;
  if (context?.desktop && context.desktop !== desktopId) {
    fail("Desktop context does not match the requested Desktop", { expected: desktopId, actual: context.desktop });
  }
  if (context?.principal && principal && context.principal !== principal) {
    fail("Desktop context principal does not match", { expected: principal, actual: context.principal });
  }
  const principalValue = principal || context?.principal || null;

  const toolsResponse = await rpc({ url, token, method: "tools/list", fetchImpl });
  const tools = requireResult(toolsResponse.value, "tools/list").tools || [];
  let catalog = null;
  if (tools.some((tool) => tool.name === "mcp.tool_list")) {
    const catalogResponse = await rpc({
      url,
      token,
      method: "tools/call",
      params: { name: "mcp.tool_list", arguments: {} },
      fetchImpl,
    });
    const result = requireResult(catalogResponse.value, "mcp.tool_list");
    catalog = result.structuredContent ?? result.tools ?? null;
    if (catalog === null && Array.isArray(result.content)) {
      const text = result.content.find((part) => part.type === "text")?.text;
      if (text) {
        try { catalog = JSON.parse(text); } catch { catalog = null; }
      }
    }
  }

  const names = tools.map((tool) => tool.name);
  const liveImageTools = names.filter((name) => name.startsWith("mcp.image."));
  const wrapperTools = names.filter((name) => ["mcp.tool_list", "mcp.tool_call"].includes(name));
  const imageCall = names.includes("mcp.tool_call");
  const catalogTools = Array.isArray(catalog)
    ? catalog
    : catalog && Array.isArray(catalog.tools)
      ? catalog.tools
      : [];
  const digest = sha256(canonicalJson({
    desktop_id: desktopId,
    principal: principalValue,
    url: mcpEndpoint(url),
    tools: names,
    catalog: catalogTools,
  }));

  return {
    schema: MCP_PROJECTION_SCHEMA,
    desktop_id: desktopId,
    principal: principalValue,
    generated_at: nowIso(now),
    server: {
      id: context?.id || "mcp",
      transport: "http",
      url: mcpEndpoint(url),
      auth: token ? { kind: "env", env: tokenEnv, value_in_manifest: false } : { kind: "none", value_in_manifest: false },
    },
    grant: {
      source: context ? "existing Desktop context" : "caller-supplied existing grant",
      context: context?.id || null,
      desktop: context?.desktop || desktopId,
      principal: context?.principal || principalValue,
      new_grant_created: false,
      blanket_grant: false,
    },
    catalog: {
      revision: toolsResponse.value?.result?.revision || null,
      digest: `sha256:${digest}`,
      tools: catalogTools,
      discoverable_tools: names,
      wrapper_tools: wrapperTools,
      live_image: {
        scoped: true,
        tool_list: names.includes("mcp.tool_list") ? "mcp.tool_list" : null,
        tool_call: imageCall ? "mcp.tool_call" : null,
        tools: liveImageTools,
      },
    },
    count: names.length,
    content: "metadata-only",
  };
}

export async function callMcpTool({
  url,
  token = null,
  name,
  arguments: args = {},
  timeoutMs = 15_000,
  fetchImpl = null,
} = {}) {
  if (!url || !name) fail("MCP url and tool name are required");
  const response = await rpc({
    url,
    token,
    method: "tools/call",
    params: { name, arguments: args },
    timeoutMs,
    fetchImpl,
  });
  const result = requireResult(response.value, `tools/call ${name}`);
  const content = Array.isArray(result.content) ? result.content : [];
  const text = content.filter((part) => part.type === "text").map((part) => part.text).join("\n");
  const images = content.filter((part) => part.type === "image").map((part) => ({
    type: "image",
    mimeType: part.mimeType,
    bytes: Buffer.from(String(part.data || ""), "base64").length,
    sha256: sha256(Buffer.from(String(part.data || ""), "base64")),
  }));
  return {
    schema: "fpl.loki.mcp-call@1",
    tool: name,
    status: "ok",
    latency_ms: response.latency_ms,
    content_types: content.map((part) => part.type),
    content_sha256: sha256(text),
    content_chars: text.length,
    images,
    structuredContent: result.structuredContent ?? null,
    content: "omitted",
  };
}

export function projectMcp({
  store,
  projection,
  desktopRoot = null,
  harnesses = ["pi", "opencode", "codex", "claude-code", "theseus"],
} = {}) {
  if (!store) fail("store is required");
  if (!projection || projection.schema !== MCP_PROJECTION_SCHEMA) fail("invalid MCP projection");
  const target = `mcp/projections/${projection.desktop_id}/${projection.server.id}.json`;
  store.put(target, projection);
  const config = {
    mcpServers: {
      [projection.server.id]: {
        type: "http",
        url: projection.server.url,
        ...(projection.server.auth.kind === "env"
          ? { headers: { Authorization: `Bearer \${${projection.server.auth.env}}` } }
          : {}),
      },
    },
  };
  const receipt = {
    schema: "fpl.loki.mcp-projection-batch.v1",
    desktop_id: projection.desktop_id,
    server_id: projection.server.id,
    generated_at: projection.generated_at,
    target,
    harnesses: {},
    secret_refs: projection.server.auth.kind === "env" ? [projection.server.auth.env] : [],
    new_grant_created: false,
    blanket_grant: false,
  };
  for (const harness of harnesses) {
    const projectable = ["pi", "opencode"].includes(harness);
    const codexOwnsConfig = harness === "codex";
    const value = {
      schema: "fpl.loki.harness-mcp-projection.v1",
      harness,
      desktop_id: projection.desktop_id,
      mode: projectable ? "config" : "catalog-only",
      reason: projectable
        ? "supported HTTP MCP client"
        : codexOwnsConfig
          ? "catalog-only: Codex uses the separate qualified fpl.codex.mcp-projection.v1 WIT per-Desktop CODEX_CONFIG path (ee37517); canonical generic MCP projection must not duplicate projection authority"
          : "harness adapter does not consume this MCP surface in this lane",
      server_id: projection.server.id,
      url: projection.server.url,
      auth: projection.server.auth,
      grant: projection.grant,
      tools: projection.catalog.discoverable_tools,
      live_image: projection.catalog.live_image,
      config: projectable ? config : null,
      ...(codexOwnsConfig ? {
        external_projection: {
          schema: "fpl.codex.mcp-projection.v1",
          owner: "managed-codex",
          commit: "ee37517",
          grant: "explicit Desktop grant; read-only enabled_tools",
          canonical_generic_projection: "catalog-only",
        },
      } : {}),
      secret_refs: projectable && projection.server.auth.kind === "env" ? [projection.server.auth.env] : [],
      new_grant_created: false,
      blanket_grant: false,
    };
    store.put(`mcp/projections/${projection.desktop_id}/${projection.server.id}.${harness}.json`, value);
    if (desktopRoot) {
      const home = path.join(desktopRoot, "home", harness);
      fs.mkdirSync(home, { recursive: true, mode: 0o700 });
      fs.writeFileSync(path.join(home, "mcp.projected.json"), `${JSON.stringify(value, null, 2)}\n`, { mode: 0o600 });
    }
    receipt.harnesses[harness] = {
      mode: value.mode,
      reason: value.reason,
      tools: value.tools.length,
      live_image: value.live_image.scoped,
      secret_refs: value.secret_refs,
      ...(value.external_projection ? { external_projection: value.external_projection } : {}),
    };
  }
  return receipt;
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

export async function main(argv = process.argv.slice(2)) {
  const command = argv.shift();
  if (command === "discover") {
    const url = take(argv, "--url");
    const desktopId = take(argv, "--desktop-id", "unknown");
    const contextFile = take(argv, "--context-file");
    const principal = take(argv, "--principal");
    const tokenEnv = take(argv, "--token-env", "MYCELIUM_MCP_TOKEN");
    const projection = await discoverMcp({ url, desktopId, principal, contextFile, tokenEnv });
    process.stdout.write(`${JSON.stringify(projection, null, 2)}\n`);
    return 0;
  }
  if (command === "call") {
    const result = await callMcpTool({
      url: take(argv, "--url"),
      name: take(argv, "--tool"),
      arguments: JSON.parse(take(argv, "--arguments", "{}")),
      token: process.env[take(argv, "--token-env", "MYCELIUM_MCP_TOKEN")] || null,
    });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return 0;
  }
  if (command === "project") {
    const url = take(argv, "--url");
    const desktopId = take(argv, "--desktop-id", "unknown");
    const desktopRoot = take(argv, "--desktop-root");
    const contextFile = take(argv, "--context-file");
    const principal = take(argv, "--principal");
    const tokenEnv = take(argv, "--token-env", "MYCELIUM_MCP_TOKEN");
    const vfs = take(argv, "--vfs", undefined);
    const root = take(argv, "--root", desktopRoot ? path.join(desktopRoot, "vfs") : null);
    const cas = take(argv, "--cas", null);
    const store = inferStore({ vfs, root, cas });
    const projection = await discoverMcp({ url, desktopId, principal, contextFile, tokenEnv });
    const receipt = projectMcp({ store, projection, desktopRoot });
    process.stdout.write(`${JSON.stringify(receipt, null, 2)}\n`);
    return 0;
  }
  fail("usage: mcp-projection.mjs discover|call|project [options]");
}

if (import.meta.url === `file://${process.argv[1]}`) {
  main().catch((error) => {
    process.stderr.write(`${JSON.stringify({ error: error.message, detail: error.detail || null }, null, 2)}\n`);
    process.exit(1);
  });
}
