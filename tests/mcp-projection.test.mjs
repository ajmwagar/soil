import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import {
  MCP_PROJECTION_SCHEMA,
  callMcpTool,
  discoverMcp,
  projectMcp,
} from "../tools/mcp-projection.mjs";
import { createMemoryStore } from "../tools/vfs-store.mjs";

const PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGMAAQAABQABDQottAAAAABJRU5ErkJggg==";

function toolsList() {
  return {
    tools: [
      { name: "mcp.tool_list", description: "List tools", inputSchema: { type: "object" } },
      { name: "mcp.tool_call", description: "Call a tool", inputSchema: { type: "object" } },
      { name: "mcp.vfs", description: "Live image VFS shot", inputSchema: { type: "object" } },
      { name: "mcp.image.status", description: "Image status", inputSchema: { type: "object" } },
    ],
  };
}

function startServer() {
  const server = http.createServer((req, res) => {
    let body = "";
    req.on("data", (chunk) => { body += chunk; });
    req.on("end", () => {
      const request = JSON.parse(body || "{}");
      let result;
      if (request.method === "tools/list") result = toolsList();
      else if (request.method === "tools/call" && request.params?.name === "mcp.tool_list") {
        result = { tools: [{ name: "mcp.vfs", description: "Live image VFS shot" }] };
      } else if (request.method === "tools/call" && request.params?.name === "mcp.tool_call"
        && request.params?.arguments?.name === "mcp.vfs") {
        result = {
          content: [{ type: "image", mimeType: "image/png", data: PNG }],
          structuredContent: [137, 80, 78, 71],
          isError: false,
        };
      } else if (request.method === "tools/call" && request.params?.name === "mcp.image.status") {
        res.writeHead(200, { "content-type": "application/json" });
        res.end(JSON.stringify({ jsonrpc: "2.0", id: request.id, error: { code: -32009, message: "denied" } }));
        return;
      } else {
        result = {};
      }
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify({ jsonrpc: "2.0", id: request.id, result }));
    });
  });
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve(server)));
}

test("discovers the canonical tool catalog and scoped live-image wrappers", async () => {
  const server = await startServer();
  const port = server.address().port;
  try {
    const projection = await discoverMcp({
      url: `http://127.0.0.1:${port}/`,
      desktopId: "fpl",
      principal: "avery@fpl.dev",
      contextFile: null,
    });
    assert.equal(projection.schema, MCP_PROJECTION_SCHEMA);
    assert.equal(projection.desktop_id, "fpl");
    assert.equal(projection.grant.new_grant_created, false);
    assert.equal(projection.grant.blanket_grant, false);
    assert.equal(projection.catalog.live_image.scoped, true);
    assert.equal(projection.catalog.live_image.tool_list, "mcp.tool_list");
    assert.equal(projection.catalog.live_image.tool_call, "mcp.tool_call");
    assert.ok(projection.catalog.discoverable_tools.includes("mcp.vfs"));
    assert.match(projection.catalog.digest, /^sha256:[0-9a-f]{64}$/);
    assert.equal(JSON.stringify(projection).includes("Bearer "), false);
  } finally {
    server.close();
  }
});

test("tool_list/tool_call wrapper returns a bounded live image block", async () => {
  const server = await startServer();
  const port = server.address().port;
  try {
    const result = await callMcpTool({
      url: `http://127.0.0.1:${port}/`,
      name: "mcp.tool_call",
      arguments: { name: "mcp.vfs", arguments: {} },
    });
    assert.equal(result.status, "ok");
    assert.deepEqual(result.content_types, ["image"]);
    assert.equal(result.images.length, 1);
    assert.equal(result.images[0].mimeType, "image/png");
    assert.equal(result.images[0].bytes > 0, true);
    assert.match(result.images[0].sha256, /^[0-9a-f]{64}$/);
    assert.equal(result.content, "omitted");
  } finally {
    server.close();
  }
});

test("scoped denial is surfaced without inventing a grant", async () => {
  const server = await startServer();
  const port = server.address().port;
  try {
    await assert.rejects(
      callMcpTool({ url: `http://127.0.0.1:${port}/`, name: "mcp.image.status", arguments: { id: "b" } }),
      /denied/,
    );
  } finally {
    server.close();
  }
});

test("projects MCP config to Pi/OpenCode and catalog-only to other harnesses", async () => {
  const server = await startServer();
  const port = server.address().port;
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "mcp-projection-test."));
  const contextFile = path.join(root, "mcp-vfs.toml");
  fs.writeFileSync(contextFile, 'id = "mcp-vfs"\nprincipal_actor = "avery@fpl.dev"\ndesktop = "fpl"\n');
  try {
    const projection = await discoverMcp({
      url: `http://127.0.0.1:${port}/`,
      desktopId: "fpl",
      contextFile,
    });
    const store = createMemoryStore();
    const receipt = projectMcp({ store, projection, desktopRoot: path.join(root, "desktop") });
    assert.equal(receipt.harnesses.pi.mode, "config");
    assert.equal(receipt.harnesses.opencode.mode, "config");
    assert.equal(receipt.harnesses.codex.mode, "catalog-only");
    assert.match(receipt.harnesses.codex.reason, /fpl\.codex\.mcp-projection\.v1/);
    assert.equal(receipt.harnesses.codex.external_projection.commit, "ee37517");
    assert.equal(receipt.harnesses["claude-code"].mode, "catalog-only");
    assert.equal(receipt.harnesses.theseus.mode, "catalog-only");
    assert.equal(receipt.new_grant_created, false);
    assert.equal(receipt.blanket_grant, false);
    assert.deepEqual(receipt.secret_refs, []);
    const pi = store.get("mcp/projections/fpl/mcp-vfs.pi.json");
    assert.equal(pi.config.mcpServers["mcp-vfs"].type, "http");
    assert.equal(pi.grant.source, "existing Desktop context");
    assert.equal(pi.grant.new_grant_created, false);
    assert.equal(JSON.stringify(pi).includes("Bearer "), false);
    assert.ok(fs.existsSync(path.join(root, "desktop/home/pi/mcp.projected.json")));
    assert.ok(fs.existsSync(path.join(root, "desktop/home/opencode/mcp.projected.json")));
  } finally {
    server.close();
    fs.rmSync(root, { recursive: true, force: true });
  }
});
