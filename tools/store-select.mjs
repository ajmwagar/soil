import fs from "node:fs";
import { createMemoryStore, createVfsStore, defaultVfs, fail } from "./vfs-store.mjs";

/**
 * Select the same store interface for production VFS and disposable tests.
 * `--vfs memory` is explicit, so a test can never silently write to a real
 * Desktop root by forgetting a flag.
 */
export function inferStore({ vfs = null, root = null, cas = null } = {}) {
  if (vfs === "memory") return createMemoryStore();
  if (!root) fail("--root or --desktop-root is required");
  const binary = vfs || defaultVfs();
  if (vfs && !fs.existsSync(binary)) fail(`vfs binary not found: ${binary}`);
  return createVfsStore({ vfs: binary, root, cas });
}
