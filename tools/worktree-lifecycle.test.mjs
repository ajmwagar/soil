import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { DEFAULT_POLICY, evaluate, heartbeat, loadState, reclaim, reconcile, saveState } from "./worktree-lifecycle.mjs";

const now = 1_800_000_000_000;
const base = { desktop: "fpl", project: "path:/tmp/wt", path: "/tmp/wt", clocks: { created_at_ms: now - 60 * 60 * 1000, last_active_ms: now - 60_000, last_progress_ms: now - 60_000, active_ms: 1000 }, backup: { verified: true, backup_id: "b1", last_backup_at_ms: now - 60_000 }, dirty: { staged: 0, unstaged: 0, untracked: 0, conflicted: 0 } };

let d = evaluate({ ...base, lease: { state: "active", expires_at_ms: now + 60_000 } }, DEFAULT_POLICY, now);
assert.equal(d.lease_active, true);
assert.equal(d.decision, "keep");
assert.ok(d.clocks.wall_age_ms > 0);

d = evaluate({ ...base, state: "merged", lease: { state: "expired", expires_at_ms: now - 1 } }, DEFAULT_POLICY, now);
assert.equal(d.decision, "reclaim-candidate");

d = evaluate({ ...base, state: "merged", dirty: { unstaged: 1 }, lease: { state: "expired", expires_at_ms: now - 1 } }, DEFAULT_POLICY, now);
assert.equal(d.decision, "quarantine-candidate");

d = evaluate({ ...base, state: "merged", backup: { verified: false }, lease: { state: "expired", expires_at_ms: now - 1 } }, DEFAULT_POLICY, now);
assert.equal(d.decision, "blocked");
assert.ok(d.reasons.includes("backup-failure"));

d = evaluate({ ...base, lease: { state: "active", expires_at_ms: now + 60_000 }, storage: { bytes: 6 * 1024 * 1024 * 1024 } }, DEFAULT_POLICY, now);
assert.ok(d.reasons.includes("storage-bytes-warning"));

const storageProjection = { logical_bytes: 1000, physical_bytes: 900, unique_cid_bytes: 400, local_vfs_cas_physical_bytes: 300, native_materialization_bytes: 500, git_objects_bytes: 100, cache_bytes: 200, reclaimable_bytes: 50, shared_reflink_bytes: null, unknown_physical_attribution: false };
d = evaluate({ ...base, lease: { state: "active", expires_at_ms: now + 60_000 }, storage: storageProjection }, DEFAULT_POLICY, now);
assert.equal(d.clocks.logical_storage_bytes, 1000);
assert.equal(d.clocks.physical_storage_bytes, 900);
assert.equal(d.clocks.unique_cid_bytes, 400);
assert.equal(d.storage.cache_bytes, 200);
assert.equal(d.reasons.includes("storage-attribution-unknown"), false);
d = evaluate({ ...base, lease: { state: "active", expires_at_ms: now + 60_000 }, storage: { ...storageProjection, unknown_physical_attribution: true } }, DEFAULT_POLICY, now);
assert.ok(d.reasons.includes("storage-attribution-unknown"));

const dir = fs.mkdtempSync(path.join(os.tmpdir(), "lifecycle-test-"));
const stateFile = path.join(dir, "state.json");
let state = loadState(stateFile);
const wt = path.join(dir, "wt"); fs.mkdirSync(wt); fs.writeFileSync(path.join(wt, "a.txt"), "dirty\n");
heartbeat(state, { desktop: "fpl", project: "path:" + wt, path: wt, owner: "owner:avery", session: "s1", now_ms: now, active: true });
heartbeat(state, { desktop: "fpl", project: "path:" + wt, path: wt, owner: "owner:avery", session: "s1", now_ms: now + 1000, active: true, progress: true });
saveState(stateFile, state);
const loaded = loadState(stateFile);
assert.equal(Object.keys(loaded.worktrees).length, 1);
const key = Object.keys(loaded.worktrees)[0];
assert.equal(loaded.worktrees[key].owner.principal, "owner:avery");
const inventory = { repositories: [{ desktop: "fpl", project: "path:" + wt, path: wt, role: "primary", branch: "feat/x", head: "abc", dirty: true, staged: 0, unstaged: 1, untracked: 0, conflicted: 0 }] };
const alerts = new Map([[key, { project: "path:" + wt, path: wt, backup_id: "b1", kind: "dirty", state: "dirty", last_backup_at_ms: now - 1000, preserve: { refs: true } }]]);
const result = reconcile(loaded, { inventory, alerts, now: now + 1000 });
assert.equal(result.decisions.length, 1);
assert.equal(result.decisions[0].dirty, true);
loaded.worktrees[key].state = "merged";
loaded.worktrees[key].lease = { state: "expired", expires_at_ms: now - 1 };
const reclaimReport = reclaim(loaded, [evaluate(loaded.worktrees[key], loaded.policy, now + 2000)], { apply: true, quarantineDir: path.join(dir, "q"), inventory });
assert.equal(reclaimReport.receipts.length, 1);
assert.ok(fs.existsSync(reclaimReport.receipts[0].quarantine));
assert.ok(fs.existsSync(path.join(reclaimReport.receipts[0].quarantine, "a.txt")));
d = evaluate({ ...base, state: "orphan", lease: { state: "expired", expires_at_ms: now - 1 }, path_exists: false }, DEFAULT_POLICY, now);
assert.equal(d.decision, "reclaim-candidate");
const legacyFile = path.join(dir, "legacy.json"); fs.writeFileSync(legacyFile, JSON.stringify({ worktrees: { legacy: { project: "path:/x", path: "/x", clocks: {} } } }));
const migrated = loadState(legacyFile);
assert.equal(migrated.schema, "fpl.worktree-lifecycle-state@1");
assert.ok(migrated.worktrees.legacy);
assert.equal(loaded.worktrees[key].clocks.active_ms > 0, true);
console.log("worktree-lifecycle: ok");
