#!/usr/bin/env node
/**
 * Refresh the repository inventory when existing alert records change.
 *
 * The backup crate owns VFS snapshots, Records alert writes and optional
 * Unibus publication. This watcher does not open a second Unibus session: it
 * observes the durable Records/alert files produced by that existing path and
 * refreshes the Desktop projection on a debounced change.
 *
 *   node tools/repo-inventory-watch.mjs --alerts receipts --out inventory.json
 *   node tools/repo-inventory-watch.mjs --records-db records.sqlite3 --book worktree-backup --once
 */
import fs from "node:fs";
import path from "node:path";
import { inventory } from "./repo-inventory.mjs";

function take(args, name, fallback = null) {
  const index = args.indexOf(name);
  if (index < 0) return fallback;
  const value = args[index + 1];
  args.splice(index, 2);
  return value;
}

export function refresh(options) {
  const summary = inventory(options);
  const text = `${JSON.stringify(summary, null, 2)}\n`;
  if (options.out) {
    fs.mkdirSync(path.dirname(options.out), { recursive: true });
    const temp = `${options.out}.${process.pid}.tmp`;
    fs.writeFileSync(temp, text);
    fs.renameSync(temp, options.out);
  }
  return summary;
}

function watchedPaths({ alertPaths, recordsDb }) {
  const out = new Set(alertPaths.map((value) => path.resolve(value)));
  if (recordsDb) {
    const resolved = path.resolve(recordsDb);
    out.add(resolved);
    out.add(path.dirname(resolved));
  }
  return [...out];
}

function main() {
  const args = process.argv.slice(2);
  const roots = [];
  while (args.includes("--root")) roots.push(take(args, "--root"));
  if (!roots.length) roots.push(path.join(process.env.HOME || "", "work"), path.join(process.env.HOME || "", "src"));
  const alertPaths = [];
  while (args.includes("--alerts")) alertPaths.push(take(args, "--alerts"));
  const recordsDb = take(args, "--records-db");
  const book = take(args, "--book");
  const out = take(args, "--out");
  const maxDepth = Number(take(args, "--max-depth", "4"));
  const gitmycRefs = take(args, "--gitmyc-refs", path.join(process.env.HOME || "", "gitmyc/refs.sqlite3"));
  const storageFile = take(args, "--storage");
  const storage = storageFile ? JSON.parse(fs.readFileSync(storageFile, "utf8")) : null;
  const interval = Number(take(args, "--interval", "500"));
  const once = args.includes("--once");
  const options = { roots, maxDepth, gitmycRefs, alertPaths, recordsDb, book, out, storage };

  const emit = () => {
    const summary = refresh(options);
    process.stdout.write(`${JSON.stringify({
      schema: "fpl.desktop.repo-inventory-refresh@1",
      generated_at: summary.generated_at,
      out,
      counts: summary.counts,
    })}\n`);
  };
  emit();
  if (once) return;

  let timer = null;
  const schedule = () => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => { timer = null; emit(); }, interval);
  };
  for (const target of watchedPaths(options)) {
    try { fs.watch(target, { persistent: true }, schedule); }
    catch { /* a missing optional source is not a reason to fail the others */ }
  }
  process.stdin.resume();
}

if (import.meta.url === `file://${process.argv[1]}`) main();
