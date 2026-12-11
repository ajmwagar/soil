import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { renderManagedProfile, validateProfile, HOST_TOOLS, NATIVE_TOOLS } from "../tools/pi-native-profile.mjs";

const root = path.dirname(new URL(import.meta.url).pathname);
const profile = JSON.parse(fs.readFileSync(path.join(root, "..", "profiles", "pi.json"), "utf8"));

const tools = validateProfile(profile);
assert.deepEqual(tools.default_tools, []);
for (const name of NATIVE_TOOLS) assert.ok(tools.active_tools.includes(name), `missing ${name}`);
for (const name of HOST_TOOLS) assert.ok(!tools.active_tools.includes(name), `host tool ${name} is active`);

const plan = renderManagedProfile({ profile, root: "/tmp/pi-native-test", extension: "/canonical/integrations/pi/mush.ts" });
assert.deepEqual(plan.descriptor.settings.defaultTools, []);
assert.equal(plan.descriptor.settings.extensions.length, 0);
assert.ok(plan.descriptor.argv.includes("--no-builtin-tools"));
assert.ok(plan.descriptor.argv.includes("--no-extensions"));
assert.ok(plan.descriptor.argv.includes("--extension"));
assert.equal(plan.descriptor.env.MUSH_MANAGED, "1");
assert.equal(plan.descriptor.env.MUSH_SCOPE, "/workspace");
assert.ok(!plan.descriptor.argv.join(" ").includes("bash"));
assert.ok(!plan.descriptor.argv.join(" ").includes("--tools read"));
assert.equal(plan.descriptor.host_shell.default, "deny");
assert.equal(plan.descriptor.host_shell.shroud, "explicit-grant-only");
assert.equal(plan.descriptor.worktree.mode, "per-task");

const broken = structuredClone(profile);
broken.native_tools.active_tools.push("bash");
assert.throws(() => validateProfile(broken), /host tool bash|must not contain/);
const noDefault = structuredClone(profile);
noDefault.native_tools.default_tools = ["bash"];
assert.throws(() => validateProfile(noDefault), /default_tools must be empty/);

console.log("pi-native-profile: ok");
