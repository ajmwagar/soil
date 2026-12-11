#!/usr/bin/env node
/**
 * Render a Desktop-scoped, closed Pi tool profile.
 *
 * The profile is a declaration; this script turns it into the exact files and
 * argv for one managed session. It does not write global Pi configuration and
 * it never adds a host fallback: `defaultTools` is empty and the launch uses
 * `--no-builtin-tools`, so bash/read/write/edit/grep/find/ls are absent before
 * the extension registers its native tools.
 */
import fs from "node:fs";
import path from "node:path";

export const SCHEMA = "fpl.pi.native-tools@1";
export const NATIVE_TOOLS = [
  "mush",
  "vfs_read",
  "vfs_write",
  "vfs_edit",
  "vfs_grep",
  "vfs_find",
  "vfs_ls",
  "vfs_diff",
  "vfs_json",
  "vfs_worktree",
  "build",
  "soil_repl",
  "shroud_shell",
];
export const HOST_TOOLS = ["bash", "powershell", "read", "write", "edit", "grep", "find", "ls"];

function fail(message, detail = {}) {
  const error = new Error(message);
  error.detail = detail;
  throw error;
}

export function validateProfile(profile) {
  const tools = profile?.native_tools;
  if (!tools || tools.schema !== SCHEMA) fail("profile has no native_tools declaration", { schema: SCHEMA });
  if (tools.extension !== "integrations/pi/mush.ts") fail("native tools must use the canonical Mush extension");
  if (!Array.isArray(tools.default_tools) || tools.default_tools.length !== 0) {
    fail("default_tools must be empty: a managed profile has no startup host fallback");
  }
  if (!Array.isArray(tools.active_tools)) fail("active_tools must be a list");
  for (const name of NATIVE_TOOLS) {
    if (!tools.active_tools.includes(name)) fail(`active_tools is missing ${name}`);
  }
  for (const name of HOST_TOOLS) {
    if (tools.active_tools.includes(name)) fail(`active_tools must not contain host tool ${name}`);
    if (!tools.forbidden_tools?.includes(name)) fail(`forbidden_tools must name ${name}`);
  }
  if (tools.host_shell?.default !== "deny") fail("host_shell.default must be deny");
  if (tools.host_shell?.shroud !== "explicit-grant-only") fail("Shroud shell must be explicit-grant-only");
  if (tools.output?.bounded_bytes < 1024) fail("output.bounded_bytes is missing or too small");
  if (tools.revision_guard !== "vN-or-blake3") fail("revision guard must be vN-or-blake3");
  if (profile.worktree?.mode !== "per-task") fail("worktree.mode must be per-task");
  return tools;
}

export function renderManagedProfile({ profile, root, extension, sessionDir = null, model = null } = {}) {
  const tools = validateProfile(profile);
  if (!root) fail("root is required");
  if (!extension) fail("extension is required");
  const home = path.join(root, "agent");
  const sessions = sessionDir || path.join(home, "sessions");
  const scope = tools.scope || "/workspace";
  const settings = {
    defaultTools: [],
    extensions: [],
    sessionDir: sessions,
    quietStartup: true,
  };
  const env = {
    PI_CODING_AGENT_DIR: home,
    PI_CODING_AGENT_SESSION_DIR: sessions,
    MUSH_MANAGED: "1",
    MUSH_SCOPE: scope,
    MUSH_MAX_OUTPUT: String(tools.output.bounded_bytes),
  };
  const argv = [
    "--no-builtin-tools",
    "--no-extensions",
    "--no-mcp",
    "--no-skills",
    "--extension",
    extension,
    "--tools",
    tools.active_tools.join(","),
  ];
  if (model) argv.push("--model", model);
  const descriptor = {
    schema: "fpl.pi.managed-launch@1",
    profile: profile.install_id || "pi",
    root,
    home,
    session_dir: sessions,
    scope,
    settings,
    env,
    argv,
    forbidden_tools: [...HOST_TOOLS],
    host_shell: tools.host_shell,
    worktree: profile.worktree,
  };
  return { descriptor, tools };
}

export function writeManagedProfile(plan) {
  const { descriptor } = plan;
  fs.mkdirSync(descriptor.home, { recursive: true, mode: 0o700 });
  fs.mkdirSync(descriptor.session_dir, { recursive: true, mode: 0o700 });
  const settingsFile = path.join(descriptor.home, "settings.json");
  fs.writeFileSync(settingsFile, `${JSON.stringify(descriptor.settings, null, 2)}\n`, { mode: 0o600 });
  return { ...descriptor, settings_file: settingsFile };
}

function take(args, flag, fallback = null) {
  const index = args.indexOf(flag);
  if (index < 0) return fallback;
  if (index + 1 >= args.length) fail(`${flag} needs a value`);
  const value = args[index + 1];
  args.splice(index, 2);
  return value;
}

function main() {
  const args = process.argv.slice(2);
  const command = args.shift();
  if (command !== "render") fail("usage: pi-native-profile.mjs render --profile FILE --root DIR --extension FILE [--model NAME]");
  const profileFile = take(args, "--profile");
  const root = take(args, "--root");
  const extension = take(args, "--extension");
  const model = take(args, "--model");
  if (!profileFile || !root || !extension) fail("--profile, --root and --extension are required");
  const profile = JSON.parse(fs.readFileSync(profileFile, "utf8"));
  const plan = renderManagedProfile({ profile, root, extension, model });
  const written = writeManagedProfile(plan);
  process.stdout.write(`${JSON.stringify(written, null, 2)}\n`);
}

if (import.meta.url === `file://${process.argv[1]}`) {
  try { main(); } catch (error) { process.stderr.write(`${JSON.stringify({ error: error.message, detail: error.detail || null }, null, 2)}\n`); process.exit(1); }
}
