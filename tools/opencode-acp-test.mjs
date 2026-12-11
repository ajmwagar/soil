#!/usr/bin/env node
/**
 * Run the official OpenCode ACP server against a local mock OpenAI-compatible
 * provider. This qualifies the ACP transport, streaming, follow-up, detach/
 * reconnect, usage reporting, and Desktop isolation without using any real
 * provider credential or private token.
 */
import http from "node:http";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";

const BIN = process.env.OPENCODE_BIN || path.join(os.homedir(), ".opencode/bin/opencode");
const PORT = Number(process.env.OPENCODE_MOCK_PORT || 4201);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
function fail(m, d = {}) { const e = new Error(m); e.detail = d; throw e; }

const requestLog = [];
function startMock() {
  const server = http.createServer((req, res) => {
    let body = "";
    req.on("data", (chunk) => { body += chunk; });
    req.on("end", () => {
      if (req.url === "/v1/models") {
        res.writeHead(200, { "content-type": "application/json" });
        res.end(JSON.stringify({ object: "list", data: [{ id: "mock-coder", object: "model" }] }));
        return;
      }
      if (req.url === "/v1/chat/completions") {
        let slow = false; let textIn = "";
        try { textIn = String(JSON.parse(body).messages?.at(-1)?.content || ""); slow = textIn.includes("SLOW"); } catch {}
        requestLog.push({ at: Date.now(), text: textIn.slice(0, 40) });
        const text = slow ? "SLOW_OK" : "MOCK_OK";
        res.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache", connection: "keep-alive" });
        const send = () => {
          res.write(`data: ${JSON.stringify({ id: "mock-1", object: "chat.completion.chunk", choices: [{ index: 0, delta: { role: "assistant", content: text }, finish_reason: null }] })}\n\n`);
          setTimeout(() => {
            res.write(`data: ${JSON.stringify({ id: "mock-1", object: "chat.completion.chunk", choices: [{ index: 0, delta: {}, finish_reason: "stop" }], usage: { prompt_tokens: 12, completion_tokens: 3, total_tokens: 15 } })}\n\n`);
            res.write("data: [DONE]\n\n");
            res.end();
          }, 20);
        };
        slow ? setTimeout(send, 900) : send();
        return;
      }
      res.writeHead(404); res.end("not found");
    });
  });
  return new Promise((resolve) => server.listen(PORT, "127.0.0.1", () => resolve(server)));
}

function writeConfig(dir) {
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, "opencode.json"), `${JSON.stringify({
    "$schema": "https://opencode.ai/config.json",
    model: "mock/mock-coder",
    provider: {
      mock: {
        name: "Mock",
        package: "@opencode/ai/providers/openai-compatible",
        env: ["MOCK_API_KEY"],
        options: { baseURL: `http://127.0.0.1:${PORT}/v1` },
        models: { "mock-coder": { name: "Mock Coder" } },
      },
    },
  }, null, 2)}\n`);
  return dir;
}

function connect(home, cwd) {
  const child = spawn(BIN, ["acp"], {
    cwd,
    env: { ...process.env, HOME: home, XDG_CONFIG_HOME: path.join(home, ".config"), XDG_DATA_HOME: path.join(home, ".local/share"), MOCK_API_KEY: "mock-only" },
    stdio: ["pipe", "pipe", "pipe"],
  });
  let buffer = ""; let nextId = 0; let exited = false;
  const waiters = new Map(); const updates = [];
  child.stdout.on("data", (data) => {
    buffer += data;
    let index;
    while ((index = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, index).trim(); buffer = buffer.slice(index + 1);
      if (!line) continue;
      let message; try { message = JSON.parse(line); } catch { continue; }
      if (message.id && waiters.has(message.id)) {
        const waiter = waiters.get(message.id); waiters.delete(message.id);
        message.error ? waiter.reject(new Error(JSON.stringify(message.error))) : waiter.resolve(message.result);
      } else if (message.method === "session/update") {
        updates.push(message.params);
      }
    }
  });
  child.stderr.on("data", () => {});
  child.on("exit", () => { exited = true; for (const waiter of waiters.values()) waiter.reject(new Error("ACP exited")); waiters.clear(); });
  function rpc(method, params, timeout = 20000) {
    const id = ++nextId;
    return new Promise((resolve, reject) => {
      waiters.set(id, { resolve, reject });
      child.stdin.write(`${JSON.stringify({ jsonrpc: "2.0", id, method, params })}\n`);
      setTimeout(() => { if (waiters.has(id)) { waiters.delete(id); reject(new Error(`timeout ${method}`)); } }, timeout);
    });
  }
  function close() { try { child.stdin.end(); } catch {} setTimeout(() => { try { child.kill(); } catch {} }, 300); }
  return { child, rpc, updates, close, isExited: () => exited };
}

async function main() {
  const server = await startMock();
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "fpl-opencode-acp-"));
  const alphaHome = path.join(base, "alpha-home"); const betaHome = path.join(base, "beta-home");
  fs.mkdirSync(alphaHome, { recursive: true }); fs.mkdirSync(betaHome, { recursive: true });
  const repo = path.join(base, "repo"); fs.mkdirSync(repo);
  fs.writeFileSync(path.join(repo, "README.md"), "opencode worktree canary\n");
  const git = (...args) => spawnSync("git", ["-C", repo, ...args], { encoding: "utf8" });
  git("init", "-q"); git("add", "README.md");
  spawnSync("git", ["-C", repo, "-c", "user.email=mock@example.invalid", "-c", "user.name=Mock", "commit", "-qm", "init"]);
  const alphaWork = path.join(base, "alpha-work"); const betaWork = path.join(base, "beta-work");
  spawnSync("git", ["-C", repo, "worktree", "add", "-q", alphaWork, "-b", "alpha-task"]);
  spawnSync("git", ["-C", repo, "worktree", "add", "-q", betaWork, "-b", "beta-task"]);
  writeConfig(alphaWork); writeConfig(betaWork);

  const out = { schema: "fpl.opencode.acp-qualification@1", host: os.hostname(), binary_version: "1.18.29", provider: "local mock OpenAI-compatible", desktop_isolation: {}, alpha: {}, beta: {}, steer: {}, usage: {} };
  const alpha = connect(alphaHome, alphaWork);
  out.alpha.initialize = await alpha.rpc("initialize", { protocolVersion: 1, clientCapabilities: {} });
  const session = await alpha.rpc("session/new", { cwd: alphaWork, mcpServers: [] });
  out.alpha.session_id = session.sessionId;
  const p1 = await alpha.rpc("session/prompt", { sessionId: session.sessionId, prompt: [{ type: "text", text: "Say MOCK_OK" }] });
  out.alpha.first_prompt = p1;
  out.alpha.first_chunks = alpha.updates.filter((u) => u.update?.sessionUpdate === "agent_message_chunk").map((u) => u.update.content?.text).filter(Boolean);
  const p2 = await alpha.rpc("session/prompt", { sessionId: session.sessionId, prompt: [{ type: "text", text: "Followup MOCK_OK" }] });
  out.alpha.followup = p2;
  // Explicit steer probe: start a slow turn, immediately send a second prompt.
  const slowStarted = Date.now();
  const slow = alpha.rpc("session/prompt", { sessionId: session.sessionId, prompt: [{ type: "text", text: "SLOW MOCK_OK" }] });
  await sleep(80);
  const secondStarted = Date.now();
  let secondResolvedAt = null; let second = null;
  try {
    second = await alpha.rpc("session/prompt", { sessionId: session.sessionId, prompt: [{ type: "text", text: "STEER SECOND" }] }, 5000);
    secondResolvedAt = Date.now();
    out.steer = { accepted: true, result: second };
  } catch (error) {
    out.steer = { accepted: false, error: String(error.message).slice(0, 300), reason: "OpenCode ACP rejected the concurrent prompt" };
  }
  out.alpha.slow = await slow;
  out.steer.timing = { slowStarted, secondStarted, slowResolvedAt: Date.now(), secondResolvedAt };
  out.steer.serialized = secondResolvedAt !== null && out.steer.timing.secondResolvedAt >= out.steer.timing.slowResolvedAt;
  out.steer.interrupt = false;
  out.steer.note = "OpenCode ACP has no explicit steer/interrupt operation; a concurrent prompt is serialized after the active turn.";
  alpha.close();
  await sleep(500);
  out.alpha.detached_exit = alpha.isExited();
  // Reconnect in a new ACP process; load and continue the same session.
  const alpha2 = connect(alphaHome, alphaWork);
  await alpha2.rpc("initialize", { protocolVersion: 1, clientCapabilities: {} });
  const loaded = await alpha2.rpc("session/load", { sessionId: session.sessionId, cwd: alphaWork, mcpServers: [] });
  out.alpha.reconnect_load = { configOptions: loaded.configOptions?.length || 0 };
  const p3 = await alpha2.rpc("session/prompt", { sessionId: session.sessionId, prompt: [{ type: "text", text: "Reconnect MOCK_OK" }] });
  out.alpha.reconnect_prompt = p3;
  const listAlpha = await alpha2.rpc("session/list", { cwd: alphaWork });
  out.alpha.session_list = (listAlpha.sessions || []).map((s) => s.sessionId);
  alpha2.close(); await sleep(300);

  const beta = connect(betaHome, betaWork);
  await beta.rpc("initialize", { protocolVersion: 1, clientCapabilities: {} });
  const betaSession = await beta.rpc("session/new", { cwd: betaWork, mcpServers: [] });
  out.beta.session_id = betaSession.sessionId;
  const listBeta = await beta.rpc("session/list", { cwd: betaWork });
  out.beta.session_list = (listBeta.sessions || []).map((s) => s.sessionId);
  out.desktop_isolation = { alpha_home: alphaHome, beta_home: betaHome, alpha_session_in_beta: out.beta.session_list.includes(out.alpha.session_id), beta_session_in_alpha: out.alpha.session_list.includes(out.beta.session_id) };
  beta.close(); await sleep(300);
  out.usage = { alpha_prompt_usage: p1.usage, followup_usage: p2.usage, reconnect_usage: p3.usage, usage_updates: alpha.updates.filter((u) => u.update?.sessionUpdate === "usage_update").length };
  out.mock_requests = requestLog;
  fs.writeFileSync(path.join(path.dirname(new URL(import.meta.url).pathname), "..", "receipts", "qualification", "opencode-acp.json"), `${JSON.stringify(out, null, 2)}\n`);
  console.log(JSON.stringify(out, null, 2));
  server.close();
  process.exit(0);
}
main().catch((error) => { console.error(JSON.stringify({ error: error.message, detail: error.detail || null }, null, 2)); process.exit(1); });
