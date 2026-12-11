#!/usr/bin/env node
// Disposable Bifrost model-listing fixture. No provider credential or paid call.
import http from "node:http";

const port = Number(process.env.CATALOG_FIXTURE_PORT || 48941);
const payload = {
  object: "list",
  data: [
    {
      id: "fpl/coder",
      name: "FPL Coder",
      capabilities: ["chat", "tools", "responses"],
      context_length: 262144,
      max_completion_tokens: 16384,
      yggdrasil: {
        hardware: { accelerator: "DGX Spark", memory_bytes: 137438953472 },
        placement: "dgx-spark-01",
        capacity: { active_requests: 1, max_in_flight: 4 },
        runtime: "vllm",
      },
    },
    {
      id: "fpl/local-chat",
      name: "Local Chat",
      capabilities: ["chat"],
      context_length: 32768,
      yggdrasil: {
        hardware: { accelerator: "Apple M1 Max", memory_bytes: 34359738368 },
        placement: "averys-mac-studio",
        capacity: { active_requests: 0, max_in_flight: 2 },
        runtime: "mlx",
      },
    },
    { id: "fpl/down", capabilities: ["chat"], up: false },
  ],
};
const server = http.createServer((req, res) => {
  if (req.method === "GET" && req.url === "/v1/models") {
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify(payload));
    return;
  }
  res.writeHead(404, { "content-type": "application/json" });
  res.end(JSON.stringify({ error: "not-found" }));
});
server.listen(port, "127.0.0.1", () => {
  process.stdout.write(`${JSON.stringify({ schema: "fpl.catalog-bifrost-fixture.started@1", port })}\n`);
});
process.on("SIGTERM", () => server.close(() => process.exit(0)));
