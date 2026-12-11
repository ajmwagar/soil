#!/usr/bin/env node
/**
 * Node fallback for the Mush extension harness. Bun is not installed on every
 * worker; Pi already ships jiti, so the same TypeScript can be loaded without a
 * second build step.
 *
 *   MUSH_BIN=$HOME/.local/bin/mush node integrations/pi/harness-node.mjs
 */
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
const PI_ROOT = process.env.PI_ROOT || "/usr/local/lib/node_modules/@earendil-works/pi-coding-agent";
const { createJiti } = require(join(PI_ROOT, "node_modules/jiti"));
const typebox = pathToFileURL(join(PI_ROOT, "node_modules/typebox/build/index.mjs")).href;
const here = resolve(new URL(".", import.meta.url).pathname);
const mush = process.env.MUSH_BIN || "mush";
const probe = spawnSync(mush, ["--version"], { encoding: "utf8" });
if (probe.error) {
  console.log("harness-node: no mush binary; skipping");
  process.exit(0);
}

const work = mkdtempSync(join(tmpdir(), "mush-harness-node-"));
const scratch = join(work, "vfs");
const modulePath = join(work, "mush.ts");
writeFileSync(
  modulePath,
  readFileSync(join(here, "mush.ts"), "utf8").replace('from "typebox"', `from ${JSON.stringify(typebox)}`),
);

function seed(command) {
  const result = spawnSync(mush, ["--root", scratch, "sh", "-c", command], { encoding: "utf8" });
  if (result.status !== 0) throw new Error(`seed failed: ${result.stderr}`);
}
seed('mkdir /project /wt-a /wt-b');
seed('write /project/a.txt one');
seed('write /project/b.txt two');
seed('write /wt-a/a.txt base');
seed('write /wt-b/a.txt other');

const tools = new Map();
let active = [];
const pi = {
  registerCommand() {},
  registerTool(tool) { tools.set(tool.name, tool); },
  on() {},
  getActiveTools: () => active,
  setActiveTools(names) { active = [...names]; },
};
process.env.MUSH_ROOT = scratch;
process.env.MUSH_BIN = mush;
process.env.MUSH_TIMEOUT = "60";
const mod = await createJiti(import.meta.url, { interopDefault: true }).import(modulePath);
(mod.default || mod)(pi);

let failures = 0;
function check(name, got, want, error = false) {
  const actual = `${error ? "[error] " : ""}${got}`;
  const expected = `${error ? "[error] " : ""}${want}`;
  if (actual === expected) console.log(`ok   ${name}`);
  else { failures += 1; console.log(`FAIL ${name}\n  want ${JSON.stringify(expected)}\n  got  ${JSON.stringify(actual)}`); }
}
async function call(name, params) {
  const tool = tools.get(name);
  if (!tool) throw new Error(`tool ${name} is not registered`);
  const result = await tool.execute("harness", params);
  return { text: String(result.content?.[0]?.text ?? ""), error: Boolean(result.details?.isError) };
}

for (const name of ["mush", "vfs_read", "vfs_write", "vfs_edit", "vfs_grep", "vfs_find", "vfs_ls", "vfs_diff", "vfs_json", "vfs_worktree", "build", "soil_repl", "shroud_shell"]) {
  check(`registers ${name}`, tools.has(name) ? "yes" : "no", "yes");
}

let r = await call("vfs_read", { path: "/project/a.txt" });
check("read exposes revision", /v1 blake3:[0-9a-f]+/.test(r.text) ? "revision" : r.text, "revision");
r = await call("vfs_write", { path: "/project/cas.txt", content: "one" });
check("write returns revision", /v1 blake3:[0-9a-f]+/.test(r.text) ? "revision" : r.text, "revision");
r = await call("vfs_write", { path: "/project/cas.txt", content: "x", expected_revision: "v999" });
check("stale write refused", r.text.includes("revision conflict") ? "conflict" : r.text, "conflict", true);
r = await call("vfs_write", { path: "/project/cas.txt", content: "two", expected_revision: "v1" });
check("current write accepted", r.error ? r.text : "ok", "ok");
r = await call("vfs_edit", { path: "/project/cas.txt", old_string: "two", new_string: "three", expected_revision: "v1" });
check("stale edit refused", r.text.includes("revision conflict") ? "conflict" : r.text, "conflict", true);
r = await call("vfs_read", { path: "/../cas.txt" });
check("path traversal refused", r.text.includes("traversal") ? "refused" : r.text, "refused", true);

r = await call("vfs_worktree", { action: "create", path: "/wt-a", id: "task-a", thread: "task-a" });
check("worktree create", r.text.includes("thread=task-a") ? "created" : r.text, "created");
r = await call("vfs_worktree", { action: "create", path: "/wt-b", id: "task-b", thread: "task-b" });
check("second worktree", r.text.includes("thread=task-b") ? "created" : r.text, "created");
r = await call("vfs_worktree", { action: "diff", left: "task-a", right: "task-b" });
check("worktree diff", r.text.includes("~ a.txt") ? "diff" : r.text, "diff");
r = await call("vfs_worktree", { action: "revoke", id: "task-a", thread: "task-a" });
check("revoke preserves snapshot", r.text.includes("snapshot retained") && r.text.includes("task-a.json") ? "preserved" : r.text, "preserved");
r = await call("vfs_worktree", { action: "show", id: "task-a" });
check("identity survives revoke", r.text.includes("task-a") ? "kept" : r.text, "kept");

r = await call("soil_repl", { action: "eval", source: "(+ 1 2)" });
check("soil repl fails closed", r.text.includes("refused") ? "refused" : r.text, "refused", true);
r = await call("shroud_shell", { action: "status" });
check("shroud shell fails closed", r.text.includes("refused") ? "refused" : r.text, "refused", true);

rmSync(work, { recursive: true, force: true });
if (failures) { console.log(`\n${failures} check(s) failed`); process.exit(1); }
console.log("\nall checks passed");
