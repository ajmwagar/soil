#!/usr/bin/env node
/**
 * Desktop-scoped managed-harness profile manager.
 *
 * This is a mock/disposable installer. It writes the profile into the Desktop
 * VFS and creates an isolated per-Desktop home. It never runs a provider login,
 * never reads a credential, and never writes global configuration. The actual
 * login commands are surfaced for the user to authorize separately.
 */
import { spawnSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const HERE = path.dirname(new URL(import.meta.url).pathname);
const DEFAULT_VFS = path.join(os.homedir(), ".local/bin/fungos-vfs");
function fail(message, detail = {}) { const e = new Error(message); e.detail = detail; throw e; }
function take(args, flag, fallback = null) { const i = args.indexOf(flag); if (i < 0) return fallback; if (i + 1 >= args.length) fail(`${flag} needs a value`); const v = args[i + 1]; args.splice(i, 2); return v; }
function flag(args, name) { const i = args.indexOf(name); if (i < 0) return false; args.splice(i, 1); return true; }
function run(cmd, args, env = {}) { const r = spawnSync(cmd, args, { encoding: "utf8", env: { ...process.env, ...env }, timeout: 120000 }); if (r.error) fail(`${path.basename(cmd)} failed`, { error: String(r.error) }); if (r.status !== 0) fail(`${path.basename(cmd)} exited ${r.status}`, { stdout: r.stdout, stderr: r.stderr }); return r.stdout; }
function put(vfs, root, value, target, cas) { const file = path.join(os.tmpdir(), `fpl-harness-${process.pid}-${crypto.randomUUID()}.json`); fs.writeFileSync(file, `${JSON.stringify(value, null, 2)}\n`, { mode: 0o600 }); try { run(vfs, ["--root", root, "put", file, target], cas ? { FUNGOS_VFS_CAS: cas } : {}); } finally { fs.unlinkSync(file); } }
function get(vfs, root, target, cas) { try { return JSON.parse(run(vfs, ["--root", root, "get", target], cas ? { FUNGOS_VFS_CAS: cas } : {})); } catch { return null; } }
function remove(vfs, root, target, cas) { const r = spawnSync(vfs, ["--root", root, "rm", target], { encoding: "utf8", env: { ...process.env, ...(cas ? { FUNGOS_VFS_CAS: cas } : {}) } }); if (r.status !== 0 && !/not found|missing|no such/i.test(String(r.stderr || ""))) fail("remove failed", { target, stderr: r.stderr }); }
function readJson(file) { return JSON.parse(fs.readFileSync(file, "utf8")); }
function profilePath(desktopId, harness) { return `spores/installs/${desktopId}/${harness}.json`; }
function harnessPath(harness) { return `harnesses/${harness}.json`; }
function authPath(harness) { return `harnesses/${harness}/auth-state.json`; }
function mockState(profile, desktopId) { return { schema: "fpl.managed-harness.mock-auth@1", desktop_id: desktopId, harness: profile.harness, account: `mock:${desktopId}:${profile.harness}`, mock: true, credentials: "none", logged_in_at: new Date().toISOString() }; }
function main() {
  const args = process.argv.slice(2); const command = args.shift();
  if (!["install", "status", "mock-login", "mock-logout", "uninstall", "actual-login"].includes(command)) fail("usage: profile-manager.mjs install|status|mock-login|mock-logout|uninstall|actual-login ...");
  const vfs = take(args, "--vfs", process.env.FPL_VFS || DEFAULT_VFS);
  const desktopRoot = take(args, "--desktop-root"); const desktopId = take(args, "--desktop-id");
  if (!desktopRoot || !desktopId) fail("--desktop-root and --desktop-id are required");
  const cas = take(args, "--cas", process.env.FPL_VFS_CAS || null);
  const profileFile = take(args, "--profile");
  const mock = flag(args, "--mock");
  const vfsRoot = path.join(desktopRoot, "vfs"); fs.mkdirSync(vfsRoot, { recursive: true });
  let profile = profileFile ? readJson(profileFile) : null;
  const harness = profile?.harness || take(args, "--harness");
  if (!harness) fail("--profile or --harness is required");
  if (!profile) profile = get(vfs, vfsRoot, harnessPath(harness), cas);
  if (!profile) fail(`no installed profile for ${harness}`);
  const homeDir = path.join(desktopRoot, profile.desktop_scope?.config_dir || `home/${harness}`);
  fs.mkdirSync(homeDir, { recursive: true, mode: 0o700 });
  if (command === "status") {
    const installed = get(vfs, vfsRoot, profilePath(desktopId, harness), cas);
    const auth = readJsonOrNull(path.join(homeDir, "auth-state.json"));
    process.stdout.write(`${JSON.stringify({ schema: "fpl.managed-harness.status@1", desktop_id: desktopId, harness, profile: installed, mock_auth: auth, home_dir: homeDir }, null, 2)}\n`);
    return;
  }
  if (command === "actual-login") {
    const mode = take(args, "--mode", profile.auth?.default);
    if (args.length) fail(`unknown arguments: ${args.join(" ")}`);
    const selected = profile.auth?.modes?.[mode];
    if (!selected) fail(`unknown auth mode ${mode}`);
    const commandText = selected.command?.join(" ") || selected.command_stdin?.join(" ") || (selected.docs ? `app OAuth: ${selected.docs}` : "(no command; official app flow)");
    process.stdout.write(`${JSON.stringify({ schema: "fpl.managed-harness.consent-required@1", desktop_id: desktopId, harness, mode, command: commandText, consent: selected.consent || [], token_material: selected.token_material, executed: false, reason: "requires explicit user authorization; no login was attempted" }, null, 2)}\n`);
    process.exitCode = 2;
    return;
  }
  if (command === "mock-login" || command === "mock-logout") {
    if (!mock) fail("mock-login/mock-logout require --mock");
    const stateFile = path.join(homeDir, "auth-state.json");
    if (command === "mock-login") fs.writeFileSync(stateFile, `${JSON.stringify(mockState(profile, desktopId), null, 2)}\n`, { mode: 0o600 });
    else { try { fs.unlinkSync(stateFile); } catch {} }
    process.stdout.write(`${JSON.stringify({ schema: "fpl.managed-harness.mock-auth-result@1", desktop_id: desktopId, harness, action: command, credentials: "none", state_file: stateFile }, null, 2)}\n`);
    return;
  }
  if (command === "uninstall") {
    remove(vfs, vfsRoot, profilePath(desktopId, harness), cas);
    remove(vfs, vfsRoot, harnessPath(harness), cas);
    process.stdout.write(`${JSON.stringify({ schema: "fpl.managed-harness.uninstall@1", desktop_id: desktopId, harness, profile_removed: true, home_retained: true, user_work_untouched: true }, null, 2)}\n`);
    return;
  }
  if (command === "install") {
    const record = {
      ...profile,
      desktop_id: desktopId,
      install_id: profile.install_id || harness,
      installed_at: new Date().toISOString(),
      mock: Boolean(mock),
      home_dir: homeDir,
      actual_login_executed: false,
      source: "Desktop VFS profile; no global registry",
    };
    put(vfs, vfsRoot, record, profilePath(desktopId, harness), cas);
    put(vfs, vfsRoot, record, harnessPath(harness), cas);
    process.stdout.write(`${JSON.stringify({ schema: "fpl.managed-harness.install@1", desktop_id: desktopId, harness, profile: record }, null, 2)}\n`);
    return;
  }
}
function readJsonOrNull(file) { try { return JSON.parse(fs.readFileSync(file, "utf8")); } catch { return null; } }
try { main(); } catch (e) { process.stderr.write(`${JSON.stringify({ error: e.message, detail: e.detail || null }, null, 2)}\n`); process.exit(1); }
