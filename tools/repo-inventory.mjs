#!/usr/bin/env node
/**
 * Desktop-wide repository inventory.
 *
 * Reads existing sources only: Desktop project rows, local git metadata, and the
 * canonical GitMyc refs database. It creates no registry and changes no ref.
 *
 *   node tools/repo-inventory.mjs --root "$HOME/work" --root "$HOME/src" --json
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export const SCHEMA = "fpl.desktop.repo-inventory@1";
const SKIP = new Set([".git", "target", "node_modules", ".venv", "vendor", ".cache", ".next", "dist"]);

export function normalizeRemote(remote) {
  if (!remote) return null;
  let body = remote.trim();
  const scheme = /^([a-z][a-z0-9+.-]*):\/\//i.exec(body);
  if (scheme && !["https", "http", "ssh", "git"].includes(scheme[1].toLowerCase())) return null;
  for (const prefix of ["https://", "http://", "ssh://", "git://"]) {
    if (body.startsWith(prefix)) { body = body.slice(prefix.length); break; }
  }
  const at = body.indexOf("@");
  const slashBeforeAt = body.indexOf("/");
  if (at >= 0 && (slashBeforeAt < 0 || at < slashBeforeAt)) body = body.slice(at + 1);
  const colon = body.indexOf(":");
  let host, rest;
  if (colon >= 0 && !body.includes("://") && !body.slice(0, colon).includes("/")) {
    host = body.slice(0, colon); rest = body.slice(colon + 1);
  } else {
    const slash = body.indexOf("/"); if (slash < 0) return null;
    host = body.slice(0, slash); rest = body.slice(slash + 1);
  }
  host = host.split("@").pop().split(":")[0].toLowerCase();
  rest = rest.replace(/^\/+|\/+$/g, "").replace(/\.git$/, "");
  if (!host || !rest.includes("/")) return null;
  const parts = rest.split("/").filter(Boolean);
  if (parts.length < 2) return null;
  return { host, project: `${parts[0].toLowerCase()}/${parts[1].toLowerCase()}` };
}

export function classifyStatus(porcelainZ) {
  const rows = porcelainZ.split("\0").filter(Boolean);
  const out = { staged: 0, unstaged: 0, untracked: 0, conflicted: 0 };
  for (const row of rows) {
    const xy = row.slice(0, 2);
    if (xy === "??") { out.untracked += 1; continue; }
    if (/^(DD|AU|UD|UA|DU|AA|UU)$/.test(xy)) { out.conflicted += 1; continue; }
    if (xy[0] !== " " && xy[0] !== "?") out.staged += 1;
    if (xy[1] !== " " && xy[1] !== "?") out.unstaged += 1;
  }
  return out;
}

export function redactRemote(remote) {
  if (!remote) return remote;
  return String(remote)
    .replace(/\/\/[^/@\s]+@/g, "//<redacted>@")
    .replace(/([?&](?:token|key|password|secret)=)[^&\s]+/gi, "$1<redacted>");
}

export function branchPolicy(branch) {
  if (branch === "main" || branch === "master") return "protected";
  if (branch && /^(feat|fix|pi|release|integration)\//.test(branch)) return "feature";
  return "unmapped";
}

function git(pathname, args) {
  try {
    return execFileSync("git", ["-C", pathname, ...args], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim();
  } catch { return null; }
}

function gitRaw(pathname, args) {
  try {
    return execFileSync("git", ["-C", pathname, ...args], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] });
  } catch { return null; }
}

function findGitRoots(root, maxDepth, depth = 0, out = new Set()) {
  if (depth > maxDepth) return out;
  let entries;
  try { entries = fs.readdirSync(root, { withFileTypes: true }); } catch { return out; }
  for (const entry of entries) {
    if (entry.name === ".git") { out.add(path.resolve(root)); continue; }
    if (!entry.isDirectory() || SKIP.has(entry.name)) continue;
    findGitRoots(path.join(root, entry.name), maxDepth, depth + 1, out);
  }
  return out;
}

function worktreesFor(root) {
  const raw = git(root, ["worktree", "list", "--porcelain"]);
  if (!raw) return [{ path: root, head: git(root, ["rev-parse", "HEAD"]), branch: git(root, ["branch", "--show-current"]) || null, primary: true }];
  const rows = [];
  let row = null;
  for (const line of raw.split("\n")) {
    if (line.startsWith("worktree ")) { if (row) rows.push(row); row = { path: line.slice(9), head: null, branch: null, primary: rows.length === 0 }; }
    else if (row && line.startsWith("HEAD ")) row.head = line.slice(5);
    else if (row && line.startsWith("branch refs/heads/")) row.branch = line.slice("branch refs/heads/".length);
  }
  if (row) rows.push(row);
  return rows;
}

function readDesktopRows(home) {
  const base = path.join(home, ".config/fungos/desktops");
  const desktops = [];
  let files = [];
  try { files = fs.readdirSync(base).filter((name) => name.endsWith(".toml")); } catch { return desktops; }
  for (const file of files) {
    const id = file.slice(0, -5);
    const text = fs.readFileSync(path.join(base, file), "utf8");
    const projects = [];
    let current = null;
    for (const line of text.split("\n")) {
      if (/^\s*\[\[project\]\]\s*$/.test(line)) { if (current) projects.push(current); current = {}; continue; }
      if (!current) continue;
      const match = /^\s*(project|path)\s*=\s*"([^"]*)"/.exec(line);
      if (match) current[match[1]] = match[2];
    }
    if (current) projects.push(current);
    desktops.push({ id, projects });
  }
  return desktops;
}

function readGitMycRefs(file) {
  if (!file || !fs.existsSync(file)) return { repos: {}, refs: [] };
  try {
    const text = execFileSync("sqlite3", ["-json", file, "select repo,name,sha,updated_at from refs order by repo,name"], { encoding: "utf8" });
    const refs = text.trim() ? JSON.parse(text) : [];
    const repos = {};
    for (const ref of refs) (repos[ref.repo] ||= []).push(ref);
    return { repos, refs };
  } catch { return { repos: {}, refs: [] }; }
}

export function alertKey(alert, fallbackDevice = "") {
  const device = alert.node || alert.device || fallbackDevice;
  const project = alert.project || "";
  const target = alert.path ? path.resolve(alert.path) : "";
  return `${device}\0${alert.desktop || ""}\0${project}\0${target}`;
}

function lookupAlert(alerts, row, device) {
  const exact = alerts.get(alertKey({ ...row, node: device }, device));
  if (exact) return exact;
  // Desktop rows are not guaranteed for every scanned checkout; fall back to
  // the stable (device, project, path) portion rather than dropping the alert.
  for (const alert of alerts.values()) {
    if ((alert.node || alert.device || device) !== device) continue;
    if (alert.project !== row.project) continue;
    if (!alert.path || path.resolve(alert.path) !== path.resolve(row.path)) continue;
    return alert;
  }
  return null;
}

function parseAlertValue(value) {
  if (!value || typeof value !== "object") return null;
  return value.alert && typeof value.alert === "object" ? value.alert : value;
}

function readAlertFile(file, out) {
  let stat;
  try { stat = fs.statSync(file); } catch { return; }
  if (stat.isDirectory()) {
    for (const name of fs.readdirSync(file)) {
      if (name.endsWith(".json")) readAlertFile(path.join(file, name), out);
    }
    return;
  }
  try {
    const value = parseAlertValue(JSON.parse(fs.readFileSync(file, "utf8")));
    if (value && value.schema === "fpl.worktree-alert/v1") out.push(value);
  } catch { /* a receipt directory may contain non-alert JSON */ }
}

export function readAlertRecords({ alertPaths = [], recordsDb = null, book = null } = {}) {
  const alerts = [];
  for (const file of alertPaths) readAlertFile(file, alerts);
  if (recordsDb && fs.existsSync(recordsDb)) {
    try {
      const where = book
        ? `schema_id='fpl.worktree-alert/v1' and deleted=0 and book_id='${String(book).replaceAll("'", "''")}'`
        : "schema_id='fpl.worktree-alert/v1' and deleted=0";
      const text = execFileSync("sqlite3", ["-json", recordsDb, `select fields from records where ${where}`], { encoding: "utf8" });
      if (text.trim()) for (const row of JSON.parse(text)) {
        try {
          const value = parseAlertValue(typeof row.fields === "string" ? JSON.parse(row.fields) : row.fields);
          if (value && value.schema === "fpl.worktree-alert/v1") alerts.push(value);
        } catch { /* ignore one malformed record; never fail the whole projection */ }
      }
    } catch { /* sqlite3 absent or not a records DB */ }
  }
  const byKey = new Map();
  for (const alert of alerts) {
    const key = alertKey(alert);
    const previous = byKey.get(key);
    const stamp = Number(alert.last_seen_ms || alert.emitted_at_ms || 0);
    const previousStamp = Number(previous?.last_seen_ms || previous?.emitted_at_ms || 0);
    if (!previous || stamp >= previousStamp) byKey.set(key, alert);
  }
  return byKey;
}

export function inventory({ roots, home = os.homedir(), maxDepth = 4, gitmycRefs = path.join(home, "gitmyc/refs.sqlite3"), alertPaths = [], recordsDb = null, book = null, storage = null } = {}) {
  const canonical = readGitMycRefs(gitmycRefs);
  const alerts = readAlertRecords({ alertPaths, recordsDb, book });
  const device = process.env.MYCELIUM_DEVICE || os.hostname();
  const desktops = readDesktopRows(home);
  const repoRoots = new Set();
  for (const root of roots) for (const found of findGitRoots(root, maxDepth)) repoRoots.add(found);
  for (const desktop of desktops) for (const row of desktop.projects) if (row.path) {
    const resolved = path.resolve(row.path.replace(/^~(?=\/|$)/, home));
    if (fs.existsSync(resolved)) for (const found of findGitRoots(resolved, 0)) repoRoots.add(found);
  }
  const desktopByPath = new Map();
  for (const desktop of desktops) for (const project of desktop.projects) {
    if (project.path) desktopByPath.set(path.resolve(project.path), desktop.id);
  }
  const storageByPath = new Map();
  for (const checkout of storage?.checkouts || []) if (checkout.path) storageByPath.set(path.resolve(checkout.path), checkout);
  const rows = [];
  const tops = new Set();
  const seenPaths = new Set();
  for (const root of [...repoRoots].sort()) {
    const top = git(root, ["rev-parse", "--show-toplevel"]) || root;
    if (tops.has(top)) continue;
    tops.add(top);
    for (const wt of worktreesFor(top)) {
      const resolvedPath = path.resolve(wt.path);
      if (seenPaths.has(resolvedPath)) continue;
      seenPaths.add(resolvedPath);
      const branch = wt.branch || git(wt.path, ["branch", "--show-current"]) || null;
      const status = classifyStatus(gitRaw(wt.path, ["status", "--porcelain=v1", "-z"]) || "");
      const remote = git(wt.path, ["remote", "get-url", "origin"]);
      const normalized = normalizeRemote(remote);
      const mapped = normalized ? canonical.repos[normalized.project] : null;
      const policy = branchPolicy(branch);
      const row = {
        project: normalized?.project || `path:${path.resolve(wt.path)}`,
        host: normalized?.host || null,
        mapping: mapped ? { source: "gitmyc", repo: normalized.project, refs: mapped.length } : normalized ? { source: "remote-unmapped" } : { source: "local-only" },
        path: wt.path,
        role: wt.primary ? "primary" : "worktree",
        branch,
        head: wt.head,
        policy,
        managed_write: policy === "protected" ? "deny" : policy === "feature" ? "allow" : "review",
        dirty: status.staged + status.unstaged + status.untracked + status.conflicted > 0,
        ...status,
        remote: redactRemote(remote),
      };
      row.desktop = desktopByPath.get(resolvedPath) || null;
      row.alert = lookupAlert(alerts, row, device);
      row.storage = storageByPath.get(resolvedPath) || null;
      rows.push(row);
    }
  }
  const summary = {
    schema: SCHEMA,
    generated_at: new Date().toISOString(),
    device,
    roots,
    gitmyc_refs: gitmycRefs,
    desktops,
    counts: {
      repositories: new Set(rows.map((row) => row.project)).size,
      checkouts: rows.length,
      dirty: rows.filter((row) => row.dirty).length,
      staged: rows.reduce((n, row) => n + row.staged, 0),
      unstaged: rows.reduce((n, row) => n + row.unstaged, 0),
      untracked: rows.reduce((n, row) => n + row.untracked, 0),
      conflicted: rows.reduce((n, row) => n + row.conflicted, 0),
      protected: rows.filter((row) => row.policy === "protected").length,
      local_only: rows.filter((row) => row.mapping.source === "local-only").length,
      alerts: rows.filter((row) => row.alert).length,
      alert_dirty: rows.filter((row) => row.alert?.kind === "dirty").length,
      alert_unreplicated: rows.filter((row) => row.alert?.unreplicated === true).length,
      alert_stale: rows.filter((row) => row.alert?.stale === true).length,
      storage_logical_bytes: rows.reduce((n, row) => n + Number(row.storage?.logical_bytes || 0), 0),
      storage_physical_bytes: rows.reduce((n, row) => n + Number(row.storage?.physical_bytes || 0), 0),
      storage_unique_cid_bytes: Number(storage?.vfs?.unique_cid_logical_bytes || 0),
      storage_cache_bytes: rows.reduce((n, row) => n + Number(row.storage?.cache?.physical_bytes || 0), 0),
      storage_reclaimable_bytes: Number(storage?.reclaimable?.candidate_bytes || 0),
      storage_cas_physical_bytes: Number(storage?.vfs?.cas_physical_bytes || 0),
      storage_unknown_attribution: Number(storage?.unknown_physical_attribution?.length || 0) || rows.filter((row) => row.storage?.unknown_physical_attribution === true).length,
    },
    repositories: rows,
  };
  return summary;
}

function take(args, name, fallback = null) {
  const index = args.indexOf(name);
  if (index < 0) return fallback;
  const value = args[index + 1]; args.splice(index, 2); return value;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const args = process.argv.slice(2);
  const roots = [];
  while (args.includes("--root")) roots.push(take(args, "--root"));
  if (!roots.length) roots.push(path.join(os.homedir(), "work"), path.join(os.homedir(), "src"));
  const out = take(args, "--out");
  const maxDepth = Number(take(args, "--max-depth", "4"));
  const refs = take(args, "--gitmyc-refs", path.join(os.homedir(), "gitmyc/refs.sqlite3"));
  const alertPaths = [];
  while (args.includes("--alerts")) alertPaths.push(take(args, "--alerts"));
  const recordsDb = take(args, "--records-db");
  const book = take(args, "--book");
  const storageFile = take(args, "--storage");
  const storage = storageFile ? JSON.parse(fs.readFileSync(storageFile, "utf8")) : null;
  const summary = inventory({ roots, maxDepth, gitmycRefs: refs, alertPaths, recordsDb, book, storage });
  const text = `${JSON.stringify(summary, null, 2)}\n`;
  if (out) { fs.mkdirSync(path.dirname(out), { recursive: true }); fs.writeFileSync(out, text); }
  process.stdout.write(text);
}
