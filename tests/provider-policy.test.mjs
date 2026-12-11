import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { evaluateEntitlement, evaluateUsage } from "../tools/provider-policy.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const codex = JSON.parse(fs.readFileSync(path.join(root, "profiles/codex.json"), "utf8"));
const claude = JSON.parse(fs.readFileSync(path.join(root, "profiles/claude.json"), "utf8"));
const opencode = JSON.parse(fs.readFileSync(path.join(root, "profiles/opencode.json"), "utf8"));
const theseus = JSON.parse(fs.readFileSync(path.join(root, "profiles/theseus.json"), "utf8"));

test("official Codex device login is allowed only on the official route", () => {
  const ok = evaluateEntitlement(codex, { desktop_id: "alpha", mode: "device-code", route: "official-cli" });
  assert.equal(ok.decision, "allow");
  assert.equal(ok.credential.kind, "official-cli-owned");
  assert.equal(ok.credential.exportable, false);
  assert.equal(ok.credential.replayable, false);
  assert.equal(ok.usage.normalized_only, true);
});

test("subscription inference via proxy or Loki is denied as private CLI token replay", () => {
  const bifrost = evaluateEntitlement(codex, { desktop_id: "alpha", mode: "device-code", route: "bifrost" });
  assert.equal(bifrost.decision, "deny");
  assert.ok(bifrost.reasons.includes("subscription_proxy_denied"));
  const loki = evaluateEntitlement(codex, { desktop_id: "alpha", mode: "device-code", route: "loki" });
  assert.equal(loki.decision, "deny");
  assert.ok(loki.reasons.includes("private_cli_token_replay"));
  const general = evaluateEntitlement(claude, { desktop_id: "alpha", mode: "official-login", route: "general-api" });
  assert.equal(general.decision, "deny");
  assert.ok(general.reasons.includes("subscription_general_api_denied"));
});

test("policy denies cross-Desktop, pooling, quota evasion, extraction and interception", () => {
  const cases = [
    [{ cross_desktop: true }, "cross_desktop_denied"],
    [{ cross_user_pooling: true }, "cross_user_pooling_denied"],
    [{ quota_bypass: true }, "quota_evasion_denied"],
    [{ token_extraction: true }, "token_extraction_denied"],
    [{ intercept_tls: true }, "tls_interception_denied"],
  ];
  for (const [requested, code] of cases) {
    const result = evaluateEntitlement(claude, { desktop_id: "alpha", mode: "official-login", requested });
    assert.equal(result.decision, "deny", code);
    assert.ok(result.reasons.includes(code), code);
  }
});

test("API-key and enterprise routes require separate billing and are not subscription proxies", () => {
  const api = evaluateEntitlement(claude, { desktop_id: "alpha", mode: "api-key", route: "api-key" });
  assert.equal(api.decision, "allow");
  assert.equal(api.credential.kind, "host-mediated");
  assert.equal(api.credential.exportable, false);
  const enterprise = evaluateEntitlement(codex, {
    desktop_id: "alpha",
    mode: "enterprise-access-token",
    route: "enterprise-access-token",
  });
  assert.equal(enterprise.decision, "allow");
  assert.equal(enterprise.credential.kind, "host-mediated");
});

test("SIWC app OAuth is a separate integration with explicit scopes", () => {
  const result = evaluateEntitlement(codex, { desktop_id: "alpha", mode: "siwc-app-oauth", route: "app-oauth" });
  assert.equal(result.decision, "allow");
  assert.equal(result.credential.kind, "app-owned-oauth");
  assert.equal(result.consent.separate, true);
  assert.ok(result.consent.texts.length > 0);
});

test("unknown provider, mode, route, or unsupported mode fail closed", () => {
  const fake = { ...codex, provider: "not-a-provider" };
  assert.equal(evaluateEntitlement(fake, { mode: "device-code" }).decision, "deny");
  assert.ok(evaluateEntitlement(fake, { mode: "device-code" }).reasons.includes("unknown_provider"));
  assert.ok(evaluateEntitlement(codex, { mode: "not-a-mode" }).reasons.includes("unknown_mode"));
  assert.ok(evaluateEntitlement(codex, { mode: "device-code", route: "not-a-route" }).reasons.includes("unknown_route"));
  const disabled = {
    ...codex,
    auth: { ...codex.auth, modes: { ...codex.auth.modes, "device-code": { ...codex.auth.modes["device-code"], supported: false } } },
  };
  assert.ok(evaluateEntitlement(disabled, { mode: "device-code" }).reasons.includes("unsupported_mode"));
});

test("OpenCode official, OpenCode Go and Bifrost host-handle routes are distinct", () => {
  const official = evaluateEntitlement(opencode, { desktop_id: "alpha", mode: "opencode-login", route: "official-cli" });
  assert.equal(official.decision, "allow");
  assert.equal(official.credential.kind, "official-cli-owned");
  const go = evaluateEntitlement(opencode, { desktop_id: "alpha", mode: "opencode-go", route: "opencode-go" });
  assert.equal(go.decision, "allow");
  const bifrost = evaluateEntitlement(opencode, { desktop_id: "alpha", mode: "bifrost-openai-compatible", route: "bifrost" });
  assert.equal(bifrost.decision, "allow");
  assert.equal(bifrost.credential.kind, "host-mediated");
  const loki = evaluateEntitlement(opencode, { desktop_id: "alpha", mode: "opencode-go", route: "loki" });
  assert.equal(loki.decision, "deny");
  assert.ok(loki.reasons.includes("private_cli_token_replay"));
  const wrongRoute = evaluateEntitlement(opencode, { desktop_id: "alpha", mode: "bifrost-openai-compatible", route: "official-cli" });
  assert.equal(wrongRoute.decision, "deny");
  assert.ok(wrongRoute.reasons.includes("route_mismatch"));
});

test("Theseus uses its existing native session boundary", () => {
  const result = evaluateEntitlement(theseus, { desktop_id: "alpha", mode: "theseus-session", route: "fleet-session" });
  assert.equal(result.decision, "allow");
  assert.equal(result.credential.kind, "fleet-owned");
  assert.equal(result.credential.exportable, false);
});

test("usage policy allows direct normalized accounting but rejects replay and bad records", () => {
  const direct = evaluateUsage({
    schema: "fpl.provider.usage.v1",
    provider: "openai",
    harness: "codex",
    desktop_id: "alpha",
    model: "gpt-6-sol",
    route: "direct",
    tokens: { input: 10, output: 2, cache_read: 0, cache_creation: 0 },
    cost_usd: 0.01,
    content: "omitted",
  }, codex);
  assert.equal(direct.allowed, true);
  assert.equal(direct.direct_connection, true);

  const loki = evaluateUsage({
    schema: "fpl.provider.usage.v1",
    provider: "openai",
    harness: "codex",
    desktop_id: "alpha",
    model: "gpt-6-sol",
    route: "loki",
    tokens: { input: 10, output: 2 },
    cost_usd: 0.01,
    content: "omitted",
  }, codex);
  assert.equal(loki.allowed, false);
  assert.ok(loki.reasons.includes("private_cli_token_replay"));

  const content = evaluateUsage({
    schema: "fpl.provider.usage.v1",
    provider: "openai",
    harness: "codex",
    desktop_id: "alpha",
    model: "gpt-6-sol",
    route: "direct",
    tokens: { input: 1, output: 1 },
    cost_usd: 0,
    content: "present",
  }, codex);
  assert.ok(content.reasons.includes("usage_content_present"));

  const huge = evaluateUsage({
    schema: "fpl.provider.usage.v1",
    provider: "openai",
    harness: "codex",
    desktop_id: "alpha",
    model: "gpt-6-sol",
    route: "direct",
    tokens: { input: 1e13, output: 1 },
    cost_usd: 0,
    content: "omitted",
  }, codex);
  assert.ok(huge.reasons.includes("usage_token_invalid"));
});
