import assert from "node:assert/strict";
import test from "node:test";
import { validateEndpoint } from "../tools/endpoint-trust.mjs";

const publicResolver = async () => [{ address: "104.18.2.1", family: 4 }];
const privateResolver = async () => [{ address: "10.0.0.8", family: 4 }];
const loopbackResolver = async () => [{ address: "127.0.0.1", family: 4 }];
const metadataResolver = async () => [{ address: "169.254.169.254", family: 4 }];
const mixedResolver = async () => [
  { address: "104.18.2.1", family: 4 },
  { address: "127.0.0.1", family: 4 },
];

test("external provider endpoints require HTTPS and public addresses", async () => {
  const ok = await validateEndpoint({
    url: "https://openrouter.ai/api/v1",
    kind: "external-api",
    resolver: publicResolver,
  });
  assert.equal(ok.allowed, true);
  assert.equal(ok.trust, "public");
  assert.equal(ok.addresses[0].address, "104.18.2.1");

  const http = await validateEndpoint({
    url: "http://openrouter.ai/api/v1",
    kind: "external-api",
    resolver: publicResolver,
  });
  assert.equal(http.allowed, false);
  assert.ok(http.reasons.includes("https_required"));

  const privateDns = await validateEndpoint({
    url: "https://api.example.com/v1",
    kind: "external-api",
    allowCustom: true,
    resolver: privateResolver,
  });
  assert.equal(privateDns.allowed, false);
  assert.ok(privateDns.reasons.includes("external_endpoint_resolves_private"));
});

test("custom external hosts need explicit authorization", async () => {
  const denied = await validateEndpoint({
    url: "https://api.example.com/v1",
    kind: "external-api",
    resolver: publicResolver,
  });
  assert.equal(denied.allowed, false);
  assert.ok(denied.reasons.includes("custom_endpoint_not_authorized"));
  const allowed = await validateEndpoint({
    url: "https://api.example.com/v1",
    kind: "external-api",
    allowCustom: true,
    resolver: publicResolver,
  });
  assert.equal(allowed.allowed, true);
});

test("self-hosted loopback and private endpoints are allowed over HTTP", async () => {
  const loopback = await validateEndpoint({
    url: "http://127.0.0.1:8096/v1",
    kind: "self-hosted",
    resolver: loopbackResolver,
  });
  assert.equal(loopback.allowed, true);
  assert.equal(loopback.trust, "loopback");

  const tailnet = await validateEndpoint({
    url: "http://100.108.9.93:8717/v1",
    kind: "self-hosted",
    resolver: async () => [{ address: "100.108.9.93", family: 4 }],
  });
  assert.equal(tailnet.allowed, true);
  assert.equal(tailnet.addresses[0].class, "shared");
});

test("metadata addresses, userinfo, fragments, and secret query parameters are denied", async () => {
  const metadata = await validateEndpoint({
    url: "http://169.254.169.254/latest/meta-data",
    kind: "self-hosted",
    resolver: metadataResolver,
  });
  assert.equal(metadata.allowed, false);
  assert.ok(metadata.reasons.includes("metadata_address"));

  const userinfo = await validateEndpoint({
    url: "https://key:secret@openrouter.ai/api/v1",
    kind: "external-api",
    resolver: publicResolver,
  });
  assert.equal(userinfo.allowed, false);
  assert.ok(userinfo.reasons.includes("userinfo_not_allowed"));

  const fragment = await validateEndpoint({
    url: "https://openrouter.ai/api/v1#token",
    kind: "external-api",
    resolver: publicResolver,
  });
  assert.equal(fragment.allowed, false);
  assert.ok(fragment.reasons.includes("fragment_not_allowed"));

  const query = await validateEndpoint({
    url: "https://openrouter.ai/api/v1?api_key=secret",
    kind: "external-api",
    resolver: publicResolver,
  });
  assert.equal(query.allowed, false);
  assert.ok(query.reasons.includes("secret_in_query"));
});

test("DNS answers containing any private address are rejected for external endpoints", async () => {
  const result = await validateEndpoint({
    url: "https://api.example.com/v1",
    kind: "external-api",
    allowCustom: true,
    resolver: mixedResolver,
  });
  assert.equal(result.allowed, false);
  assert.ok(result.reasons.includes("external_endpoint_resolves_private"));
});
