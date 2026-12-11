#!/usr/bin/env node
/**
 * Deterministic disposable OpenAI-compatible fixture for the Loki connection
 * manager canary.
 *
 * This is an explicit fixture, used because no healthy DGX Spark text model was
 * discovered. It never contacts a provider, downloads a model, or spends money.
 * Request logs contain only method/path/status/model/streaming flags; no
 * prompt, response content, authorization value, or credential is logged.
 */
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";

const args = process.argv.slice(2);
function take(name, fallback = null) {
  const index = args.indexOf(name);
  if (index < 0) return fallback;
  return args[index + 1];
}
const port = Number(take("--port", "0"));
const portFile = take("--port-file");
const logFile = take("--log");
const requireKey = take("--require-key", "fixture-key");
const failMode = take("--fail-mode", "none");
const failCount = Number(take("--fail-count", "0"));
const modelId = take("--model", "mock/echo");
let failures = 0;

function log(row) {
  if (!logFile) return;
  fs.appendFileSync(logFile, `${JSON.stringify({
    at: new Date().toISOString(),
    ...row,
    authorization_present: Boolean(row.authorization_present),
    prompt_logged: false,
    credential_logged: false,
  })}\n`);
}

function send(res, status, body, headers = {}) {
  const data = typeof body === "string" ? body : `${JSON.stringify(body)}\n`;
  res.writeHead(status, {
    "content-type": "application/json",
    "content-length": Buffer.byteLength(data),
    ...headers,
  });
  res.end(data);
}

function sse(res, chunks) {
  res.writeHead(200, {
    "content-type": "text/event-stream",
    "cache-control": "no-cache",
    connection: "keep-alive",
  });
  for (const chunk of chunks) res.write(`data: ${JSON.stringify(chunk)}\n\n`);
  res.write("data: [DONE]\n\n");
  res.end();
}

function usage() {
  return { prompt_tokens: 12, completion_tokens: 3, total_tokens: 15 };
}

const server = http.createServer((req, res) => {
  const url = new URL(req.url, `http://${req.headers.host || "127.0.0.1"}`);
  const authorizationPresent = Boolean(req.headers.authorization);
  log({ method: req.method, path: url.pathname, authorization_present: authorizationPresent });

  if (req.method === "GET" && url.pathname === "/health") {
    log({ method: "GET", path: url.pathname, status: 200, authorization_present: authorizationPresent });
    return send(res, 200, { status: "ok", model: modelId, fixture: true });
  }

  if (requireKey) {
    const supplied = String(req.headers.authorization || "").replace(/^Bearer\s+/i, "");
    if (supplied !== requireKey) {
      log({ method: req.method, path: url.pathname, status: 401, authorization_present: authorizationPresent });
      return send(res, 401, { error: { message: "fixture key rejected", type: "authentication_error" } });
    }
  }

  if (failMode !== "none" && failures < failCount) {
    failures += 1;
    const status = failMode === "429" ? 429 : failMode === "503" ? 503 : 500;
    log({ method: req.method, path: url.pathname, status, authorization_present: authorizationPresent, injected_failure: true });
    return send(res, status, { error: { message: `fixture injected ${status}`, type: "fixture_failure" } });
  }

  if (req.method === "GET" && url.pathname === "/v1/models") {
    log({ method: "GET", path: url.pathname, status: 200, authorization_present: authorizationPresent });
    return send(res, 200, {
      object: "list",
      data: [{
        id: modelId,
        object: "model",
        owned_by: "fpl-fixture",
        context_length: 8192,
        max_output_tokens: 512,
        capabilities: ["chat"],
        yggdrasil: {
          runtime: "mock-runtime",
          desired: "running",
          up: true,
          served_model: {
            id: modelId,
            kind: "chat",
            family: "fixture",
            base_model: "fixture/mock",
            deployment_state: "active",
            owned_by: "fpl-fixture",
            upstream_id: modelId,
          },
        },
      }],
    });
  }

  if (req.method === "GET" && url.pathname === "/v1/umie/capabilities") {
    log({ method: "GET", path: url.pathname, status: 200, authorization_present: authorizationPresent });
    return send(res, 200, {
      runtime_id: "umie-fixture",
      models: [modelId],
      targets: [],
      devices: [],
      input_kinds: ["text"],
      output_kinds: ["text", "decision"],
      supports_streaming: false,
      supports_sessions: false,
      supports_batch: false,
    });
  }

  if (req.method === "GET" && url.pathname === "/node/status") {
    log({ method: "GET", path: url.pathname, status: 200, authorization_present: authorizationPresent });
    return send(res, 200, {
      node: { name: "fixture-node", tags: ["fixture", "no-gpu"] },
      hardware: {
        os: "linux",
        arch: "x86_64",
        accelerators: [{ name: "fixture-accelerator", vendor: "fixture", memory_bytes: 0, memory_kind: "unified", utilization_pct: 0 }],
        memory: { kind: "ram", total_bytes: 0, available_bytes: 0, used_bytes: 0 },
      },
      capabilities: { protocols: ["node-status.v1"], runtime_kinds: ["custom"], model_artifact_sources: ["http"], owner_policy: {}, legacy_local_runtimes: false },
      owner_policy: {},
      runtimes: [{
        name: "mock-runtime",
        kind: "custom",
        desired: "running",
        up: true,
        active_requests: 0,
        models: [modelId],
        served_models: [{ id: modelId, kind: "chat", family: "fixture", base_model: "fixture/mock", deployment_state: "active", owned_by: "fpl-fixture", upstream_id: modelId }],
        cache: { kv_cache_capacity_tokens: 8192, kv_cache_usage_ratio: 0, cached_sessions: 0 },
        observed_latency_ms: 0,
      }],
      dynamic_runtimes: null,
    });
  }

  if (req.method === "POST" && url.pathname === "/v1/chat/completions") {
    let body = "";
    req.on("data", (chunk) => { body += chunk; });
    req.on("end", () => {
      let payload = {};
      try { payload = JSON.parse(body || "{}"); } catch { /* fixture ignores malformed body */ }
      log({
        method: "POST",
        path: url.pathname,
        status: 200,
        authorization_present: authorizationPresent,
        model: payload.model || null,
        streaming: payload.stream === true,
      });
      if (payload.stream === true) {
        return sse(res, [
          {
            id: `chatcmpl-${crypto.randomUUID()}`,
            object: "chat.completion.chunk",
            model: payload.model || modelId,
            choices: [{ index: 0, delta: { content: "MOCK_OK" }, finish_reason: null }],
          },
          {
            id: `chatcmpl-${crypto.randomUUID()}`,
            object: "chat.completion.chunk",
            model: payload.model || modelId,
            choices: [{ index: 0, delta: {}, finish_reason: "stop" }],
            usage: usage(),
          },
        ]);
      }
      return send(res, 200, {
        id: `chatcmpl-${crypto.randomUUID()}`,
        object: "chat.completion",
        model: payload.model || modelId,
        choices: [{ index: 0, message: { role: "assistant", content: "MOCK_OK" }, finish_reason: "stop" }],
        usage: usage(),
      });
    });
    return;
  }

  if (req.method === "POST" && url.pathname === "/v1/messages") {
    let body = "";
    req.on("data", (chunk) => { body += chunk; });
    req.on("end", () => {
      let payload = {};
      try { payload = JSON.parse(body || "{}"); } catch { /* fixture ignores malformed body */ }
      log({ method: "POST", path: url.pathname, status: 200, authorization_present: authorizationPresent, model: payload.model || null });
      return send(res, 200, {
        id: `msg_${crypto.randomUUID()}`,
        type: "message",
        role: "assistant",
        model: payload.model || modelId,
        content: [{ type: "text", text: "MOCK_OK" }],
        stop_reason: "end_turn",
        usage: { input_tokens: 12, output_tokens: 3 },
      });
    });
    return;
  }

  if (req.method === "POST" && url.pathname === "/v1/systemone") {
    let body = "";
    req.on("data", (chunk) => { body += chunk; });
    req.on("end", () => {
      let payload = {};
      try { payload = JSON.parse(body || "{}"); } catch { /* fixture ignores malformed body */ }
      log({ method: "POST", path: url.pathname, status: 200, authorization_present: authorizationPresent, model: payload.model || null });
      return send(res, 200, {
        model: payload.model || modelId,
        answers: { fixture: { type: "choice", choice: "ok", probabilities: { ok: 1 }, confidence: 1 } },
        usage: { input_tokens: 12, output_tokens: 0 },
      });
    });
    return;
  }

  log({ method: req.method, path: url.pathname, status: 404, authorization_present: authorizationPresent });
  return send(res, 404, { error: { message: "not found", type: "not_found" } });
});

server.listen(port, "127.0.0.1", () => {
  const address = server.address();
  const info = { port: address.port, base_url: `http://127.0.0.1:${address.port}/v1`, fixture: true, model: modelId };
  if (portFile) fs.writeFileSync(portFile, `${JSON.stringify(info)}\n`);
  process.stdout.write(`${JSON.stringify(info)}\n`);
});

function shutdown() {
  server.close(() => process.exit(0));
}
process.on("SIGTERM", shutdown);
process.on("SIGINT", shutdown);
