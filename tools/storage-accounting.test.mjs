import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { addStat, emptyCounter, isCachePath, measureVfs, walkTree } from "./storage-accounting.mjs";

assert.equal(isCachePath("src/main.rs"), false);
assert.equal(isCachePath("target/debug/app"), true);
assert.equal(isCachePath("target-musl/release/app"), true);
assert.equal(isCachePath("node_modules/x/index.js"), true);
assert.equal(isCachePath("__pycache__/x.pyc"), true);

const dir = fs.mkdtempSync(path.join(os.tmpdir(), "storage-accounting-"));
fs.mkdirSync(path.join(dir, "src"));
fs.writeFileSync(path.join(dir, "src", "a.txt"), "hello");
fs.linkSync(path.join(dir, "src", "a.txt"), path.join(dir, "src", "hardlink.txt"));
fs.mkdirSync(path.join(dir, "target"));
fs.writeFileSync(path.join(dir, "target", "out.bin"), "generated");
const seen = new Set();
const devices = {};
const measured = walkTree(dir, { seen, devices, unknown: [], cache: true, kindFor: (rel) => isCachePath(rel) ? "cache" : "native_materialization" });
assert.equal(measured.by_kind.native_materialization.files, 1);
assert.equal(measured.by_kind.native_materialization.logical_bytes, 5);
assert.equal(measured.by_kind.native_materialization.duplicate_files, 1);
assert.equal(measured.by_kind.cache.files, 1);
assert.ok(measured.physical_bytes > 0);

const counter = emptyCounter();
addStat(counter, { dev: 1, ino: 2, size: 10, blocks: 2 }, new Set());
addStat(counter, { dev: 1, ino: 2, size: 10, blocks: 2 }, new Set([1 + ":" + 2]));
assert.equal(counter.files, 1);
assert.equal(counter.duplicate_files, 1);
assert.equal(counter.physical_bytes, 1024);

const cas = fs.mkdtempSync(path.join(os.tmpdir(), "storage-cas-"));
const vroot = fs.mkdtempSync(path.join(os.tmpdir(), "storage-vroot-"));
const hashA = "a".repeat(64);
const hashB = "b".repeat(64);
for (const hash of [hashA, hashB]) {
  fs.mkdirSync(path.join(cas, "objects", hash.slice(0, 2)), { recursive: true });
  fs.writeFileSync(path.join(cas, "objects", hash.slice(0, 2), hash), `content-${hash[0]}`);
}
fs.mkdirSync(path.join(vroot, ".vfs-state"), { recursive: true });
execFileSync("sqlite3", [path.join(vroot, ".vfs-state", "vfs.sqlite3"),
  "create table files(path text primary key, content_id text, size integer); create table cache(content_id text primary key, size integer);"]);
execFileSync("sqlite3", [path.join(vroot, ".vfs-state", "vfs.sqlite3"),
  `insert into files values('a', 'blake3:${hashA}', 9);`]);
const vfs = measureVfs(cas, [vroot]);
assert.equal(vfs.unique_cids, 1);
assert.equal(vfs.unique_cid_logical_bytes, 9);
assert.equal(vfs.missing_cid_objects, 0);
assert.ok(vfs.unreferenced_cid_physical_bytes > 0);
console.log("storage-accounting: ok");
