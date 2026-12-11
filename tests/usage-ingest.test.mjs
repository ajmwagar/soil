import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  ingestId,
  ingestNormalized,
  normalizeFor,
  prepareBatch,
} from "../tools/usage-ingest.mjs";
import { createMemoryStore } from "../tools/vfs-store.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const codex = JSON.parse(fs.readFileSync(path.join(root, "profiles/codex.json"), "utf8"));
const claude = JSON.parse(fs.readFileSync(path.join(root, "profiles/claude.json"), "utf8"));
const codexUsage = JSON.parse(fs.readFileSync(path.join(root, "fixtures/codex-usage.json"), "utf8"));
const claudeUsage = JSON.parse(fs.readFileSync(path.join(root, "fixtures/claude-otlp.json"), "utf8"));
const opencode = JSON.parse(fs.readFileSync(path.join(root, "profiles/opencode.json"), "utf8"));
const opencodeUsage = JSON.parse(fs.readFileSync(path.join(root, "fixtures/opencode-usage.json"), "utf8"));

test("Codex and Claude usage normalize into one bounded, content-free batch", () => {
  const codexRecords = normalizeFor("codex", { ...codexUsage, desktop_id: "alpha" });
  const claudeRecords = normalizeFor("claude-otlp", claudeUsage, { desktop_id: "alpha" });
  const codexBatch = prepareBatch(codexRecords, { profile: codex, desktop_id: "alpha", now: "2026-12-11T00:00:00.000Z" });
  const claudeBatch = prepareBatch(claudeRecords, { profile: claude, desktop_id: "alpha", now: "2026-12-11T00:00:00.000Z" });

  assert.equal(codexBatch.schema, "fpl.provider.usage.batch@1");
  assert.equal(codexBatch.records.length, 1);
  assert.equal(claudeBatch.records.length, 3);
  assert.equal(codexBatch.records[0].tokens.input, 120);
  assert.equal(codexBatch.records[0].tokens.output, 30);
  assert.equal(claudeBatch.records.reduce((n, r) => n + r.tokens.input, 0), 200);
  assert.equal(claudeBatch.records.reduce((n, r) => n + r.tokens.output, 0), 40);

  for (const batch of [codexBatch, claudeBatch]) {
    assert.equal(batch.content, "omitted");
    assert.doesNotMatch(JSON.stringify(batch), /must-not-appear|authorization|Bearer|session\.id/i);
    assert.doesNotMatch(batch.prometheus, /prompt|authorization|Bearer|session_id=/i);
    assert.ok(batch.prometheus.split("\n").every((line) => !line || line.length < 500));
    assert.match(batch.prometheus, /provider="(openai|anthropic)"/);
    assert.match(batch.prometheus, /desktop="alpha"/);
  }
});

test("OpenCode usage normalizes and respects the selected auth route", () => {
  const records = normalizeFor("opencode", { ...opencodeUsage, route: "direct" });
  const batch = prepareBatch(records, {
    profile: opencode,
    desktop_id: "alpha",
    mode: "opencode-login",
    now: "2026-12-11T00:00:00.000Z",
  });
  assert.equal(batch.records[0].provider, "opencode");
  assert.equal(batch.records[0].tokens.input, 12);
  assert.equal(batch.records[0].tokens.output, 3);
  assert.equal(batch.records[0].content, "omitted");
  assert.match(batch.prometheus, /provider="opencode"/);

  const bifrost = prepareBatch(
    normalizeFor("opencode", { ...opencodeUsage, route: "bifrost" }),
    { profile: opencode, desktop_id: "alpha", mode: "bifrost-openai-compatible" },
  );
  assert.equal(bifrost.records[0].route, "bifrost");

  assert.throws(
    () => prepareBatch(
      normalizeFor("opencode", { ...opencodeUsage, route: "bifrost" }),
      { profile: opencode, desktop_id: "alpha", mode: "opencode-login" },
    ),
    /denied by provider policy/,
  );
});

test("ingestion is idempotent and writes one VFS envelope per event", () => {
  const store = createMemoryStore();
  const records = normalizeFor("codex", { ...codexUsage, desktop_id: "alpha" });
  const first = ingestNormalized(store, records, { profile: codex, desktop_id: "alpha", now: "2026-12-11T00:00:00.000Z" });
  assert.equal(first.records, 1);
  assert.equal(first.written.length, 1);
  assert.equal(first.duplicates.length, 0);
  const target = first.written[0].target;
  assert.match(target, /^bifrost\/usage\/alpha\/[0-9a-f]{64}\.json$/);
  const envelope = store.get(target);
  assert.equal(envelope.schema, "fpl.provider.usage.envelope@1");
  assert.equal(envelope.content, "omitted");
  assert.equal(envelope.record.content, "omitted");
  assert.equal(envelope.record.credential, undefined);

  const second = ingestNormalized(store, records, { profile: codex, desktop_id: "alpha", now: "2026-12-11T00:00:01.000Z" });
  assert.equal(second.written.length, 0);
  assert.equal(second.duplicates.length, 1);
  assert.equal(second.duplicates[0].reason, "already-ingested");
});

test("Codex receipt time does not change identity; Claude event time does", () => {
  const codexRecords = normalizeFor("codex", { ...codexUsage, desktop_id: "alpha" });
  const a = ingestId({ ...codexRecords[0], at: "2026-12-11T00:00:00.000Z" });
  const b = ingestId({ ...codexRecords[0], at: "2026-12-11T00:00:09.000Z" });
  assert.equal(a, b);

  const claudeRecords = normalizeFor("claude-otlp", claudeUsage, { desktop_id: "alpha" });
  const c = ingestId({ ...claudeRecords[0], at: "2026-12-11T00:00:00.000Z" });
  const d = ingestId({ ...claudeRecords[0], at: "2026-12-11T00:00:09.000Z" });
  assert.notEqual(c, d);
});

test("content, extra fields, unknown route and oversized values fail closed", () => {
  const base = {
    schema: "fpl.provider.usage.v1",
    provider: "openai",
    harness: "codex",
    desktop_id: "alpha",
    session_id: "s",
    model: "gpt-6-sol",
    route: "direct",
    source: "official-codex",
    at: "2026-12-11T00:00:00.000Z",
    tokens: { input: 1, output: 1, cache_read: 0, cache_creation: 0 },
    cost_usd: 0,
    content: "omitted",
  };
  assert.throws(() => prepareBatch([{ ...base, content: "present" }], { profile: codex, desktop_id: "alpha" }), /omit content/);
  assert.throws(() => prepareBatch([{ ...base, prompt: "secret" }], { profile: codex, desktop_id: "alpha" }), /not allowed/);
  assert.throws(() => prepareBatch([{ ...base, route: "loki" }], { profile: codex, desktop_id: "alpha" }), /denied by provider policy/);
  assert.throws(() => prepareBatch([{ ...base, tokens: { input: 1e13, output: 1 } }], { profile: codex, desktop_id: "alpha" }), /denied by provider policy/);
  assert.throws(() => prepareBatch([{ ...base, desktop_id: "x".repeat(65) }], { profile: codex, desktop_id: "x".repeat(65) }), /denied by provider policy/);
});

test("a record cannot claim another Desktop than the ingestion context", () => {
  const records = normalizeFor("codex", { ...codexUsage, desktop_id: "alpha" });
  assert.throws(
    () => prepareBatch(records, { profile: codex, desktop_id: "beta" }),
    /denied by provider policy/,
  );
  const same = prepareBatch(records, { profile: codex, desktop_id: "alpha" });
  assert.equal(same.records[0].desktop_id, "alpha");
});

test("Claude prompt-bearing OTLP is rejected before normalization", () => {
  const payload = JSON.parse(fs.readFileSync(path.join(root, "fixtures/claude-otlp-with-prompt.json"), "utf8"));
  assert.throws(() => normalizeFor("claude-otlp", payload, { desktop_id: "alpha" }), /content or credential/);
});
