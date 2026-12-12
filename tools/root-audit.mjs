#!/usr/bin/env node
/**
 * Audit the canonical VFS root index without mutating roots or CAS by default.
 *
 *   node tools/root-audit.mjs --node agora-one \
 *     --root-index "$HOME/.local/share/fungos-vfs/roots" \
 *     --cas "$HOME/.local/share/fungos-vfs" \
 *     --canonical-root "$HOME/.local/share/fungos/worktree-backups" \
 *     --out receipts/root-audit-1211/agora.json
 *
 * Reclaim is opt-in and exact-path allowlisted. It backs up the root's SQLite
 * metadata into the canonical VFS before removing a metadata-only root. CAS
 * objects are never deleted. Unknown, live, mounted, or materialized roots are
 * never reclaimed automatically.
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export const SCHEMA = "fpl.vfs.root-audit@1";
export const DISPOSABLE_PREFIXES = ["/tmp/", "/home/ajmwagar/ttl-stress/", "/home/ajmwagar/.cache/"];

export function isDisposablePath(p) {
  const resolved = path.resolve(p) + "/";
  return DISPOSABLE_PREFIXES.some((prefix) => resolved.startsWith(path.resolve(prefix) + "/"));
}

export function rootForPath(p, rootSet) {
  let current = path.resolve(p);
  while (current && current !== "/") {
    if (rootSet.has(current)) return current;
    const parent = path.dirname(current);
    if (parent === current) break;
    current = parent;
  }
  return rootSet.has("/") ? "/" : null;
}

export function classifyRoot(row) {
  if (!row.exists) return "missing";
  if (row.active_leases.length || row.process_refs.length || row.is_mountpoint) return "live";
  if (!row.db_exists) return "unknown-no-db";
  if (!row.recoverable) return "unknown-unrecoverable";
  if (row.materialized.files > 0) return "materialized";
  if (row.disposable && row.metadata_only) return "disposable-metadata-candidate";
  return "metadata-only";
}

function sh(cmd, args, options = {}) {
  try {
    return execFileSync(cmd, args, { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], timeout: options.timeout || 20_000 }).trim();
  } catch { return null; }
}

function fsInfo(target) {
  const json = sh("findmnt", ["-T", target, "-o", "TARGET,SOURCE,FSTYPE,OPTIONS", "-n", "-J"]);
  if (json) {
    try {
      const row = JSON.parse(json).filesystems?.[0];
      if (row) return { mountpoint: row.target, source: row.source, fstype: row.fstype, options: row.options, is_mountpoint: path.resolve(row.target) === path.resolve(target) };
    } catch { /* fall through */ }
  }
  return { mountpoint: null, source: null, fstype: "unknown", options: "", is_mountpoint: false };
}

function statfsFor(target) {
  try {
    const s = fs.statfsSync(target);
    return { block_size: Number(s.bsize), blocks: Number(s.blocks), free_blocks: Number(s.bfree), available_blocks: Number(s.bavail), free_bytes: Number(s.bavail) * Number(s.bsize) };
  } catch { return null; }
}

function ownerName(uid) { return sh("id", ["-nu", String(uid)]) || String(uid); }
function groupName(gid) { return sh("id", ["-ng", String(gid)]) || String(gid); }

function scanProcesses(rootSet) {
  const byRoot = new Map();
  let pids;
  try { pids = fs.readdirSync("/proc").filter((name) => /^\d+$/.test(name)); }
  catch { return byRoot; }
  for (const pid of pids) {
    const refs = [];
    try {
      const cwd = fs.readlinkSync(`/proc/${pid}/cwd`);
      refs.push(cwd);
    } catch { /* gone */ }
    try {
      for (const fd of fs.readdirSync(`/proc/${pid}/fd`)) {
        try { refs.push(fs.readlinkSync(`/proc/${pid}/fd/${fd}`)); } catch { /* fd closed */ }
      }
    } catch { /* no fd permission */ }
    const cmd = sh("cat", [`/proc/${pid}/comm`]) || "";
    for (const ref of refs) {
      if (!ref.startsWith("/")) continue;
      const root = rootForPath(ref, rootSet);
      if (!root) continue;
      const list = byRoot.get(root) || [];
      if (!list.some((item) => item.pid === Number(pid))) list.push({ pid: Number(pid), command: cmd, ref });
      byRoot.set(root, list);
    }
  }
  return byRoot;
}

function readLeases(db, now) {
  if (!db || !fs.existsSync(db)) return { supported: false, active: [], total: 0 };
  const out = sh("sqlite3", ["-readonly", "-separator", "\t", db, "select path,owner,expires_at_ms from leases;"]);
  if (out === null) return { supported: false, active: [], total: 0 };
  const rows = out.split("\n").filter(Boolean).map((line) => {
    const [leasePath, owner, expires] = line.split("\t");
    return { path: leasePath, owner, expires_at_ms: Number(expires) };
  });
  return { supported: true, active: rows.filter((row) => row.expires_at_ms > now), total: rows.length };
}

function readDbFacts(db, cas) {
  if (!db || !fs.existsSync(db)) return null;
  const out = sh("sqlite3", ["-readonly", "-separator", "\t", db,
    "select (select count(*) from files), (select count(distinct content_id) from files), (select count(*) from cache), (select count(*) from worktrees);"]);
  if (out === null) return null;
  const [files, cids, cache, worktrees] = out.split("\t").map(Number);
  // Referenced CID list, capped only by sqlite output; read-only.
  const cidOut = sh("sqlite3", ["-readonly", "-separator", "\t", db, "select distinct content_id from files union select distinct content_id from cache;"]);
  if (cidOut === null) return { files, unique_cids: cids, cache, worktrees, missing_cids: null, recoverable: false };
  const hashes = cidOut.split("\n").filter(Boolean).map((cid) => String(cid).replace(/^blake3:/, ""));
  let missing = 0;
  for (const hash of hashes) {
    if (!/^[0-9a-f]{64}$/i.test(hash)) { missing += 1; continue; }
    if (!fs.existsSync(path.join(cas, "objects", hash.slice(0, 2), hash))) missing += 1;
  }
  return { files, unique_cids: cids, cache, worktrees, missing_cids: missing, recoverable: missing === 0 };
}

function measureMaterialized(root, skip = new Set([".vfs-state", ".fungos"])) {
  let files = 0, logical = 0, physical = 0;
  const stack = [root];
  while (stack.length) {
    const current = stack.pop();
    let entries;
    try { entries = fs.readdirSync(current, { withFileTypes: true }); } catch { continue; }
    for (const entry of entries) {
      if (skip.has(entry.name)) continue;
      const full = path.join(current, entry.name);
      let st;
      try { st = fs.lstatSync(full); } catch { continue; }
      if (st.isSymbolicLink()) continue;
      if (st.isDirectory()) { stack.push(full); continue; }
      if (!st.isFile()) continue;
      files += 1; logical += Number(st.size || 0); physical += Number(st.blocks || 0) * 512;
    }
  }
  return { files, logical_bytes: logical, physical_bytes: physical };
}

function gitFacts(root) {
  if (!fs.existsSync(path.join(root, ".git"))) return null;
  return {
    branch: sh("git", ["-C", root, "branch", "--show-current"]) || null,
    head: sh("git", ["-C", root, "rev-parse", "HEAD"]) || null,
    dirty: (sh("git", ["-C", root, "status", "--porcelain"]) || "").length > 0,
  };
}

export function auditRoots(opts) {
  const now = opts.now || Date.now();
  const rootsDir = opts.rootIndex;
  let names = [];
  try { names = fs.readdirSync(rootsDir); } catch { names = []; }
  const entries = [];
  const pathToNames = new Map();
  for (const name of names) {
    let target;
    try { target = fs.readFileSync(path.join(rootsDir, name), "utf8").trim(); } catch { continue; }
    if (!target) continue;
    const resolved = path.resolve(target);
    entries.push({ index: name, path: resolved });
    const list = pathToNames.get(resolved) || [];
    list.push(name); pathToNames.set(resolved, list);
  }
  const rootSet = new Set(pathToNames.keys());
  const processMap = scanProcesses(rootSet);
  const canonical = opts.canonicalRoot || path.join(os.homedir(), ".local/share/fungos/worktree-backups");
  const cas = opts.cas || path.join(os.homedir(), ".local/share/fungos-vfs");
  const rows = [];
  for (const [root, indexNames] of [...pathToNames.entries()].sort(([a], [b]) => a.localeCompare(b))) {
    const exists = fs.existsSync(root);
    const db = path.join(root, ".vfs-state", "vfs.sqlite3");
    const dbExists = fs.existsSync(db);
    const leases = readLeases(db, now);
    const dbFacts = readDbFacts(db, cas);
    const info = exists ? fsInfo(root) : { mountpoint: null, source: null, fstype: "unknown", options: "", is_mountpoint: false };
    const stat = exists ? fs.statSync(root) : null;
    const materialized = exists ? measureMaterialized(root) : { files: 0, logical_bytes: 0, physical_bytes: 0 };
    const row = {
      path: root,
      index_entries: indexNames,
      exists,
      db_exists: dbExists,
      db_path: db,
      metadata_only: materialized.files === 0,
      materialized,
      filesystem: info,
      processes: processMap.get(root) || [],
      process_refs: processMap.get(root) || [],
      leases,
      active_leases: leases.active,
      db: dbFacts,
      recoverable: Boolean(dbFacts?.recoverable),
      disposable: isDisposablePath(root),
      ownership: stat ? { uid: stat.uid, gid: stat.gid, user: ownerName(stat.uid), group: groupName(stat.gid), mode: stat.mode & 0o777, mtime_ms: stat.mtimeMs } : null,
      git: exists ? gitFacts(root) : null,
      free_space: exists ? statfsFor(root) : null,
      canonical_root: canonical,
      cas,
    };
    row.classification = classifyRoot(row);
    rows.push(row);
  }
  const counts = {};
  for (const row of rows) counts[row.classification] = (counts[row.classification] || 0) + 1;
  return {
    schema: SCHEMA,
    node: opts.node || os.hostname(),
    generated_at: new Date().toISOString(),
    root_index: rootsDir,
    cas,
    canonical_root: canonical,
    counts: { index_entries: entries.length, unique_roots: rows.length, db_roots: rows.filter((r) => r.db_exists).length, materialized_roots: rows.filter((r) => r.materialized.files > 0).length, live_roots: rows.filter((r) => r.classification === "live").length, ...counts },
    roots: rows,
  };
}

function backupDbAndReclaim(row, opts) {
  const before = statfsFor(row.path);
  const temp = path.join(os.tmpdir(), `root-audit-${process.pid}-${Date.now()}.sqlite3`);
  const backup = sh("sqlite3", [row.db_path, `.backup ${temp}`]);
  if (backup === null || !fs.existsSync(temp)) throw new Error(`metadata backup failed for ${row.path}`);
  const digest = sh("sha256sum", [temp])?.split(/\s+/)[0];
  const vpath = `root-audit/1211/${path.basename(row.path)}-${digest?.slice(0, 12)}.sqlite3`;
  const put = sh(opts.vfsBin || "fungos-vfs", ["--root", opts.canonicalRoot, "--cas", row.cas, "put", temp, vpath, "--media-type", "application/vnd.sqlite3"]);
  if (put === null) throw new Error(`VFS metadata backup failed for ${row.path}`);
  const readback = path.join(os.tmpdir(), `root-audit-readback-${process.pid}-${Date.now()}.sqlite3`);
  const got = sh(opts.vfsBin || "fungos-vfs", ["--root", opts.canonicalRoot, "--cas", row.cas, "get", vpath, "--output", readback]);
  if (got === null) throw new Error(`VFS metadata readback failed for ${row.path}`);
  const gotDigest = sh("sha256sum", [readback])?.split(/\s+/)[0];
  if (digest !== gotDigest) throw new Error(`metadata readback digest mismatch for ${row.path}`);
  fs.rmSync(row.path, { recursive: true, force: true });
  fs.rmSync(temp, { force: true }); fs.rmSync(readback, { force: true });
  const after = statfsFor(path.dirname(row.path));
  return { schema: "fpl.vfs.root-reclaim@1", path: row.path, classification: row.classification, metadata_backup: vpath, metadata_sha256: digest, materialized_files: row.materialized.files, deleted_cas_objects: 0, free_space_before: before, free_space_after: after, measured_available_delta: before && after ? after.free_bytes - before.free_bytes : null };
}

function parse(argv) {
  const out = { rootIndex: path.join(os.homedir(), ".local/share/fungos-vfs/roots"), cas: path.join(os.homedir(), ".local/share/fungos-vfs"), canonicalRoot: path.join(os.homedir(), ".local/share/fungos/worktree-backups"), allow: [], out: null, apply: false, vfsBin: fs.existsSync(path.join(os.homedir(), ".local/bin/fungos-vfs")) ? path.join(os.homedir(), ".local/bin/fungos-vfs") : "fungos-vfs", minAgeMs: 3_600_000 };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--node") out.node = argv[++i];
    else if (a === "--root-index") out.rootIndex = argv[++i];
    else if (a === "--cas") out.cas = argv[++i];
    else if (a === "--canonical-root") out.canonicalRoot = argv[++i];
    else if (a === "--allow-root") out.allow.push(path.resolve(argv[++i]));
    else if (a === "--apply") out.apply = true;
    else if (a === "--out") out.out = argv[++i];
    else if (a === "--vfs-bin") out.vfsBin = argv[++i];
    else if (a === "--min-age-ms") out.minAgeMs = Number(argv[++i]);
    else if (a === "--help") { console.log("usage: root-audit.mjs [--node NAME] [--root-index DIR] [--cas DIR] [--canonical-root DIR] [--allow-root PATH]... [--min-age-ms N] [--apply] [--out FILE]"); process.exit(0); }
    else throw new Error(`unknown argument ${a}`);
  }
  return out;
}

function main(argv) {
  const opts = parse(argv);
  const audit = auditRoots(opts);
  const reclaim = [];
  if (opts.apply) {
    for (const row of audit.roots) {
      if (row.classification !== "disposable-metadata-candidate") continue;
      if (!opts.allow.includes(path.resolve(row.path))) continue;
      if (row.ownership && Date.now() - row.ownership.mtime_ms < opts.minAgeMs) continue;
      try { reclaim.push(backupDbAndReclaim(row, opts)); }
      catch (error) { reclaim.push({ schema: "fpl.vfs.root-reclaim@1", path: row.path, error: error.message, deleted_cas_objects: 0 }); }
    }
  }
  const result = { ...audit, reclaim: { applied: opts.apply, allowlist: opts.allow, results: reclaim, deleted_cas_objects: 0 } };
  const text = JSON.stringify(result, null, 2) + "\n";
  if (opts.out && opts.out !== "-") fs.writeFileSync(opts.out, text); else process.stdout.write(text);
}

if (process.argv[1] === "-" || (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(new URL(import.meta.url).pathname))) {
  try { main(process.argv.slice(2)); }
  catch (error) { console.error(`root-audit: ${error.message}`); process.exitCode = 2; }
}
