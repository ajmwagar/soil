import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  getConsentRequest,
  getStatus,
  grantConsent,
  loadProfile,
  refreshConsent,
  requestConsent,
  revokeConsent,
} from "../tools/harness-account.mjs";
import { createMemoryStore } from "../tools/vfs-store.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const codex = JSON.parse(fs.readFileSync(path.join(root, "profiles/codex.json"), "utf8"));
const claude = JSON.parse(fs.readFileSync(path.join(root, "profiles/claude.json"), "utf8"));

function profile(store, name = "codex") {
  return loadProfile({ store, harness: name, desktopId: "alpha", profileFile: path.join(root, `profiles/${name === "claude-code" ? "claude" : name}.json`) });
}

test("consent is a request, not an execution, and carries no provider token", () => {
  const store = createMemoryStore();
  const request = requestConsent({ store, profile: codex, desktopId: "alpha", now: 1000 });
  assert.equal(request.schema, "fpl.provider.consent-request.v1");
  assert.equal(request.status, "pending");
  assert.equal(request.executed, false);
  assert.equal(request.login_executed, false);
  assert.match(request.payload_digest, /^sha256:[0-9a-f]{64}$/);
  assert.equal(request.entitlement.decision, "allow");
  assert.equal(request.entitlement.credential.kind, "official-cli-owned");
  const stored = store.get(`harnesses/codex/consent/${request.request_id}.json`);
  assert.equal(stored.request_id, request.request_id);
  assert.equal(JSON.stringify(stored).includes("access_token"), false);
  assert.equal(JSON.stringify(stored).includes("refresh_token"), false);
  assert.equal(stored.entitlement.credential.kind, "official-cli-owned");
});

test("grant writes an opaque, expiring, non-exportable handle in the shared account path", () => {
  const store = createMemoryStore();
  const request = requestConsent({ store, profile: codex, desktopId: "alpha", requestedScope: "session", now: 1000 });
  const grant = grantConsent({
    store,
    profile: codex,
    request,
    decision: "allow-session",
    grantedBy: "user:alice",
    now: 2000,
  });
  assert.equal(grant.allowed, true);
  assert.equal(grant.executed, false);
  const account = store.get("harnesses/codex/account.json");
  assert.equal(account.schema, "fpl.managed-harness.account@1");
  assert.equal(account.status, "granted");
  assert.match(account.credential.handle, /^oph_[A-Za-z0-9_-]{40,}$/);
  assert.equal(account.credential.provider_token, false);
  assert.equal(account.credential.exportable, false);
  assert.equal(account.credential.replayable, false);
  assert.equal(account.credential.handle_is_secret, false);
  assert.equal(account.consent.scope, "session");
  assert.equal(account.consent.granted_by, "user:alice");
  assert.equal(account.entitlement.credential.kind, "official-cli-owned");
  assert.equal(account.entitlement.restrictions.cross_desktop, false);

  const status = getStatus({ store, harness: "codex", now: 3000 });
  assert.equal(status.status, "granted");
  assert.equal(status.provider_token_present, false);
  assert.ok(status.remaining_ms > 0);
});

test("status, refresh and revoke are shared across harnesses and preserve user work", () => {
  const store = createMemoryStore({ "user/work/notes.md": "do not delete" });
  const codexRequest = requestConsent({ store, profile: codex, desktopId: "alpha", now: 1000 });
  grantConsent({ store, profile: codex, request: codexRequest, decision: "allow-persistent", now: 2000 });
  const claudeRequest = requestConsent({ store, profile: claude, desktopId: "alpha", now: 1000 });
  grantConsent({ store, profile: claude, request: claudeRequest, decision: "allow-session", now: 2000 });

  assert.equal(getStatus({ store, harness: "codex", now: 3000 }).status, "granted");
  assert.equal(getStatus({ store, harness: "claude-code", now: 3000 }).status, "granted");

  const refreshed = refreshConsent({ store, profile: codex, now: 4000 });
  assert.equal(refreshed.status, "granted");
  assert.equal(refreshed.provider_token_refreshed, false);

  const revoked = revokeConsent({ store, harness: "codex", reason: "test revoke", now: 5000 });
  assert.equal(revoked.status, "revoked");
  assert.equal(revoked.credential_removed, true);
  assert.equal(revoked.provider_logout_executed, false);
  assert.equal(revoked.home_retained, true);
  assert.equal(revoked.user_work_untouched, true);
  assert.equal(getStatus({ store, harness: "codex", now: 6000 }).status, "revoked");
  assert.equal(getStatus({ store, harness: "claude-code", now: 6000 }).status, "granted");
  assert.equal(store.get("user/work/notes.md"), "do not delete");
  assert.equal(store.get("harnesses/codex/account.json").credential, null);
});

test("policy denies malicious consent requests before creating a pending prompt", () => {
  const store = createMemoryStore();
  const replay = requestConsent({ store, profile: codex, desktopId: "alpha", route: "loki", now: 1000 });
  assert.equal(replay.decision, "deny");
  assert.equal(replay.request_id, null);
  assert.ok(replay.entitlement.reasons.includes("private_cli_token_replay"));
  assert.equal(store.get("harnesses/codex/consent/undefined.json"), null);

  const pooling = requestConsent({
    store,
    profile: claude,
    desktopId: "alpha",
    requested: { cross_user_pooling: true, quota_bypass: true },
    now: 1000,
  });
  assert.equal(pooling.decision, "deny");
  assert.ok(pooling.entitlement.reasons.includes("cross_user_pooling_denied"));
  assert.ok(pooling.entitlement.reasons.includes("quota_evasion_denied"));
});

test("expired consent cannot become a grant", () => {
  const store = createMemoryStore();
  const request = requestConsent({ store, profile: codex, desktopId: "alpha", requestedScope: "once", now: 1000 });
  const result = grantConsent({
    store,
    profile: codex,
    request,
    decision: "allow-once",
    now: 1000 + (15 * 60 * 1000) + 1,
  });
  assert.equal(result.decision, "expired");
  assert.equal(result.allowed, false);
  assert.equal(store.get("harnesses/codex/account.json"), null);
});

test("revoke without an account is idempotent and does not invent state", () => {
  const store = createMemoryStore();
  const result = revokeConsent({ store, harness: "codex", now: 1000 });
  assert.equal(result.status, "unauthenticated");
  assert.equal(result.credential_removed, false);
});

test("profile lookup uses the installed registry path, not a second registry", () => {
  const store = createMemoryStore({ "harnesses/codex.json": { ...codex, desktop_id: "alpha" } });
  const loaded = loadProfile({ store, harness: "codex", desktopId: "alpha" });
  assert.equal(loaded.harness, "codex");
  assert.equal(loaded.desktop_id, "alpha");
});
