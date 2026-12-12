import assert from "node:assert/strict";
import { classifyRoot, isDisposablePath, rootForPath } from "./root-audit.mjs";

assert.equal(isDisposablePath("/tmp/canary/root"), true);
assert.equal(isDisposablePath("/home/ajmwagar/ttl-stress/x"), true);
assert.equal(isDisposablePath("/home/ajmwagar/work/project"), false);
assert.equal(rootForPath("/tmp/a/b/c", new Set(["/tmp/a"])), "/tmp/a");
assert.equal(rootForPath("/tmp/other", new Set(["/tmp/a"])), null);
const base = { exists: true, active_leases: [], process_refs: [], is_mountpoint: false, db_exists: true, recoverable: true, materialized: { files: 0 }, disposable: false, metadata_only: true };
assert.equal(classifyRoot(base), "metadata-only");
assert.equal(classifyRoot({ ...base, disposable: true }), "disposable-metadata-candidate");
assert.equal(classifyRoot({ ...base, active_leases: [{}] }), "live");
assert.equal(classifyRoot({ ...base, process_refs: [{}] }), "live");
assert.equal(classifyRoot({ ...base, is_mountpoint: true }), "live");
assert.equal(classifyRoot({ ...base, materialized: { files: 1 } }), "materialized");
assert.equal(classifyRoot({ ...base, recoverable: false }), "unknown-unrecoverable");
assert.equal(classifyRoot({ ...base, exists: false }), "missing");
console.log("root-audit: ok");
