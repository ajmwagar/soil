#!/usr/bin/env node
/**
 * Dirty-worktree burndown classifier.
 *
 * Consumes the read-only Desktop repository inventory and existing Pi fleet
 * session files. It never changes a checkout, ref, index, or remote.
 *
 *   node tools/dirty-burndown.mjs \
 *     --inventory receipts/dirty-burndown-1211/before-inventory.json \
 *     --out receipts/dirty-burndown-1211
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export const SCHEMA = "fpl.dirty-burndown@1";
export const CLASSIFICATION_SCHEMA = "fpl.dirty-burndown.classification@1";

const GENERATED = /(^|\/)(target|target-[^/]+|node_modules|dist|build|\.cache|\.venv|__pycache__|\.pytest_cache|\.mypy_cache|vendor|run)(\/|$)|(^|\/)[^/]+\.(log|tmp|rlib|rmeta|o|so|dylib|pyc|png|jpg|jpeg|webp)$/i;
const EVIDENCE = /(^|\/)(receipts?|docs?|artifacts?|fixtures?)(\/|$)|\.(md|json|txt|patch|bundle|sha256)$/i;
const GLOBAL_CWDS = new Set([
  path.resolve(os.homedir()),
  path.resolve(os.homedir(), "src"),
  path.resolve(os.homedir(), "work"),
]);

export function classifyPath(file) {
  if (GENERATED.test(file)) return "generated";
  if (EVIDENCE.test(file)) return "evidence";
  return "source";
}

export function branchPolicy(branch) {
  if (branch === "main" || branch === "master") return "protected";
  if (branch && /^(feat|fix|pi|release|integration)\//.test(branch)) return "feature";
  return "unmapped";
}

export function matchActiveSessions(checkoutPath, sessions) {
  const target = path.resolve(checkoutPath);
  return sessions.filter((session) => {
    if (!session || !session.cwd) return false;
    if (session.phase === "finished" || session.phase === "failed") return false;
    const cwd = path.resolve(session.cwd);
    if (GLOBAL_CWDS.has(cwd)) return false;
    return target === cwd || target.startsWith(cwd + path.sep);
  });
}

function gitFiles(checkoutPath) {
  let raw;
  try {
    raw = execFileSync("git", ["-C", checkoutPath, "status", "--porcelain=v1", "-z"], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
      timeout: 10_000,
    });
  } catch {
    return [];
  }
  return raw.split("\0").filter(Boolean).map((row) => {
    const xy = row.slice(0, 2);
    const file = row.slice(3);
    let status = "unstaged";
    if (xy === "??") status = "untracked";
    else if (/^(DD|AU|UD|UA|DU|AA|UU)$/.test(xy)) status = "conflicted";
    else if (xy[0] !== " " && xy[0] !== "?") status = "staged";
    return { status, file, kind: classifyPath(file) };
  });
}

export function reviewReadiness(row, files, activeSessions) {
  if (row.conflicted) return "blocked-conflict";
  if (activeSessions.length) return "active-owner";
  if (row.policy === "protected") return "protected-branch";
  if (row.mapping?.source === "local-only") return "local-only-needs-remote-decision";
  const source = files.filter((f) => f.kind === "source");
  const evidence = files.filter((f) => f.kind === "evidence");
  if (files.length && !source.length && !evidence.length) return "generated-only";
  if (branchPolicy(row.branch) === "feature") return "review-candidate";
  return "needs-owner";
}

function readSessions(dir) {
  let names = [];
  try { names = fs.readdirSync(dir).filter((name) => name.endsWith(".json")); } catch { return []; }
  const sessions = [];
  for (const name of names) {
    try { sessions.push(JSON.parse(fs.readFileSync(path.join(dir, name), "utf8"))); } catch { /* ignore */ }
  }
  return sessions;
}

export function classifyInventory(inventory, sessions = []) {
  const checkouts = [];
  for (const row of inventory.repositories || []) {
    if (!row.dirty) continue;
    const files = gitFiles(row.path);
    const matched = matchActiveSessions(row.path, sessions);
    const source = files.filter((f) => f.kind === "source").map((f) => f.file);
    const evidence = files.filter((f) => f.kind === "evidence").map((f) => f.file);
    const generated = files.filter((f) => f.kind === "generated").map((f) => f.file);
    const active = matched.map((s) => ({ pid: s.pid, name: s.name, phase: s.phase, sessionId: s.sessionId }));
    const owner = active.length ? active.map((s) => `${s.name}:${s.pid}`).join(",") : (row.branch || row.project);
    const readiness = reviewReadiness(row, files, matched);
    checkouts.push({
      project: row.project,
      branch: row.branch,
      path: row.path,
      policy: row.policy,
      counts: { staged: row.staged, unstaged: row.unstaged, untracked: row.untracked, conflicted: row.conflicted },
      mapping: row.mapping,
      owner,
      active,
      review_readiness: readiness,
      files: { source, evidence, generated },
    });
  }
  const byReadiness = {};
  for (const checkout of checkouts) byReadiness[checkout.review_readiness] = (byReadiness[checkout.review_readiness] || 0) + 1;
  return {
    schema: CLASSIFICATION_SCHEMA,
    generated_at: new Date().toISOString(),
    dirty_count: checkouts.length,
    active_dirty: checkouts.filter((c) => c.active.length).length,
    by_readiness: byReadiness,
    checkouts,
  };
}

function renderReport(classification) {
  const lines = [
    "# Dirty worktree burndown",
    "",
    `Generated: ${classification.generated_at}`,
    `Dirty checkouts: **${classification.dirty_count}**`,
    `Active owners: **${classification.active_dirty}**`,
    "",
    "No checkout was reset, cleaned, or force-modified by this report. Active owners and protected",
    "branches are left untouched. `review-candidate` means inactive, feature-branch work with intended",
    "source/evidence files; an owner still runs tests and lands it through normal gates.",
    "",
    "## Classes",
    "",
    "| class | checkouts |",
    "| --- | ---: |",
    ...Object.entries(classification.by_readiness).sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => `| ${k} | ${v} |`),
    "",
    "## Checkouts",
    "",
    "| class | project | branch | staged/unstaged/untracked | owner | blocker / next action | path |",
    "| --- | --- | --- | --- | --- | --- | --- |",
  ];
  const action = {
    "active-owner": "owner is live; do not touch; owner commits/tests/lands",
    "blocked-conflict": "resolve conflict in owner lane before any commit",
    "protected-branch": "protected branch has local edits; owner must move them to a feature branch",
    "local-only-needs-remote-decision": "no canonical remote; preserve and obtain owner remote decision",
    "generated-only": "only generated artifacts; no intended source to commit",
    "review-candidate": "inactive feature branch; owner review/tests/land required",
    "needs-owner": "no active owner or feature branch; owner triage required",
  };
  for (const c of [...classification.checkouts].sort((a, b) => a.review_readiness.localeCompare(b.review_readiness) || a.path.localeCompare(b.path))) {
    const counts = `${c.counts.staged}/${c.counts.unstaged}/${c.counts.untracked}`;
    lines.push(`| ${c.review_readiness} | ${c.project} | ${c.branch || "(detached)"} | ${counts} | ${c.owner} | ${action[c.review_readiness]} | \`${c.path}\` |`);
  }
  lines.push("");
  return lines.join("\n");
}

function main(argv) {
  const args = { inventory: null, sessions: path.join(os.homedir(), ".pi/agent/fleet/sessions"), out: null };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--inventory") args.inventory = argv[++i];
    else if (argv[i] === "--sessions") args.sessions = argv[++i];
    else if (argv[i] === "--out") args.out = argv[++i];
    else if (argv[i] === "--help") {
      console.log("usage: dirty-burndown --inventory INVENTORY.json [--sessions DIR] [--out DIR]");
      return 0;
    }
  }
  if (!args.inventory) throw new Error("--inventory is required");
  const inventory = JSON.parse(fs.readFileSync(args.inventory, "utf8"));
  const classification = classifyInventory(inventory, readSessions(args.sessions));
  const text = JSON.stringify(classification, null, 2) + "\n";
  const report = renderReport(classification);
  if (args.out) {
    fs.mkdirSync(args.out, { recursive: true });
    fs.writeFileSync(path.join(args.out, "classification.json"), text);
    fs.writeFileSync(path.join(args.out, "REPORT.md"), report);
  }
  process.stdout.write(report);
  return 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(new URL(import.meta.url).pathname)) {
  try { process.exitCode = main(process.argv.slice(2)); }
  catch (error) { console.error(`dirty-burndown: ${error.message}`); process.exitCode = 2; }
}
