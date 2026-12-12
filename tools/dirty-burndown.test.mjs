import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { classifyInventory, classifyPath, matchActiveSessions, reviewReadiness } from "./dirty-burndown.mjs";

assert.equal(classifyPath("src/main.rs"), "source");
assert.equal(classifyPath("target/debug/app"), "generated");
assert.equal(classifyPath("target-musl/release/app"), "generated");
assert.equal(classifyPath("integrations/jupyter/__pycache__/a.pyc"), "generated");
assert.equal(classifyPath("receipts/canary.json"), "evidence");
assert.equal(classifyPath("run/agent.log"), "generated");

const sessions = [
  { pid: 1, name: "live", phase: "working", cwd: "/tmp/live-wt" },
  { pid: 2, name: "root", phase: "working", cwd: os.homedir() + "/src" },
  { pid: 3, name: "done", phase: "finished", cwd: "/tmp/done-wt" },
];
assert.equal(matchActiveSessions("/tmp/live-wt", sessions).length, 1);
assert.equal(matchActiveSessions("/tmp/live-wt/sub", sessions).length, 1);
assert.equal(matchActiveSessions("/tmp/other", sessions).length, 0);

const root = fs.mkdtempSync(path.join(os.tmpdir(), "dirty-burndown-"));
const wt = path.join(root, "feature");
fs.mkdirSync(wt);
execFileSync("git", ["-C", wt, "init", "-q"]);
execFileSync("git", ["-C", wt, "config", "user.email", "canary@example.invalid"]);
execFileSync("git", ["-C", wt, "config", "user.name", "Canary"]);
fs.writeFileSync(path.join(wt, "README.md"), "base\n");
fs.writeFileSync(path.join(wt, "main.rs"), "fn main() {}\n");
execFileSync("git", ["-C", wt, "add", "README.md", "main.rs"]);
execFileSync("git", ["-C", wt, "commit", "-qm", "base"]);
fs.writeFileSync(path.join(wt, "main.rs"), "fn main() { println!(\"changed\"); }\n");
fs.mkdirSync(path.join(wt, "target"));
fs.writeFileSync(path.join(wt, "target", "artifact"), "generated\n");
const row = { project: "o/r", branch: "feat/x", path: wt, dirty: true, staged: 0, unstaged: 1, untracked: 1, conflicted: 0, policy: "feature", mapping: { source: "gitmyc" } };
const one = classifyInventory({ repositories: [row] }, []);
assert.equal(one.dirty_count, 1);
assert.equal(one.checkouts[0].review_readiness, "review-candidate");
assert.deepEqual(one.checkouts[0].files.source, ["main.rs"]);
assert.deepEqual(one.checkouts[0].files.generated, ["target/"]);
assert.equal(reviewReadiness({ ...row, policy: "protected", branch: "main" }, [], []), "protected-branch");
assert.equal(reviewReadiness({ ...row, mapping: { source: "local-only" } }, [], []), "local-only-needs-remote-decision");
assert.equal(reviewReadiness(row, [{ kind: "generated" }], []), "generated-only");
assert.equal(reviewReadiness(row, [], sessions.slice(0, 1)), "active-owner");
console.log("dirty-burndown: ok");
