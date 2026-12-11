#!/usr/bin/env node
/**
 * Bounded HTTP client for validated inference endpoints.
 *
 * The client pins DNS to the addresses returned by endpoint-trust, does not
 * follow redirects, and caps response bytes. It returns only status/headers/
 * parsed body/latency; callers must never log request headers.
 */
import http from "node:http";
import https from "node:https";
import { URL } from "node:url";

const DEFAULT_TIMEOUT_MS = 15_000;
const DEFAULT_MAX_BYTES = 2 * 1024 * 1024;

function fail(message, detail = {}) {
  const error = new Error(message);
  error.detail = detail;
  throw error;
}

function pinnedLookup(trusted) {
  const addresses = trusted?.addresses || [];
  if (addresses.length === 0) return undefined;
  return (hostname, options, callback) => {
    const family = typeof options === "number" ? options : options?.family;
    const choice = addresses.find((entry) => !family || entry.family === family) || addresses[0];
    if (typeof options === "object" && options?.all) {
      callback(null, addresses.map((entry) => ({ address: entry.address, family: entry.family })));
      return;
    }
    callback(null, choice.address, choice.family);
  };
}

export function requestJson({
  url,
  method = "GET",
  headers = {},
  body = null,
  timeoutMs = DEFAULT_TIMEOUT_MS,
  maxBytes = DEFAULT_MAX_BYTES,
  trusted = null,
  fetchImpl = null,
} = {}) {
  if (fetchImpl) {
    return fetchImpl({ url, method, headers, body, timeoutMs, maxBytes, trusted });
  }
  const parsed = new URL(url);
  const transport = parsed.protocol === "https:" ? https : parsed.protocol === "http:" ? http : null;
  if (!transport) fail(`unsupported protocol: ${parsed.protocol}`);
  const payload = body === null || body === undefined ? null : Buffer.from(JSON.stringify(body));
  const requestHeaders = { accept: "application/json", ...headers };
  if (payload) {
    requestHeaders["content-type"] = requestHeaders["content-type"] || "application/json";
    requestHeaders["content-length"] = String(payload.length);
  }
  const started = process.hrtime.bigint();
  return new Promise((resolve, reject) => {
    const request = transport.request(
      {
        protocol: parsed.protocol,
        hostname: parsed.hostname,
        port: parsed.port || undefined,
        path: `${parsed.pathname || "/"}${parsed.search || ""}`,
        method,
        headers: requestHeaders,
        lookup: pinnedLookup(trusted),
        timeout: timeoutMs,
      },
      (response) => {
        const chunks = [];
        let size = 0;
        response.on("data", (chunk) => {
          size += chunk.length;
          if (size > maxBytes) {
            request.destroy(new Error("response too large"));
            return;
          }
          chunks.push(chunk);
        });
        response.on("end", () => {
          const latencyMs = Number(process.hrtime.bigint() - started) / 1e6;
          const text = Buffer.concat(chunks).toString("utf8");
          let parsedBody = null;
          try {
            parsedBody = text ? JSON.parse(text) : null;
          } catch {
            parsedBody = null;
          }
          resolve({
            status: response.statusCode || 0,
            headers: response.headers,
            body: parsedBody,
            text,
            bytes: size,
            latency_ms: Math.round(latencyMs * 1000) / 1000,
          });
        });
      },
    );
    request.on("timeout", () => request.destroy(new Error("request timed out")));
    request.on("error", reject);
    if (payload) request.write(payload);
    request.end();
  });
}

export function assertNoRedirect(result) {
  if (result.status >= 300 && result.status < 400) {
    fail("redirect refused", { status: result.status, location: result.headers?.location || null });
  }
}
