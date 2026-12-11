#!/usr/bin/env node
/**
 * Shared managed-harness account lifecycle.
 *
 * One implementation of consent -> status -> revoke -> refresh for every
 * harness. The harness profile remains the registry of record; this module adds
 * a per-Desktop account record, an opaque local handle, and policy checks.
 *
 * It never runs a provider login, never reads a provider credential store, and
 * never stores a provider token. A "credential handle" is an FPL correlation id
 * with a purpose, scope, and expiry. It is not usable as an Anthropic/OpenAI
 * token and cannot be exported or replayed.
 *
 * The consent record is shaped to lower into the host `soil-consent` broker and
 * the handle is shaped to lower into `soil:creds@1.0.0` (Geode). The disposable
 * canary uses the local VFS store instead of a live host socket.
 */
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { canonicalJson, evaluateEntitlement, POLICY_SCHEMA } from "./provider-policy.mjs";
import { inferStore } from "./store-select.mjs";
import { ingestNormalized, ingestToStore, normalizeFor, prepareBatch } from "./usage-ingest.mjs";

export const ACCOUNT_SCHEMA = "fpl.managed-harness.account@1";
export const CONSENT_SCHEMA = "fpl.provider.consent-request.v1";
export const GRANT_SCHEMA = "fpl.provider.consent-grant.v1";
export const STATUS_SCHEMA = "fpl.provider.status.v1";
export const REVOKE_SCHEMA = "fpl.provider.revoke.v1";
export const REFRESH_SCHEMA = "fpl.provider.refresh@1";

const SCOPES = {
  once: 15 * 60 * 1000,
  session: 8 * 60 * 60 * 1000,
  persistent: 30 * 24 * 60 * 60 * 1000,
};

function fail(message, detail = {}) {
  const error = new Error(message);
  error.detail = detail;
  throw error;
}

function sha256(value) {
  return crypto.createHash("sha256").update(value).digest("hex");
}

function nowMs(value) {
  if (value === undefined || value === null) return Date.now();
  const ms = typeof value === "number" ? value : Date.parse(value);
  if (!Number.isFinite(ms)) fail("invalid now value", { value });
  return ms;
}

function iso(ms) {
  return new Date(ms).toISOString();
}

function accountPath(harness) {
  return `harnesses/${harness}/account.json`;
}

function consentPath(harness, requestId) {
  return `harnesses/${harness}/consent/${requestId}.json`;
}

function auditPath(harness, atMs, id) {
  return `harnesses/${harness}/audit/${iso(atMs).replace(/[:.]/g, "-")}-${id}.json`;
}

function profilePath(harness) {
  return `harnesses/${harness}.json`;
}

function installPath(desktopId, harness) {
  return `spores/installs/${desktopId}/${harness}.json`;
}

export function loadProfile({ store, harness, desktopId, profileFile = null }) {
  let profile = null;
  if (profileFile) {
    profile = JSON.parse(fs.readFileSync(profileFile, "utf8"));
  } else if (store) {
    profile = store.get(profilePath(harness)) || store.get(installPath(desktopId, harness));
  }
  if (!profile) fail(`no profile for ${harness || "unknown"}`, { harness, desktopId });
  if (desktopId && !profile.desktop_id) profile.desktop_id = desktopId;
  if (!profile.harness) fail("profile has no harness");
  return profile;
}

function writeAudit(store, harness, action, payload, atMs) {
  const id = crypto.randomUUID();
  store.put(auditPath(harness, atMs, id), {
    schema: "fpl.managed-harness.audit@1",
    action,
    at: iso(atMs),
    harness,
    payload,
  });
}

function scopeFor(decision, requestedScope) {
  if (decision === "allow-once") return "once";
  if (decision === "allow-session") return "session";
  if (decision === "allow-persistent") return "persistent";
  if (decision === "allow") return requestedScope || "once";
  return null;
}

function scopesFor(profile, mode, route) {
  const scopes = [`provider:${profile.provider}`, `harness:${profile.harness}`, `mode:${mode}`, `route:${route}`];
  for (const scope of profile.auth?.modes?.[mode]?.scopes || []) scopes.push(`oauth:${scope}`);
  return scopes;
}

export function requestConsent({
  store,
  profile,
  desktopId,
  mode = null,
  route = null,
  requested = {},
  requestedScope = "once",
  now = Date.now(),
} = {}) {
  if (!store) fail("store is required");
  if (!profile) fail("profile is required");
  if (!SCOPES[requestedScope]) fail(`unknown consent scope: ${requestedScope}`);
  const at = nowMs(now);
  const modeName = mode || profile.auth?.default;
  const entitlement = evaluateEntitlement(profile, {
    desktop_id: desktopId || profile.desktop_id,
    mode: modeName,
    route,
    requested,
  });
  if (!entitlement.allowed) {
    return {
      schema: CONSENT_SCHEMA,
      request_id: null,
      desktop_id: desktopId || profile.desktop_id,
      harness: profile.harness,
      provider: profile.provider,
      mode: modeName,
      route: entitlement.route,
      action: `${profile.harness}.${modeName}.${entitlement.route}`,
      decision: "deny",
      status: "denied",
      executed: false,
      entitlement,
      reason: "provider entitlement policy denied the request; no consent prompt was created",
      at: iso(at),
    };
  }

  const modeRecord = profile.auth.modes[modeName];
  const requestId = `consent-${crypto.randomUUID()}`;
  const payload = {
    profile: {
      schema: profile.schema,
      harness: profile.harness,
      provider: profile.provider,
      package: profile.package,
      auth_mode: {
        name: modeName,
        supported: modeRecord.supported,
        separate_billing: modeRecord.separate_billing === true,
        separate_integration: modeRecord.separate_integration === true,
        scopes: modeRecord.scopes || null,
        token_material: modeRecord.token_material,
      },
      inference: profile.inference,
      usage: profile.usage,
    },
    desktop_id: desktopId || profile.desktop_id,
    mode: modeName,
    route: entitlement.route,
    requested,
    requested_scope: requestedScope,
  };
  const request = {
    schema: CONSENT_SCHEMA,
    request_id: requestId,
    desktop_id: desktopId || profile.desktop_id,
    harness: profile.harness,
    provider: profile.provider,
    mode: modeName,
    route: entitlement.route,
    action: `${profile.harness}.${modeName}.${entitlement.route}`,
    payload_digest: `sha256:${sha256(canonicalJson(payload))}`,
    requested_scope: requestedScope,
    scopes: scopesFor(profile, modeName, entitlement.route),
    effects: ["external"],
    resources: [`desktop:${desktopId || profile.desktop_id}`, `harness:${profile.harness}`],
    consent: entitlement.consent,
    token_material: modeRecord.token_material,
    entitlement,
    decision: "pending",
    status: "pending",
    created_at: iso(at),
    expires_at_ms: at + SCOPES[requestedScope],
    expires_at: iso(at + SCOPES[requestedScope]),
    executed: false,
    login_executed: false,
    provider_command: modeRecord.command || null,
    reason: "awaiting explicit user decision; no login was attempted",
  };
  store.put(consentPath(profile.harness, requestId), request);
  writeAudit(store, profile.harness, "consent-requested", {
    request_id: requestId,
    action: request.action,
    payload_digest: request.payload_digest,
    decision: entitlement.decision,
  }, at);
  return request;
}

export function getConsentRequest({ store, harness, requestId }) {
  const request = store.get(consentPath(harness, requestId));
  if (!request) fail(`consent request not found: ${requestId}`, { harness, requestId });
  return request;
}

export function grantConsent({
  store,
  profile,
  request,
  decision = "allow",
  grantedBy = "desktop-user",
  now = Date.now(),
} = {}) {
  if (!store) fail("store is required");
  if (!profile) fail("profile is required");
  if (!request) fail("consent request is required");
  const at = nowMs(now);
  const allowed = String(decision).startsWith("allow");
  const scope = scopeFor(decision, request.requested_scope);
  if (allowed && !scope) fail(`unknown consent decision: ${decision}`);

  const entitlement = evaluateEntitlement(profile, {
    desktop_id: request.desktop_id,
    mode: request.mode,
    route: request.route,
    requested: {},
  });
  const requestPath = consentPath(request.harness, request.request_id);

  if (request.status !== "pending") {
    fail(`consent request is ${request.status}`, { request_id: request.request_id });
  }
  if (at > Number(request.expires_at_ms)) {
    const expired = { ...request, status: "expired", decided_at: iso(at), executed: false };
    store.put(requestPath, expired);
    return { schema: GRANT_SCHEMA, decision: "expired", allowed: false, request: expired, executed: false };
  }
  if (!entitlement.allowed) {
    const denied = {
      ...request,
      status: "denied",
      decided_at: iso(at),
      decision: "deny",
      entitlement,
      executed: false,
      reason: "provider entitlement policy denied at grant time",
    };
    store.put(requestPath, denied);
    writeAudit(store, request.harness, "consent-denied-at-grant", {
      request_id: request.request_id,
      reasons: entitlement.reasons,
    }, at);
    return { schema: GRANT_SCHEMA, decision: "deny", allowed: false, request: denied, executed: false };
  }

  if (!allowed) {
    const denied = {
      ...request,
      status: "denied",
      decided_at: iso(at),
      decision: "deny",
      decided_by: grantedBy,
      entitlement,
      executed: false,
    };
    store.put(requestPath, denied);
    writeAudit(store, request.harness, "consent-denied", {
      request_id: request.request_id,
      decided_by: grantedBy,
    }, at);
    return { schema: GRANT_SCHEMA, decision: "deny", allowed: false, request: denied, executed: false };
  }

  const expiresAt = at + SCOPES[scope];
  const handle = `oph_${crypto.randomBytes(32).toString("base64url")}`;
  const account = {
    schema: ACCOUNT_SCHEMA,
    desktop_id: request.desktop_id,
    harness: profile.harness,
    provider: profile.provider,
    status: "granted",
    mode: request.mode,
    route: request.route,
    entitlement: {
      schema: POLICY_SCHEMA,
      decision: entitlement.decision,
      reasons: entitlement.reasons,
      credential: entitlement.credential,
      restrictions: entitlement.restrictions,
      usage: entitlement.usage,
      checked_at: iso(at),
    },
    consent: {
      request_id: request.request_id,
      action: request.action,
      scope,
      granted_at: iso(at),
      expires_at_ms: expiresAt,
      expires_at: iso(expiresAt),
      granted_by: grantedBy,
      payload_digest: request.payload_digest,
      status: "granted",
    },
    credential: {
      handle,
      kind: entitlement.credential.kind,
      purpose: `${profile.harness}:${request.mode}:${request.route}`,
      scope,
      expires_at_ms: expiresAt,
      expires_at: iso(expiresAt),
      exportable: false,
      replayable: false,
      provider_token: false,
      handle_is_secret: false,
    },
    created_at: iso(at),
    updated_at: iso(at),
  };
  store.put(accountPath(profile.harness), account);
  store.put(requestPath, {
    ...request,
    status: "granted",
    decided_at: iso(at),
    decided_by: grantedBy,
    decision: scope === "once" ? "allow-once" : scope === "session" ? "allow-session" : "allow-persistent",
    executed: false,
    credential_handle_kind: entitlement.credential.kind,
  });
  writeAudit(store, profile.harness, "consent-granted", {
    request_id: request.request_id,
    scope,
    granted_by: grantedBy,
    credential_kind: entitlement.credential.kind,
    provider_token: false,
  }, at);
  return { schema: GRANT_SCHEMA, decision: "allow", allowed: true, account, executed: false };
}

export function getStatus({ store, harness, desktopId = null, now = Date.now() } = {}) {
  if (!store) fail("store is required");
  const at = nowMs(now);
  const account = store.get(accountPath(harness));
  if (!account) {
    return {
      schema: STATUS_SCHEMA,
      desktop_id: desktopId,
      harness,
      status: "unauthenticated",
      credential: null,
      provider_token_present: false,
      at: iso(at),
    };
  }
  let status = "granted";
  if (account.revoked_at) status = "revoked";
  else if (Number(account.credential?.expires_at_ms || 0) <= at) status = "expired";
  else if (account.entitlement?.decision !== "allow") status = "denied";
  if (status !== account.status) {
    account.status = status;
    account.updated_at = iso(at);
    store.put(accountPath(harness), account);
  }
  return {
    schema: STATUS_SCHEMA,
    desktop_id: desktopId || account.desktop_id,
    harness,
    status,
    account,
    credential: status === "granted" ? account.credential : null,
    remaining_ms: status === "granted" ? Number(account.credential.expires_at_ms) - at : 0,
    provider_token_present: false,
    at: iso(at),
  };
}

export function revokeConsent({
  store,
  harness,
  reason = "user revoked",
  revokedBy = "desktop-user",
  now = Date.now(),
} = {}) {
  if (!store) fail("store is required");
  const at = nowMs(now);
  const account = store.get(accountPath(harness));
  if (!account) {
    return {
      schema: REVOKE_SCHEMA,
      harness,
      status: "unauthenticated",
      credential_removed: false,
      provider_logout_executed: false,
      home_retained: true,
      profile_retained: true,
      user_work_untouched: true,
      at: iso(at),
    };
  }
  const credentialRemoved = Boolean(account.credential);
  const updated = {
    ...account,
    status: "revoked",
    credential: null,
    consent: account.consent ? { ...account.consent, status: "revoked" } : null,
    revoked_at: iso(at),
    revoke_reason: reason,
    revoked_by: revokedBy,
    updated_at: iso(at),
  };
  store.put(accountPath(harness), updated);
  writeAudit(store, harness, "credential-revoked", {
    reason,
    revoked_by: revokedBy,
    credential_removed: credentialRemoved,
    provider_logout_executed: false,
  }, at);
  return {
    schema: REVOKE_SCHEMA,
    harness,
    desktop_id: updated.desktop_id,
    status: "revoked",
    credential_removed: credentialRemoved,
    provider_logout_executed: false,
    provider_logout_note: "use the official harness logout command with explicit user authorization",
    home_retained: true,
    profile_retained: true,
    user_work_untouched: true,
    at: iso(at),
  };
}

export function refreshConsent({
  store,
  profile,
  harness = null,
  now = Date.now(),
} = {}) {
  if (!store) fail("store is required");
  const at = nowMs(now);
  const name = harness || profile?.harness;
  const account = store.get(accountPath(name));
  if (!account) fail(`no account for ${name}`);
  if (account.revoked_at) {
    return { schema: REFRESH_SCHEMA, harness: name, status: "revoked", refreshed: false, provider_token_refreshed: false, at: iso(at) };
  }
  const effectiveProfile = profile || loadProfile({ store, harness: name, desktopId: account.desktop_id });
  const entitlement = evaluateEntitlement(effectiveProfile, {
    desktop_id: account.desktop_id,
    mode: account.mode,
    route: account.route,
    requested: {},
  });
  if (!entitlement.allowed) {
    return {
      schema: REFRESH_SCHEMA,
      harness: name,
      status: "denied",
      refreshed: false,
      provider_token_refreshed: false,
      reasons: entitlement.reasons,
      at: iso(at),
    };
  }
  const updated = {
    ...account,
    entitlement: {
      ...account.entitlement,
      decision: entitlement.decision,
      reasons: entitlement.reasons,
      checked_at: iso(at),
    },
    updated_at: iso(at),
  };
  store.put(accountPath(name), updated);
  writeAudit(store, name, "entitlement-refreshed", {
    decision: entitlement.decision,
    provider_token_refreshed: false,
  }, at);
  return {
    schema: REFRESH_SCHEMA,
    harness: name,
    status: "granted",
    refreshed: true,
    provider_token_refreshed: false,
    note: "this re-checks FPL entitlement; it never refreshes or reads a provider token",
    entitlement,
    at: iso(at),
  };
}

export function ingestUsage({
  store,
  profile,
  payload,
  kind = "codex",
  desktopId = null,
  route = "direct",
  mode = null,
  now = new Date().toISOString(),
} = {}) {
  if (!store) fail("store is required");
  if (!profile) fail("profile is required");
  const records = kind === "normalized"
    ? payload
    : normalizeFor(kind, payload, { desktop_id: desktopId, route });
  const batch = prepareBatch(records, {
    profile,
    desktop_id: desktopId || profile.desktop_id || "unknown",
    mode,
    now,
  });
  return ingestToStore(store, batch);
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

function parseRequested(value) {
  if (!value) return {};
  try {
    const parsed = JSON.parse(value);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) fail("--requested must be a JSON object");
    return parsed;
  } catch (error) {
    if (error.detail) throw error;
    fail("--requested is not valid JSON", { value });
  }
}

export function main(argv = process.argv.slice(2)) {
  const command = argv.shift();
  const allowed = ["entitlement", "consent", "grant", "status", "revoke", "refresh", "ingest"];
  if (!allowed.includes(command)) {
    fail(`usage: harness-account.mjs ${allowed.join("|")} [options]`, { command });
  }
  const desktopId = take(argv, "--desktop-id", "unknown");
  const desktopRoot = take(argv, "--desktop-root");
  const root = take(argv, "--root", desktopRoot ? path.join(desktopRoot, "vfs") : null);
  const vfs = take(argv, "--vfs", undefined);
  const cas = take(argv, "--cas", null);
  const profileFile = take(argv, "--profile");
  let harness = take(argv, "--harness");
  const store = inferStore({ vfs, root, cas });

  let profile = null;
  if (profileFile) profile = loadProfile({ profileFile, desktopId });
  else if (harness && command !== "status" && command !== "revoke") {
    profile = loadProfile({ store, harness, desktopId });
  }
  if (profile) harness = profile.harness;

  if (command === "entitlement") {
    const mode = take(argv, "--mode", null);
    const route = take(argv, "--route", null);
    const requested = parseRequested(take(argv, "--requested"));
    const result = evaluateEntitlement(profile, { desktop_id: desktopId, mode, route, requested });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return result.allowed ? 0 : 3;
  }

  if (command === "consent") {
    const mode = take(argv, "--mode", null);
    const route = take(argv, "--route", null);
    const requested = parseRequested(take(argv, "--requested"));
    const requestedScope = take(argv, "--scope", "once");
    const request = requestConsent({
      store,
      profile,
      desktopId,
      mode,
      route,
      requested,
      requestedScope,
      now: take(argv, "--now", Date.now()),
    });
    process.stdout.write(`${JSON.stringify(request, null, 2)}\n`);
    return request.request_id ? 0 : 3;
  }

  if (command === "grant") {
    const requestId = take(argv, "--request");
    const request = getConsentRequest({ store, harness, requestId });
    const grantProfile = profile || loadProfile({ store, harness, desktopId: request.desktop_id });
    const result = grantConsent({
      store,
      profile: grantProfile,
      request,
      decision: take(argv, "--decision", "allow"),
      grantedBy: take(argv, "--granted-by", "desktop-user"),
      now: take(argv, "--now", Date.now()),
    });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return result.allowed ? 0 : 3;
  }

  if (command === "status") {
    const result = getStatus({ store, harness, desktopId, now: take(argv, "--now", Date.now()) });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return 0;
  }

  if (command === "revoke") {
    const result = revokeConsent({
      store,
      harness,
      reason: take(argv, "--reason", "user revoked"),
      revokedBy: take(argv, "--revoked-by", "desktop-user"),
      now: take(argv, "--now", Date.now()),
    });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return 0;
  }

  if (command === "refresh") {
    const result = refreshConsent({
      store,
      profile,
      harness,
      now: take(argv, "--now", Date.now()),
    });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return result.status === "granted" ? 0 : 3;
  }

  if (command === "ingest") {
    const file = take(argv, "--file", "-");
    const kind = take(argv, "--kind", "codex");
    const route = take(argv, "--route", "direct");
    const mode = take(argv, "--mode", null);
    const payload = kind === "normalized"
      ? JSON.parse(file === "-" ? fs.readFileSync(0, "utf8") : fs.readFileSync(file, "utf8"))
      : JSON.parse(file === "-" ? fs.readFileSync(0, "utf8") : fs.readFileSync(file, "utf8"));
    const result = ingestUsage({
      store,
      profile,
      payload,
      kind,
      desktopId,
      route,
      mode,
      now: take(argv, "--now", new Date().toISOString()),
    });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return 0;
  }

  fail("unreachable");
}

if (import.meta.url === `file://${process.argv[1]}`) {
  try {
    process.exitCode = main();
  } catch (error) {
    process.stderr.write(`${JSON.stringify({ error: error.message, detail: error.detail || null }, null, 2)}\n`);
    process.exitCode = 1;
  }
}
