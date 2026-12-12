#!/usr/bin/env node
/**
 * Pulse-driven worktree lifecycle policy.
 *
 * This is a policy/reconciliation layer, not a scheduler and not a registry.
 * Existing sources are the inventory projection, worktree-backup alerts and a
 * small durable state file for ownership/leases/clocks. Pulse invokes reconcile
 * on its existing loop. Reclaim only quarantines local materialization; an
 * irreversible delete requires --delete --approve-irreversible.
 */
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { readAlertRecords } from "./repo-inventory.mjs";

export const SCHEMA = "fpl.worktree-lifecycle-state@1";
export const DECISION_SCHEMA = "fpl.worktree-lifecycle-decision@1";
export const DEFAULT_POLICY = Object.freeze({
  lease_ms: 15 * 60 * 1000,
  wall_warn_ms: 24 * 60 * 60 * 1000,
  wall_escalate_ms: 72 * 60 * 60 * 1000,
  idle_warn_ms: 30 * 60 * 1000,
  idle_escalate_ms: 2 * 60 * 60 * 1000,
  progress_stale_ms: 45 * 60 * 1000,
  dirty_warn_ms: 60 * 60 * 1000,
  backup_stale_ms: 60 * 60 * 1000,
  review_stale_ms: 24 * 60 * 60 * 1000,
  bytes_warn: 5 * 1024 * 1024 * 1024,
  gb_hours_warn: 24,
});

function nowMs(value) { return value === undefined || value === null ? Date.now() : Number(value); }
function keyOf(value) { return `${value.desktop || ""}\0${value.project || ""}\0${path.resolve(value.path || "")}`; }
function age(now, then) { return then ? Math.max(0, now - Number(then)) : null; }
function atomicWrite(file, value) { fs.mkdirSync(path.dirname(file), { recursive: true }); const temp = `${file}.${process.pid}.tmp`; fs.writeFileSync(temp, `${JSON.stringify(value, null, 2)}\n`); fs.renameSync(temp, file); }

export function loadState(file) {
  let value = {};
  try { value = JSON.parse(fs.readFileSync(file, "utf8")); } catch { value = {}; }
  if (!value.schema) {
    // Migrate a bare keyed object or an empty file without losing clocks.
    value = { schema: SCHEMA, policy: { ...DEFAULT_POLICY, ...(value.policy || {}) }, worktrees: value.worktrees || value };
  }
  value.schema = SCHEMA;
  value.policy = { ...DEFAULT_POLICY, ...(value.policy || {}) };
  value.worktrees ||= {};
  return value;
}

export function saveState(file, state) { atomicWrite(file, state); }

export function heartbeat(state, input) {
  const now = nowMs(input.now_ms);
  const key = keyOf(input);
  const entry = state.worktrees[key] ||= { desktop: input.desktop || "", project: input.project, path: path.resolve(input.path), clocks: {}, backup: {}, storage: {}, review: {} };
  const leaseMs = Number(input.lease_ms || state.policy.lease_ms);
  const last = entry.clocks.last_active_ms || entry.clocks.last_seen_ms || now;
  const activeDelta = input.active === false ? 0 : Math.max(0, now - last);
  entry.owner = { principal: input.owner || "unknown", session: input.session || null, host: input.host || process.env.MYCELIUM_DEVICE || null, lease_id: input.lease_id || crypto.randomUUID(), acquired_at_ms: entry.owner?.acquired_at_ms || now };
  entry.lease = { state: "active", expires_at_ms: now + leaseMs, renewed_at_ms: now };
  if (!entry.clocks.created_at_ms) entry.clocks.created_at_ms = now;
  entry.clocks.last_seen_ms = now;
  entry.clocks.last_active_ms = now;
  entry.clocks.active_ms = Number(entry.clocks.active_ms || 0) + activeDelta;
  if (input.progress === true) entry.clocks.last_progress_ms = now;
  if (input.storage && typeof input.storage === "object") entry.storage = { ...entry.storage, ...input.storage };
  if (input.state) entry.state = input.state;
  return { key, entry };
}

export function evaluate(entry, policy, now) {
  const p = { ...DEFAULT_POLICY, ...policy };
  const clocks = entry.clocks || {};
  const lease = entry.lease || {};
  const backup = entry.backup || {};
  const dirty = entry.dirty || {};
  const dirtyNow = (dirty.staged || 0) + (dirty.unstaged || 0) + (dirty.untracked || 0) + (dirty.conflicted || 0) > 0;
  const leaseActive = lease.state === "active" && Number(lease.expires_at_ms || 0) > now;
  const wallAge = age(now, clocks.created_at_ms) ?? 0;
  const idleAge = age(now, clocks.last_progress_ms || clocks.last_active_ms || clocks.last_seen_ms);
  const backupAge = age(now, backup.last_backup_at_ms || backup.created_at_ms);
  const storage = entry.storage || {};
  const physicalStorage = Number(storage.physical_bytes ?? storage.bytes ?? 0);
  const clocksOut = {
    wall_age_ms: wallAge,
    active_ms: Number(clocks.active_ms || 0),
    idle_age_ms: idleAge,
    progress_age_ms: age(now, clocks.last_progress_ms),
    dirty_age_ms: age(now, clocks.last_dirty_ms),
    backup_age_ms: backupAge,
    review_age_ms: age(now, entry.review?.last_review_at_ms),
    lease_expires_in_ms: lease.expires_at_ms ? Number(lease.expires_at_ms) - now : null,
    storage_bytes: physicalStorage,
    logical_storage_bytes: Number(storage.logical_bytes ?? 0),
    physical_storage_bytes: physicalStorage,
    unique_cid_bytes: Number(storage.unique_cid_bytes ?? 0),
    local_vfs_cas_physical_bytes: Number(storage.local_vfs_cas_physical_bytes ?? 0),
    native_materialization_bytes: Number(storage.native_materialization_bytes ?? 0),
    git_objects_bytes: Number(storage.git_objects_bytes ?? 0),
    cache_bytes: Number(storage.cache_bytes ?? 0),
    shared_reflink_bytes: storage.shared_reflink_bytes ?? null,
    reclaimable_bytes: Number(storage.reclaimable_bytes ?? 0),
    storage_attribution_complete: storage.unknown_physical_attribution !== true,
    gb_hours: physicalStorage / 1e9 * (wallAge / 3_600_000),
  };
  const reasons = [];
  let decision = "keep";
  let state = entry.state || (leaseActive ? "active" : entry.path_exists === false ? "orphan" : "idle");
  if (leaseActive) {
    if (wallAge >= p.wall_escalate_ms) reasons.push("wall-age-escalate");
    else if (wallAge >= p.wall_warn_ms) reasons.push("wall-age-warning");
    if (idleAge !== null && idleAge >= p.idle_escalate_ms) reasons.push("idle-escalate");
    else if (idleAge !== null && idleAge >= p.idle_warn_ms) reasons.push("idle-warning");
  } else {
    if (state === "active") state = "idle";
    if (dirtyNow && !backup.verified) reasons.push("dirty-unbacked");
    if (!backup.verified) reasons.push("backup-failure");
    else if (backupAge !== null && backupAge > p.backup_stale_ms) reasons.push("backup-stale");
    if (idleAge !== null && idleAge > p.idle_escalate_ms) reasons.push("abandoned-idle");
    if (state === "orphan") reasons.push("orphan");
    const terminal = ["merged", "abandoned", "suspended", "orphan"].includes(state);
    if (!backup.verified) decision = "blocked";
    else if (!terminal) decision = "escalate";
    else if (dirtyNow || entry.unmerged === true) decision = "quarantine-candidate";
    else decision = "reclaim-candidate";
  }
  if (clocksOut.storage_bytes >= p.bytes_warn) reasons.push("storage-bytes-warning");
  if (clocksOut.gb_hours >= p.gb_hours_warn) reasons.push("gb-hours-warning");
  if (!clocksOut.storage_attribution_complete) reasons.push("storage-attribution-unknown");
  if (backupAge !== null && backupAge > p.backup_stale_ms && !reasons.includes("backup-stale")) reasons.push("backup-stale");
  if (reasons.some((r) => r.endsWith("escalate")) || decision === "blocked") decision = decision === "blocked" ? decision : "escalate";
  const severity = decision === "blocked" || reasons.some((r) => r.endsWith("escalate")) ? "critical" : reasons.length ? "warning" : "info";
  return { schema: DECISION_SCHEMA, key: keyOf(entry), desktop: entry.desktop, project: entry.project, path: entry.path, state, lease_active: leaseActive, decision, severity, reasons, clocks: clocksOut, storage: { ...storage, physical_bytes: physicalStorage }, backup: { verified: Boolean(backup.verified), backup_id: backup.backup_id || null, manifest_path: backup.manifest_path || null }, dirty: dirtyNow, preserve: { staged: (dirty.staged || 0) > 0, untracked: (dirty.untracked || 0) > 0, refs: entry.preserve?.refs ?? true } };
}

export function reconcile(state, { inventory = { repositories: [] }, alerts = new Map(), now = Date.now(), missingPaths = [] } = {}) {
  const nowMsValue = nowMs(now);
  const missing = new Set(missingPaths.map((value) => path.resolve(value)));
  const byKey = new Map();
  for (const row of inventory.repositories || []) {
    let key = keyOf(row);
    let entry = state.worktrees[key];
    if (!entry) {
      for (const [candidateKey, candidate] of Object.entries(state.worktrees)) {
        if (candidate.project === row.project && path.resolve(candidate.path) === path.resolve(row.path)) { key = candidateKey; entry = candidate; break; }
      }
    }
    const alert = alerts.get ? alerts.get(key) || [...alerts.values()].find((a) => (a.project === row.project && a.path && path.resolve(a.path) === path.resolve(row.path))) : null;
    entry ||= state.worktrees[key] = { desktop: row.desktop || "", project: row.project, path: path.resolve(row.path), clocks: { created_at_ms: nowMsValue }, backup: {}, storage: {}, review: {} };
    entry.desktop = row.desktop || entry.desktop || alert?.desktop || "";
    entry.project = row.project;
    entry.path = path.resolve(row.path);
    entry.role = row.role;
    entry.branch = row.branch;
    entry.head = row.head;
    entry.path_exists = !missing.has(path.resolve(row.path)) && fs.existsSync(row.path);
    entry.dirty = { staged: row.staged || 0, unstaged: row.unstaged || 0, untracked: row.untracked || 0, conflicted: row.conflicted || 0 };
    if (row.storage && typeof row.storage === "object") entry.storage = { ...entry.storage, ...row.storage };
    if (entry.dirty.staged + entry.dirty.unstaged + entry.dirty.untracked + entry.dirty.conflicted > 0 && !entry.clocks.last_dirty_ms) entry.clocks.last_dirty_ms = nowMsValue;
    entry.clocks.last_seen_ms = nowMsValue;
    if (!entry.clocks.created_at_ms) entry.clocks.created_at_ms = nowMsValue;
    if (alert) {
      entry.backup = { verified: Boolean(alert.backup_id) && !alert.reasons?.includes("backup-failure"), backup_id: alert.backup_id || null, manifest_path: alert.manifest_path || null, last_backup_at_ms: alert.last_backup_at_ms || null, last_replicated_at_ms: alert.last_replicated_at_ms || null };
      entry.alert = { kind: alert.kind, state: alert.state, severity: alert.severity, message: alert.message, event_id: alert.event_id };
      if (alert.preserve?.refs) entry.preserve = { refs: true };
    }
    if (!entry.path_exists) entry.state = entry.state || "orphan";
    byKey.set(key, entry);
  }
  for (const [key, entry] of Object.entries(state.worktrees)) {
    if (!byKey.has(key)) { entry.path_exists = fs.existsSync(entry.path); entry.clocks.last_seen_ms ||= nowMsValue; }
  }
  const decisions = Object.values(state.worktrees).map((entry) => evaluate(entry, state.policy, nowMsValue));
  state.last_reconcile_ms = nowMsValue;
  return { schema: "fpl.worktree-lifecycle-reconcile@1", now_ms: nowMsValue, policy: state.policy, decisions };
}

export function reclaim(state, decisions, { apply = false, deleteMaterialization = false, approveIrreversible = false, quarantineDir, inventory = { repositories: [] } } = {}) {
  const receipts = [];
  const inventoryRows = inventory.repositories || [];
  for (const decision of decisions) {
    if (!["reclaim-candidate", "quarantine-candidate"].includes(decision.decision)) continue;
    const entry = state.worktrees[decision.key];
    const row = inventoryRows.find((candidate) => keyOf(candidate) === decision.key)
      || inventoryRows.find((candidate) => candidate.project === decision.project && path.resolve(candidate.path) === path.resolve(decision.path));
    const targetPath = entry?.path || row?.path || decision.path;
    const receipt = { schema: "fpl.worktree-lifecycle-reclaim@1", key: decision.key, path: targetPath, decision: decision.decision, backup_id: decision.backup.backup_id, storage: decision.storage || null, quarantine: null, deleted: false, applied: Boolean(apply), approval: approveIrreversible && deleteMaterialization };
    if (apply && targetPath && fs.existsSync(targetPath)) {
      if (deleteMaterialization) {
        if (!approveIrreversible) { receipt.blocked = "irreversible-delete-requires-approval"; receipts.push(receipt); continue; }
        fs.rmSync(targetPath, { recursive: true, force: true }); receipt.deleted = true;
      } else {
        const dir = quarantineDir || path.join(path.dirname(targetPath), ".worktree-lifecycle-quarantine");
        fs.mkdirSync(dir, { recursive: true });
        const target = path.join(dir, `${path.basename(targetPath)}-${Date.now()}`);
        fs.renameSync(targetPath, target); receipt.quarantine = target;
      }
      if (entry) { entry.state = "reclaimed"; entry.reclaimed_at_ms = Date.now(); }
    }
    receipts.push(receipt);
  }
  return { schema: "fpl.worktree-lifecycle-reclaim-report@1", applied: Boolean(apply), receipts };
}

function take(args, name, fallback = null) { const i = args.indexOf(name); if (i < 0) return fallback; const v = args[i + 1]; args.splice(i, 2); return v; }
function loadJson(file, fallback) { try { return JSON.parse(fs.readFileSync(file, "utf8")); } catch { return fallback; } }
function usage() { console.log("usage: worktree-lifecycle.mjs <heartbeat|reconcile|reclaim|state> --state FILE [options]"); }

if (import.meta.url === `file://${process.argv[1]}`) {
  const args = process.argv.slice(2); const command = args.shift(); const stateFile = take(args, "--state");
  if (!stateFile) { usage(); process.exit(2); }
  const state = loadState(stateFile);
  if (command === "heartbeat") {
    const target = { desktop: take(args, "--desktop", ""), project: take(args, "--project"), path: take(args, "--path") };
    if (!target.project || !target.path) { console.error("heartbeat needs --project and --path"); process.exit(2); }
    const { entry } = heartbeat(state, { ...target, owner: take(args, "--owner", "unknown"), session: take(args, "--session"), host: take(args, "--host"), lease_ms: Number(take(args, "--lease-ms", state.policy.lease_ms)), active: !args.includes("--idle"), progress: args.includes("--progress"), state: take(args, "--worktree-state"), now_ms: Number(take(args, "--now-ms", Date.now())) });
    saveState(stateFile, state); process.stdout.write(`${JSON.stringify({ schema: "fpl.worktree-lifecycle-heartbeat@1", key: keyOf(entry), lease: entry.lease, clocks: entry.clocks }, null, 2)}\n`);
  } else if (command === "reconcile") {
    const inventory = loadJson(take(args, "--inventory"), { repositories: [] });
    const alertFile = take(args, "--alerts");
    const recordsDb = take(args, "--records-db");
    const book = take(args, "--book");
    const alerts = alertFile || recordsDb ? readAlertRecords({ alertPaths: alertFile ? [alertFile] : [], recordsDb, book }) : new Map();
    const result = reconcile(state, { inventory, alerts, now: Number(take(args, "--now-ms", Date.now())), missingPaths: args.filter((a) => a.startsWith("--missing=")).map((a) => a.slice(10)) });
    saveState(stateFile, state);
    const out = take(args, "--out"); if (out) { fs.mkdirSync(path.dirname(out), { recursive: true }); fs.writeFileSync(out, `${JSON.stringify(result, null, 2)}\n`); }
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
  } else if (command === "reclaim") {
    const decisions = loadJson(take(args, "--decisions"), { decisions: [] }).decisions || [];
    const report = reclaim(state, decisions, { apply: args.includes("--apply"), deleteMaterialization: args.includes("--delete"), approveIrreversible: args.includes("--approve-irreversible"), quarantineDir: take(args, "--quarantine-dir"), inventory: loadJson(take(args, "--inventory"), { repositories: [] }) });
    saveState(stateFile, state); process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
  } else if (command === "state") {
    const target = { desktop: take(args, "--desktop", ""), project: take(args, "--project"), path: take(args, "--path") };
    const key = keyOf(target); const entry = state.worktrees[key]; if (!entry) { console.error("no worktree"); process.exit(3); }
    entry.state = take(args, "--worktree-state", entry.state); saveState(stateFile, state); process.stdout.write(`${JSON.stringify(entry, null, 2)}\n`);
  } else { usage(); process.exit(2); }
}
