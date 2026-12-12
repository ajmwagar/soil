import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { branchPolicy, classifyStatus, inventory, normalizeRemote, redactRemote } from "./repo-inventory.mjs";

assert.deepEqual(normalizeRemote("git@github.com:Owner/Repo.git"), { host: "github.com", project: "owner/repo" });
assert.deepEqual(normalizeRemote("https://github.com/Owner/Repo"), { host: "github.com", project: "owner/repo" });
assert.deepEqual(normalizeRemote("https://x-access-token:secret@github.com/Owner/Repo"), { host: "github.com", project: "owner/repo" });
assert.equal(normalizeRemote("file:///tmp/x"), null);
assert.equal(redactRemote("https://x-access-token:secret@github.com/o/r"), "https://<redacted>@github.com/o/r");
assert.equal(redactRemote("https://h/r?token=secret&x=1"), "https://h/r?token=<redacted>&x=1");
assert.equal(branchPolicy("main"), "protected");
assert.equal(branchPolicy("feat/foo"), "feature");
assert.equal(branchPolicy("tmp"), "unmapped");
assert.deepEqual(classifyStatus("M  a\0 M b\0?? c\0UU d\0"), { staged: 1, unstaged: 1, untracked: 1, conflicted: 1 });

const root = fs.mkdtempSync(path.join(os.tmpdir(), "repo-inventory-"));
const repo = path.join(root, "demo");
fs.mkdirSync(repo);
execFileSync("git", ["-C", repo, "init", "-q"]);
execFileSync("git", ["-C", repo, "config", "user.name", "test"]);
execFileSync("git", ["-C", repo, "config", "user.email", "test@example.invalid"]);
execFileSync("git", ["-C", repo, "checkout", "-qb", "feat/demo"]);
fs.writeFileSync(path.join(repo, "a.txt"), "one\n");
execFileSync("git", ["-C", repo, "add", "a.txt"]);
execFileSync("git", ["-C", repo, "commit", "-qm", "init"]);
fs.writeFileSync(path.join(repo, "a.txt"), "two\n");
fs.writeFileSync(path.join(repo, "new.txt"), "new\n");
const result = inventory({ roots: [root], home: path.join(root, "home"), maxDepth: 2, gitmycRefs: path.join(root, "missing.sqlite3") });
assert.equal(result.schema, "fpl.desktop.repo-inventory@1");
assert.equal(result.counts.checkouts, 1);
assert.equal(result.counts.dirty, 1);
assert.equal(result.counts.unstaged, 1);
assert.equal(result.counts.untracked, 1);
assert.equal(result.repositories[0].mapping.source, "local-only");
assert.equal(result.repositories[0].policy, "feature");
assert.equal(result.repositories[0].managed_write, "allow");
const withStorage = inventory({ roots: [root], home: path.join(root, "home"), maxDepth: 2, gitmycRefs: path.join(root, "missing.sqlite3"), storage: { checkouts: [{ path: repo, logical_bytes: 10, physical_bytes: 8, unique_cid_bytes: 6, cache: { physical_bytes: 4 }, reclaimable_bytes: 2, unknown_physical_attribution: false }] } });
assert.equal(withStorage.repositories[0].storage.physical_bytes, 8);
assert.equal(withStorage.counts.storage_physical_bytes, 8);
assert.equal(withStorage.counts.storage_cache_bytes, 4);

const alertFile = path.join(root, "alert.json");
fs.writeFileSync(alertFile, JSON.stringify({ alert: {
  schema: "fpl.worktree-alert/v1", node: os.hostname(), desktop: "fpl",
  project: result.repositories[0].project, path: repo, role: "primary",
  branch: "feat/demo", state: "dirty", reasons: ["dirty"], kind: "dirty",
  severity: "warning", event_id: "e1", dedupe_key: "d1", last_seen_ms: 1,
}}));
const joined = inventory({ roots: [root], home: path.join(root, "home"), maxDepth: 2, gitmycRefs: path.join(root, "missing.sqlite3"), alertPaths: [alertFile] });
assert.equal(joined.counts.alerts, 1);
assert.equal(joined.repositories[0].alert.kind, "dirty");
assert.equal(joined.repositories[0].alert.event_id, "e1");
console.log("repo-inventory: ok");
