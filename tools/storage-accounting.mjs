#!/usr/bin/env node
/**
 * Per-device storage accounting for Desktop worktrees and canonical VFS CAS.
 *
 * Read-only: walks files, reads VFS/Records metadata, and reports physical and
 * logical allocation. It never deletes, evicts, gc's, or rewrites a checkout.
 *
 *   node tools/storage-accounting.mjs --node agora \
 *     --root "$HOME/work" --root "$HOME/src" \
 *     --inventory receipts/dirty-burndown-1211/final-inventory.json \
 *     --cas "$HOME/.local/share/fungos-vfs" \
 *     --vfs-root "$HOME/.local/share/fungos/worktree-backups" --out storage.json
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export const SCHEMA = "fpl.storage-accounting@1";
export const CACHE_SEGMENTS = new Set([
  "target", "node_modules", "dist", "build", ".cache", ".next", "vendor",
  "__pycache__", ".pytest_cache", ".mypy_cache", ".venv",
]);

export function isCachePath(rel) {
  return rel.split("/").some((part) => CACHE_SEGMENTS.has(part) || /^target-/.test(part));
}

export function fileKey(stat) {
  return `${stat.dev}:${stat.ino}`;
}

export function emptyCounter() {
  return {
    files: 0, logical_bytes: 0, physical_bytes: 0,
    duplicate_files: 0, duplicate_logical_bytes: 0, duplicate_physical_bytes: 0,
    unknown_physical_files: 0,
  };
}

export function addStat(counter, stat, seen) {
  const key = fileKey(stat);
  const logical = Number(stat.size || 0);
  const physical = typeof stat.blocks === "number" ? Number(stat.blocks) * 512 : null;
  if (seen.has(key)) {
    counter.duplicate_files++;
    counter.duplicate_logical_bytes += logical;
    counter.duplicate_physical_bytes += physical || 0;
    return false;
  }
  seen.add(key);
  counter.files++;
  counter.logical_bytes += logical;
  if (physical === null) counter.unknown_physical_files++;
  else counter.physical_bytes += physical;
  return true;
}

function sh(cmd, args, options = {}) {
  try {
    return execFileSync(cmd, args, { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], timeout: options.timeout || 30_000 }).trim();
  } catch {
    return null;
  }
}

export function filesystemFor(target) {
  const json = sh("findmnt", ["-T", target, "-o", "TARGET,SOURCE,FSTYPE,OPTIONS", "-n", "-J"]);
  if (json) {
    try {
      const row = JSON.parse(json).filesystems?.[0];
      if (row) return { mountpoint: row.target, source: row.source, fstype: row.fstype, options: row.options };
    } catch { /* fall through */ }
  }
  const df = sh("df", ["-P", "-T", target]);
  if (df) {
    const line = df.split("\n")[1]?.trim();
    if (line) {
      const parts = line.split(/\s+/);
      if (parts.length >= 7) return { source: parts[0], fstype: parts[1], mountpoint: parts[6], options: "" };
    }
  }
  const stat = sh("stat", ["-f", "-c", "%T", target]);
  return { mountpoint: null, source: null, fstype: stat || "unknown", options: "" };
}

function kindFor(rel, defaults = {}) {
  if (defaults.cache && isCachePath(rel)) return "cache";
  return defaults.kind || "worktree";
}

function addToDevice(devices, dev, info, kind, counter, stat, counted) {
  if (!counted) return;
  const key = String(dev);
  const device = devices[key] ||= {
    dev: key, mountpoint: info.mountpoint, source: info.source, fstype: info.fstype, options: info.options,
    files: 0, logical_bytes: 0, physical_bytes: 0, by_kind: {},
  };
  const bucket = device.by_kind[kind] ||= emptyCounter();
  bucket.files++;
  bucket.logical_bytes += Number(stat.size || 0);
  if (typeof stat.blocks === "number") bucket.physical_bytes += Number(stat.blocks) * 512;
  else bucket.unknown_physical_files++;
  device.files++;
  device.logical_bytes += Number(stat.size || 0);
  if (typeof stat.blocks === "number") device.physical_bytes += Number(stat.blocks) * 512;
}

export function walkTree(root, opts = {}) {
  const seen = opts.seen || new Set();
  const devices = opts.devices || {};
  const unknown = opts.unknown || [];
  const deviceInfo = opts.deviceInfo || new Map();
  const totals = { by_kind: {} };
  const stacks = [root];
  while (stacks.length) {
    const current = stacks.pop();
    let entries;
    try { entries = fs.readdirSync(current, { withFileTypes: true }); }
    catch (error) { unknown.push({ path: current, reason: `readdir: ${error.code || error.message}` }); continue; }
    for (const entry of entries) {
      if (opts.skip?.includes(entry.name)) continue;
      const full = path.join(current, entry.name);
      const rel = path.relative(root, full).split(path.sep).join("/");
      let stat;
      try { stat = fs.lstatSync(full); }
      catch (error) { unknown.push({ path: full, reason: `lstat: ${error.code || error.message}` }); continue; }
      if (stat.isSymbolicLink()) continue;
      if (stat.isDirectory()) { stacks.push(full); continue; }
      if (!stat.isFile()) continue;
      const kind = opts.kindFor ? opts.kindFor(rel, stat) : kindFor(rel, opts);
      const bucket = totals.by_kind[kind] ||= emptyCounter();
      const counted = addStat(bucket, stat, seen);
      let info = deviceInfo.get(String(stat.dev));
      if (!info) { info = filesystemFor(current); deviceInfo.set(String(stat.dev), info); }
      addToDevice(devices, stat.dev, info, kind, bucket, stat, counted);
    }
  }
  for (const [kind, counter] of Object.entries(totals.by_kind)) {
    for (const k of ["files", "logical_bytes", "physical_bytes", "duplicate_files", "duplicate_logical_bytes", "duplicate_physical_bytes", "unknown_physical_files"]) {
      totals[k] = (totals[k] || 0) + counter[k];
    }
  }
  return { ...totals, devices, unknown };
}

function discoverCheckouts(roots, maxDepth = 6) {
  const found = [];
  const walk = (dir, depth) => {
    if (depth > maxDepth) return;
    let entries;
    try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch { return; }
    if (entries.some((entry) => entry.name === ".git")) found.push(path.resolve(dir));
    for (const entry of entries) {
      if (!entry.isDirectory()) continue;
      if (entry.name === ".git" || entry.name === "node_modules" || entry.name === "target" ||
          entry.name === ".cache" || entry.name === ".venv" || entry.name === "vendor") continue;
      walk(path.join(dir, entry.name), depth + 1);
    }
  };
  for (const root of roots) walk(path.resolve(root), 0);
  return [...new Set(found)].sort();
}

function gitCommonDir(checkout) {
  const raw = sh("git", ["-C", checkout, "rev-parse", "--path-format=absolute", "--git-common-dir"]);
  if (!raw) return null;
  return path.resolve(checkout, raw);
}

function gitBranch(checkout) {
  return sh("git", ["-C", checkout, "branch", "--show-current"]) || "";
}

function readVfsReferences(casRoot, vfsRoots) {
  const roots = new Set();
  const rootsDir = path.join(casRoot, "roots");
  try {
    for (const name of fs.readdirSync(rootsDir)) {
      const file = path.join(rootsDir, name);
      try {
        const target = fs.readFileSync(file, "utf8").trim();
        if (target && fs.existsSync(target)) roots.add(path.resolve(target));
      } catch { /* ignore */ }
    }
  } catch { /* no roots index */ }
  for (const root of vfsRoots) roots.add(path.resolve(root));
  const referenced = new Map();
  const dbRoots = [];
  const unknown = [];
  for (const root of roots) {
    const db = path.join(root, ".vfs-state/vfs.sqlite3");
    if (!fs.existsSync(db)) continue;
    const out = sh("sqlite3", ["-readonly", "-separator", "\t", db,
      "select 'files', content_id, size from files union all select 'cache', content_id, size from cache;"]);
    if (out === null) { unknown.push({ path: db, reason: "sqlite read failed or sqlite3 unavailable" }); continue; }
    dbRoots.push({ path: root, db });
    for (const line of out.split("\n")) {
      if (!line) continue;
      const [table, cid, size] = line.split("\t");
      if (!cid) continue;
      const previous = referenced.get(cid);
      const n = Number(size) || 0;
      if (!previous || n > previous.size) referenced.set(cid, { size: n, tables: new Set([table]) });
      else previous.tables.add(table);
    }
  }
  return { roots: [...roots].sort(), dbRoots, referenced, unknown };
}

function cidObjectPath(casRoot, cid) {
  const hash = String(cid).replace(/^blake3:/, "");
  if (!/^[0-9a-f]{64}$/i.test(hash)) return null;
  return path.join(casRoot, "objects", hash.slice(0, 2), hash);
}

export function measureVfs(casRoot, vfsRoots = [], seen = new Set(), devices = {}, unknown = [], deviceInfo = new Map()) {
  const refs = readVfsReferences(casRoot, vfsRoots);
  const cas = walkTree(path.join(casRoot, "objects"), { seen, devices, unknown, deviceInfo, kindFor: (rel) => "vfs_cas" });
  const uniqueCids = new Set();
  for (const [cid, value] of refs.referenced) uniqueCids.add(cid);
  let referencedLogical = 0;
  let referencedPhysical = 0;
  let unreferencedPhysical = 0;
  let missingObjects = 0;
  const referencedObjects = new Set();
  for (const cid of uniqueCids) {
    const obj = cidObjectPath(casRoot, cid);
    if (!obj || !fs.existsSync(obj)) { missingObjects++; continue; }
    referencedObjects.add(obj);
    const stat = fs.lstatSync(obj);
    referencedLogical += refs.referenced.get(cid)?.size || Number(stat.size || 0);
    referencedPhysical += Number(stat.blocks || 0) * 512;
  }
  for (const kind of Object.values(cas.by_kind)) { /* physical already counted globally */ }
  const objectFiles = [];
  const objectsRoot = path.join(casRoot, "objects");
  const stack = [objectsRoot];
  while (stack.length) {
    const dir = stack.pop();
    let entries;
    try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch { continue; }
    for (const entry of entries) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) { stack.push(full); continue; }
      if (!entry.isFile()) continue;
      objectFiles.push(full);
    }
  }
  const referencedInodes = new Set();
  for (const obj of referencedObjects) {
    try { const st = fs.lstatSync(obj); referencedInodes.add(fileKey(st)); } catch { /* missing already counted */ }
  }
  const unreferencedSeen = new Set();
  for (const obj of objectFiles) {
    let st;
    try { st = fs.lstatSync(obj); } catch { unknown.push({ path: obj, reason: "unreadable CAS object" }); continue; }
    const key = fileKey(st);
    if (referencedInodes.has(key) || unreferencedSeen.has(key)) continue;
    unreferencedSeen.add(key);
    unreferencedPhysical += Number(st.blocks || 0) * 512;
  }
  const rootMetadata = { by_kind: {} };
  for (const root of vfsRoots) {
    const measured = walkTree(root, {
      seen, devices, unknown, deviceInfo,
      skip: [".git"],
      kindFor: (rel) => rel.startsWith(".vfs-state/") || rel.startsWith(".fungos/") ? "vfs_metadata" : "vfs_materialization",
    });
    for (const [kind, counter] of Object.entries(measured.by_kind || {})) {
      const bucket = rootMetadata.by_kind[kind] ||= emptyCounter();
      for (const k of Object.keys(emptyCounter())) bucket[k] += counter[k] || 0;
    }
  }
  return {
    cas_root: path.resolve(casRoot),
    roots_indexed: refs.roots.length,
    roots_scanned: refs.dbRoots.length,
    unique_cids: uniqueCids.size,
    unique_cid_logical_bytes: referencedLogical,
    referenced_cid_logical_bytes: referencedLogical,
    referenced_cid_physical_bytes: referencedPhysical,
    cas_unique_cid_logical_bytes: cas.logical_bytes || 0,
    cas_object_files: cas.files || 0,
    cas_logical_bytes: cas.logical_bytes || 0,
    cas_physical_bytes: cas.physical_bytes || 0,
    cas_by_kind: cas.by_kind || {},
    cas_duplicate_physical_bytes: cas.duplicate_physical_bytes || 0,
    unreferenced_cid_physical_bytes: unreferencedPhysical,
    missing_cid_objects: missingObjects,
    root_metadata: rootMetadata,
    unknown_reference_reads: refs.unknown,
  };
}

function aggregateDevices(devices, unknown) {
  return Object.values(devices).sort((a, b) => String(a.dev).localeCompare(String(b.dev))).map((device) => ({
    ...device,
    shared_reflink_bytes: null,
    shared_reflink_status: "unmeasured",
    shared_reflink_reason: /apfs|btrfs|xfs/i.test(device.fstype || "")
      ? "filesystem exposes copy-on-write sharing but no portable per-file shared-extent API"
      : "filesystem does not expose per-file shared/reflink allocation",
  }));
}

function usage() {
  console.log("usage: storage-accounting.mjs --node NAME [--root DIR]... [--inventory INVENTORY.json] [--cas DIR] [--vfs-root DIR]... [--out FILE] [--unreachable] [--expected-filesystem FS]");
}

function parseArgs(argv) {
  const out = { roots: [], vfsRoots: [], node: os.hostname(), cas: path.join(os.homedir(), ".local/share/fungos-vfs"), out: null, inventory: null, unreachable: false, expectedFilesystem: null };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--node") out.node = argv[++i];
    else if (a === "--root") out.roots.push(argv[++i]);
    else if (a === "--vfs-root") out.vfsRoots.push(argv[++i]);
    else if (a === "--cas") out.cas = argv[++i];
    else if (a === "--inventory") out.inventory = argv[++i];
    else if (a === "--out") out.out = argv[++i];
    else if (a === "--unreachable") out.unreachable = true;
    else if (a === "--expected-filesystem") out.expectedFilesystem = argv[++i];
    else if (a === "--help") { usage(); process.exit(0); }
    else throw new Error(`unknown argument ${a}`);
  }
  if (!out.roots.length) out.roots = [path.join(os.homedir(), "work"), path.join(os.homedir(), "src")].filter((p) => fs.existsSync(p));
  return out;
}

export function measureNode(opts) {
  const seen = new Set();
  const devices = {};
  const unknown = [];
  if (opts.unreachable) {
    return {
      schema: SCHEMA,
      node: opts.node,
      hostname: os.hostname(),
      reachable: false,
      expected_filesystem: opts.expectedFilesystem || "unknown",
      detected_filesystem: "unknown",
      generated_at: new Date().toISOString(),
      totals: { logical_bytes: null, physical_bytes: null, by_kind: {}, unknown_physical_attribution: ["node unreachable; no local filesystem or allocation API available"] },
      filesystems: [],
      checkouts: [],
      vfs: { cas_root: opts.cas, unique_cid_logical_bytes: null, cas_physical_bytes: null, unreferenced_cid_physical_bytes: null, status: "unknown-unreachable" },
      reclaimable: { cache_physical_bytes: null, unreferenced_cas_physical_bytes: null, candidate_bytes: null, requires_verified_backup: true },
      notes: ["No destructive cleanup performed. Physical attribution intentionally unknown."],
    };
  }
  let checkouts;
  if (opts.inventory) {
    const inv = JSON.parse(fs.readFileSync(opts.inventory, "utf8"));
    checkouts = [...new Set((inv.repositories || []).filter((r) => r.path).map((r) => path.resolve(r.path)))];
  } else {
    checkouts = discoverCheckouts(opts.roots);
  }
  checkouts = checkouts.filter((p) => !p.includes(`${path.sep}.git${path.sep}`));
  const checkoutRows = [];
  const commonDirs = new Set();
  for (const checkout of checkouts) {
    const work = walkTree(checkout, { seen, devices, unknown, skip: [".git"], cache: true, kindFor: (rel) => isCachePath(rel) ? "cache" : "native_materialization" });
    const common = gitCommonDir(checkout);
    let git = { by_kind: {} };
    if (common && !commonDirs.has(common)) {
      commonDirs.add(common);
      git = walkTree(common, { seen, devices, unknown, kindFor: (rel) => rel.startsWith("objects/") ? "git_objects" : "git_metadata" });
    }
    const pick = (counter, kind) => counter.by_kind?.[kind] || emptyCounter();
    checkoutRows.push({
      path: checkout,
      branch: gitBranch(checkout),
      logical_bytes: work.logical_bytes + (git.logical_bytes || 0),
      physical_bytes: work.physical_bytes + (git.physical_bytes || 0),
      native_materialization: pick(work, "native_materialization"),
      cache: pick(work, "cache"),
      git_objects: pick(git, "git_objects"),
      git_metadata: pick(git, "git_metadata"),
      duplicate_physical_bytes: work.duplicate_physical_bytes + (git.duplicate_physical_bytes || 0),
    });
  }
  const deviceInfo = new Map();
  // Re-measure is avoided: checkout walks above used their own device map only for
  // metadata. Pass a shared deviceInfo on the VFS walk; checkout device rows were
  // already attributed by their first-seen device path.
  const vfs = measureVfs(opts.cas, opts.vfsRoots, seen, devices, unknown, deviceInfo);
  const byKind = {};
  for (const row of checkoutRows) {
    for (const kind of ["native_materialization", "cache", "git_objects", "git_metadata"]) {
      const bucket = byKind[kind] ||= emptyCounter();
      for (const k of Object.keys(emptyCounter())) bucket[k] += row[kind]?.[k] || 0;
    }
  }
  for (const source of [vfs.cas_by_kind || {}, vfs.root_metadata.by_kind || {}]) {
    for (const [kind, counter] of Object.entries(source)) {
      const bucket = byKind[kind] ||= emptyCounter();
      for (const k of Object.keys(emptyCounter())) bucket[k] += counter[k] || 0;
    }
  }
  const totals = {
    logical_bytes: Object.values(byKind).reduce((n, c) => n + (c.logical_bytes || 0), 0),
    physical_bytes: Object.values(byKind).reduce((n, c) => n + (c.physical_bytes || 0), 0),
    by_kind: byKind,
    unknown_physical_files: Object.values(byKind).reduce((n, c) => n + (c.unknown_physical_files || 0), 0),
    duplicate_physical_bytes: Object.values(byKind).reduce((n, c) => n + (c.duplicate_physical_bytes || 0), 0),
  };
  const filesystems = aggregateDevices(devices, unknown);
  const candidate = (byKind.cache?.physical_bytes || 0) + (vfs.unreferenced_cid_physical_bytes || 0);
  return {
    schema: SCHEMA,
    node: opts.node,
    hostname: os.hostname(),
    reachable: true,
    generated_at: new Date().toISOString(),
    totals,
    filesystems,
    checkouts: checkoutRows,
    vfs,
    reclaimable: {
      cache_physical_bytes: byKind.cache?.physical_bytes || 0,
      unreferenced_cas_physical_bytes: vfs.unreferenced_cid_physical_bytes || 0,
      candidate_bytes: candidate,
      requires_verified_backup: true,
      destructive_cleanup_performed: false,
    },
    unknown_physical_attribution: unknown,
    notes: [
      "Physical bytes use POSIX st_blocks*512. Hardlinks and duplicate (dev,inode) are counted once.",
      "Clones/reflinks are not double-counted by inode, but shared extents are not measurable through a portable API; null means unknown, not zero.",
      "No gc, eviction, reset, clean, or deletion was performed.",
    ],
  };
}

function main(argv) {
  const opts = parseArgs(argv);
  const result = measureNode(opts);
  const text = JSON.stringify(result, null, 2) + "\n";
  if (opts.out && opts.out !== "-") fs.writeFileSync(opts.out, text);
  else process.stdout.write(text);
}

if (process.argv[1] === "-" || (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(new URL(import.meta.url).pathname))) {
  try { main(process.argv.slice(2)); }
  catch (error) { console.error(`storage-accounting: ${error.message}`); process.exitCode = 2; }
}
