#!/usr/bin/env node
/**
 * Small VFS store shared by the managed-harness tools.
 *
 * The real implementation shells out to `fungos-vfs`; tests can use the same
 * interface in memory. A store never knows what a credential is, so it cannot
 * accidentally treat a secret as ordinary data.
 */
import { spawnSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export function fail(message, detail = {}) {
  const error = new Error(message);
  error.detail = detail;
  throw error;
}

function vfsRun(vfs, root, args, env = {}) {
  const result = spawnSync(vfs, ["--root", root, ...args], {
    encoding: "utf8",
    env: { ...process.env, ...env },
    timeout: 120_000,
  });
  if (result.error) fail("vfs failed", { error: String(result.error), args });
  if (result.status !== 0) {
    fail("vfs exited non-zero", {
      args,
      status: result.status,
      stdout: result.stdout,
      stderr: result.stderr,
    });
  }
  return result.stdout;
}

export function createVfsStore({ vfs, root, cas = null } = {}) {
  if (!vfs || !root) fail("createVfsStore needs vfs and root");
  fs.mkdirSync(root, { recursive: true, mode: 0o700 });

  function get(target) {
    const result = spawnSync(vfs, ["--root", root, "get", target], {
      encoding: "utf8",
      env: { ...process.env, ...(cas ? { FUNGOS_VFS_CAS: cas } : {}) },
      timeout: 120_000,
    });
    if (result.status !== 0) {
      if (/not found|missing|no such/i.test(String(result.stderr || ""))) return null;
      fail("vfs get failed", { target, stderr: result.stderr });
    }
    try {
      return JSON.parse(result.stdout);
    } catch {
      return result.stdout;
    }
  }

  function put(target, value) {
    const body = typeof value === "string" ? value : `${JSON.stringify(value, null, 2)}\n`;
    const temp = path.join(os.tmpdir(), `fpl-consent-${process.pid}-${crypto.randomUUID()}.json`);
    fs.writeFileSync(temp, body, { mode: 0o600 });
    try {
      vfsRun(vfs, root, ["put", temp, target], cas ? { FUNGOS_VFS_CAS: cas } : {});
    } finally {
      try { fs.unlinkSync(temp); } catch { /* best effort */ }
    }
  }

  function remove(target) {
    const result = spawnSync(vfs, ["--root", root, "rm", target], {
      encoding: "utf8",
      env: { ...process.env, ...(cas ? { FUNGOS_VFS_CAS: cas } : {}) },
      timeout: 120_000,
    });
    if (result.status !== 0 && !/not found|missing|no such/i.test(String(result.stderr || ""))) {
      fail("vfs rm failed", { target, stderr: result.stderr });
    }
  }

  return { kind: "vfs", root, get, put, remove };
}

export function createMemoryStore(seed = {}) {
  const data = new Map(Object.entries(seed));
  return {
    kind: "memory",
    root: "memory",
    get(target) {
      if (!data.has(target)) return null;
      try {
        return JSON.parse(data.get(target));
      } catch {
        return data.get(target);
      }
    },
    put(target, value) {
      data.set(target, typeof value === "string" ? value : JSON.stringify(value));
    },
    remove(target) {
      data.delete(target);
    },
    dump() {
      return Object.fromEntries(data);
    },
  };
}

export function defaultVfs() {
  return process.env.FPL_VFS || path.join(os.homedir(), ".local/bin/fungos-vfs");
}
