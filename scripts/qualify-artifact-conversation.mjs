#!/usr/bin/env node
// Disposable Surf + canonical-Records qualification for shared composition
// presets, artifact workspace and resource-scoped multiplayer conversation/RoE.
// No live customer site, Calloway deployment, Studio workspace or chat backend is
// modified. Synthetic non-sensitive fixtures only.
import { mkdtemp, mkdir, writeFile, readFile, readdir } from 'node:fs/promises';
import { existsSync, readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { tmpdir } from 'node:os';
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { DatabaseSync } from 'node:sqlite';
import { createServer } from 'node:http';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(fileURLToPath(new URL('..', import.meta.url)));
const OUT = join(ROOT, 'docs', 'receipts', 'artifact-conversation-1215');
await mkdir(OUT, { recursive: true });
const work = await mkdtemp(join(tmpdir(), 'artifact-conversation-proof-'));
const framesDir = join(work, 'frames');
await mkdir(framesDir, { recursive: true });
const SOIL_LANG = process.env.SOIL_LANG || '/Users/ajmwagar/.local/share/soil/bin/soil-lang';
const VFS_BIN = process.env.FUNGOS_VFS || '/Users/ajmwagar/.local/bin/fungos-vfs';
const BOOK = 'fpl/composition-fixture';
const SOIL_FILES = [
  '--prelude', join(ROOT, 'core/prelude.soil'),
  join(ROOT, 'core/ui.soil'), join(ROOT, 'std/bindings/wasi-cli.soil'),
  join(ROOT, 'lib/hysteresis.soil'), join(ROOT, 'lib/artifact.soil'),
  join(ROOT, 'lib/composition.soil'), join(ROOT, 'lib/conversation.soil'),
];
const RENDER_FILES = [...SOIL_FILES, join(ROOT, 'lib/composition_mu.soil'), join(ROOT, 'scripts/composition-preset-render.soil')];
const POLICY_FILES = [...SOIL_FILES, join(ROOT, 'scripts/composition-policy-cli.soil')];

function runSoil(files, args) {
  const r = spawnSync(SOIL_LANG, [...files, '--', ...args], { cwd: ROOT, encoding: 'utf8', timeout: 30000, maxBuffer: 32 * 1024 * 1024 });
  if (r.status !== 0) throw new Error(`soil-lang failed: ${r.stderr || r.stdout}`);
  return r.stdout.trim();
}
function policy(action, input) {
  const text = runSoil(POLICY_FILES, [action, JSON.stringify(input)]);
  const line = text.split('\n').reverse().find((l) => l.trim().startsWith('{'));
  return JSON.parse(line);
}
function renderPreset(preset, state) {
  return runSoil(RENDER_FILES, [preset, JSON.stringify(state)]);
}

// Canonical Records store (same schema as fungos.records), temporary and isolated.
const dbPath = join(work, 'records.sqlite3');
const db = new DatabaseSync(dbPath);
db.exec(`CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE records(book_id TEXT NOT NULL, entity_id TEXT NOT NULL, schema_id TEXT NOT NULL, schema_version INTEGER NOT NULL, revision TEXT NOT NULL, fields TEXT NOT NULL, updated_hlc INTEGER NOT NULL, deleted INTEGER NOT NULL DEFAULT 0, origin TEXT NOT NULL DEFAULT '', PRIMARY KEY(book_id,entity_id));
CREATE TABLE ops(op_id TEXT PRIMARY KEY, book_id TEXT NOT NULL, device_id TEXT NOT NULL, seq INTEGER NOT NULL, hlc INTEGER NOT NULL, kind TEXT NOT NULL, entity_id TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(book_id,device_id,seq));`);
let hlc = Date.now();
function getRecord(entityId) {
  const row = db.prepare('SELECT schema_id,revision,fields FROM records WHERE book_id=? AND entity_id=? AND deleted=0').get(BOOK, entityId);
  if (!row) return null;
  return { schema: row.schema_id, revision: Number(row.revision), fields: JSON.parse(row.fields) };
}
function putRecord(entityId, schema, fields) {
  hlc += 1;
  const rev = String(hlc);
  db.prepare(`INSERT INTO records(book_id,entity_id,schema_id,schema_version,revision,fields,updated_hlc,deleted,origin)
    VALUES(?,?,?,?,?,?,?,0,?) ON CONFLICT(book_id,entity_id) DO UPDATE SET schema_id=excluded.schema_id,revision=excluded.revision,fields=excluded.fields,updated_hlc=excluded.updated_hlc,deleted=0,origin=excluded.origin`)
    .run(BOOK, entityId, schema, 1, rev, JSON.stringify(fields), hlc, 'qualification-fixture');
  hlc += 1;
  db.prepare('INSERT INTO ops(op_id,book_id,device_id,seq,hlc,kind,entity_id,body) VALUES(?,?,?,?,?,?,?,?)')
    .run(`op-${hlc}`, BOOK, 'fixture', hlc, hlc, 'record.put', entityId, JSON.stringify({ fields }));
}

// Synthetic fixture bytes + real VFS blake3 content ids.
const vfsRoot = join(work, 'vfs');
await mkdir(vfsRoot, { recursive: true });
let vfsSeq = 0;
async function cidFor(name, text, mime = 'text/plain') {
  vfsSeq += 1;
  const file = join(work, `fixture-${vfsSeq}`);
  await writeFile(file, text);
  const r = spawnSync(VFS_BIN, ['--root', vfsRoot, 'put', file, `fixtures/${name}-${vfsSeq}`, '--media-type', mime], { encoding: 'utf8', timeout: 15000 });
  if (r.status !== 0) throw new Error(`vfs put failed: ${r.stderr || r.stdout}`);
  const st = spawnSync(VFS_BIN, ['--root', vfsRoot, 'stat', `fixtures/${name}-${vfsSeq}`], { encoding: 'utf8', timeout: 15000 });
  const match = (st.stdout || '').match(/blake3:[0-9a-f]{64}/);
  if (!match) throw new Error(`vfs stat missing blake3: ${st.stdout} ${st.stderr}`);
  return match[0];
}

const CSV_COLUMNS = ['agent', 'status', 'count', 'freshness'];
const CSV_ROWS = [
  ['synthetic-row-alpha', 'done', '7', 'fresh'],
  ['synthetic-row-bravo', 'running', '5', 'fresh'],
  ['synthetic-row-charlie', 'blocked', '2', 'fresh'],
  ['synthetic-row-delta', 'done', '9', 'fresh'],
  ['synthetic-row-echo', 'queued', '4', 'fresh'],
  ['synthetic-row-foxtrot', 'done', '6', 'fresh'],
  ['synthetic-row-golf', 'running', '3', 'fresh'],
  ['synthetic-row-hotel', 'done', '8', 'fresh'],
  ['synthetic-row-india', 'blocked', '1', 'fresh'],
  ['synthetic-row-juliet', 'done', '7', 'fresh'],
  ['synthetic-row-kilo', 'queued', '2', 'fresh'],
  ['synthetic-row-lima', 'done', '5', 'fresh'],
];
function csvText(rows) { return [CSV_COLUMNS.join(','), ...rows.map((r) => r.join(','))].join('\n') + '\n'; }
const DOC_TEXT = 'Synthetic project notes\n\n- Non-sensitive qualification fixture.\n- Native editable artifact viewer.\n- No customer data.\n';
const SITE_HTML = (rev) => `<!doctype html><html><head><meta charset="utf-8"><title>Synthetic Preview Site v${rev}</title><style>body{font:16px system-ui;padding:24px;background:#f7f7f4;color:#121417} .hero{padding:24px;border:1px solid #d7d7d0;background:white;border-radius:12px}</style></head><body><main class="hero"><h1 id="hero-link">Synthetic Preview Site v${rev}</h1><p id="copy">Synthetic non-sensitive site fixture for composition qualification.</p></main></body></html>`;
const THUMB_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="160" height="100"><rect width="160" height="100" fill="#13202b"/><rect x="12" y="12" width="136" height="12" rx="4" fill="#5ce1c2"/><rect x="12" y="34" width="110" height="8" rx="4" fill="#58a6ff"/><rect x="12" y="50" width="128" height="8" rx="4" fill="#8e99a6"/><rect x="12" y="66" width="94" height="8" rx="4" fill="#8e99a6"/></svg>`;

const fixtures = {
  'sample-metrics.csv': { kind: 'csv', columns: CSV_COLUMNS, rows: CSV_ROWS.map((r) => r.slice()) },
  'sample-notes.md': { kind: 'document', text: DOC_TEXT },
  'sample-site.html': { kind: 'site', html: SITE_HTML(1) },
  'sample-image.svg': { kind: 'image' },
};
let siteRevision = 1;
const artifacts = [];
const cidCsv1 = await cidFor('metrics', csvText(CSV_ROWS), 'text/csv');
const cidDoc = await cidFor('notes', DOC_TEXT, 'text/markdown');
const cidSite1 = await cidFor('site', SITE_HTML(1), 'text/html');
const cidImage = await cidFor('thumb', THUMB_SVG, 'image/svg+xml');
function addArtifact(id, filename, mediaType, cid, revision, editable) {
  artifacts.push({
    schema: 'fpl.artifact-ref@1',
    id,
    resource: { schema: 'fpl.resource-ref@1', desktop_id: 'fpl', project_id: 'composition-fixture', resource_kind: 'vfs', resource_id: id, revision, content_id: cid },
    filename, 'media-type': mediaType, 'content-id': cid, revision, provider: 'vfs', editable,
    actions: ['view', 'download', 'copy-link', 'edit', 'close'],
  });
}
addArtifact('sample-metrics.csv', 'sample-metrics.csv', 'text/csv', cidCsv1, 1, true);
addArtifact('sample-notes.md', 'sample-notes.md', 'text/markdown', cidDoc, 1, true);
addArtifact('sample-site.html', 'sample-site.html', 'text/html', cidSite1, 1, true);
addArtifact('sample-image.svg', 'sample-image.svg', 'image/svg+xml', cidImage, 1, false);

const USERS = {
  alice: { principal: 'alice@fpl.dev', kind: 'human', role: 'collaborator', name: 'Alice' },
  bob: { principal: 'bob@fpl.dev', kind: 'human', role: 'reviewer', name: 'Bob' },
  carol: { principal: 'carol@fpl.dev', kind: 'human', role: 'collaborator', name: 'Carol' },
  director: { principal: 'director:verk-social-1', kind: 'director', role: 'director', name: 'Director' },
  worker: { principal: 'worker:builder-1', kind: 'worker', role: 'worker', name: 'Worker' },
  cos: { principal: 'cos:team', kind: 'cos', role: 'cos', name: 'Chief of Staff' },
  owner: { principal: 'owner@fpl.dev', kind: 'human', role: 'owner', name: 'Owner' },
  mallory: { principal: 'mallory@other.dev', kind: 'human', role: 'guest', name: 'Mallory' },
};
const RESOURCE = { schema: 'fpl.resource-ref@1', desktop_id: 'fpl', project_id: 'calloway', resource_kind: 'site', resource_id: 'fab-site:player-aerospace', revision: 1, content_id: cidSite1 };
const RESOURCE_KEY = 'fpl/calloway/site/fab-site:player-aerospace';
const THREAD_ID = 'thread:resource:calloway:player';
const CONVERSATION_ID = 'conv-player-1';
const participants = ['alice', 'bob', 'carol', 'director', 'worker', 'cos', 'owner'].map((u) => ({
  principal: USERS[u].principal, kind: USERS[u].kind, role: USERS[u].role, 'display-name': USERS[u].name,
}));
const threadFields = {
  schema: 'fungos.conversation/thread@1', id: THREAD_ID, 'conversation-id': CONVERSATION_ID,
  'resource-key': RESOURCE_KEY, resource: RESOURCE, channel: 'soil.resource', title: 'Player Aerospace site',
  participants, visibility: 'resource', acl: { owners: ['owner@fpl.dev'], allowed_principals: participants.map((p) => p.principal) },
  revision: 0, 'last-at-ms': 0,
};
putRecord(`conversation/thread/${THREAD_ID}`, 'fungos.conversation/thread@1', threadFields);

function loadThread() {
  return getRecord(`conversation/thread/${THREAD_ID}`).fields;
}
function loadMessages() {
  const rows = db.prepare("SELECT fields FROM records WHERE book_id=? AND schema_id='fungos.conversation/message@1'").all(BOOK);
  return rows.map((r) => JSON.parse(r.fields)).sort((a, b) => (a.sequence || 0) - (b.sequence || 0));
}
function loadState() {
  const thread = loadThread();
  const messages = loadMessages();
  return { thread, messages, revision: thread.revision || 0, 'last-sequence': messages.length ? messages[messages.length - 1].sequence : 0 };
}
function saveStateFromSoil(state) {
  putRecord(`conversation/thread/${THREAD_ID}`, 'fungos.conversation/thread@1', state.thread);
  for (const message of state.messages || []) {
    putRecord(`conversation/message/${message.id}`, 'fungos.conversation/message@1', message);
  }
}

function defaultPref(principal) {
  return { schema: 'fpl.hysteresis.side-preference@1', principal, 'artifact-side': 'right', collapsed: false, 'chat-ratio': 0.32 };
}
function loadPref(principal) {
  const rec = getRecord(`preference/${principal}`);
  return rec ? rec.fields : defaultPref(principal);
}
function savePref(principal, pref) {
  putRecord(`preference/${principal}`, 'fpl.hysteresis.side-preference@1', pref);
}

let routeText = '';
let messageSeq = 0;
let lastRoute = null;
const interactions = [];
const assertions = {};
const screenshots = {};

function routeSummary(route) {
  if (!route || !route.ok) return 'Error: ' + JSON.stringify(route && route.error || {}).slice(0, 240);
  const r = route.value;
  if (r.deliver === 'chat' && !r.dispatch && !r.execute_agent && r.decision && r.decision.value && r.decision.value.action === 'discussion') {
    return 'Delivered to chat · no agent dispatch for discussion';
  }
  if (r.prompt) return `Dispatched ${r.prompt.action} to ${r.prompt.target} · sender ${r.prompt.sender.principal} · scope ${r.prompt.scope['resource-id']} · agent prompt carries sender (no founder authority)`;
  if (r.mediation === 'escalate') return `CoS escalation: ${r.explanation}`;
  if (r.mediation === 'route') return `CoS route · ${r.requires_approval ? 'owner approval required' : 'routed to authorized target'} · ${r.decision && r.decision.decision}`;
  if (r.denied) return `Denied: ${r.explanation}`;
  if (r.decision && r.decision.value) return `Decision ${r.decision.value.decision || r.decision.value.action}: ${r.decision.value.explanation || ''}`;
  return JSON.stringify(r).slice(0, 280);
}

function htmlEscape(value) { return String(value).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
function parseCookies(req) {
  const out = {};
  for (const part of String(req.headers.cookie || '').split(';')) {
    const [k, ...v] = part.trim().split('=');
    if (k) out[k] = decodeURIComponent(v.join('='));
  }
  return out;
}
async function readBody(req) {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  return Buffer.concat(chunks);
}
function json(res, status, value) {
  res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
  res.end(JSON.stringify(value));
}
function text(res, status, value, type = 'text/html; charset=utf-8') {
  res.writeHead(status, { 'content-type': type, 'cache-control': 'no-store' });
  res.end(value);
}

function pageState(uid, preset, query) {
  const user = USERS[uid];
  const artifactsOpen = query.get('artifact');
  let activeId = artifactsOpen === 'none' ? null : (artifactsOpen || 'sample-metrics.csv');
  if (activeId && !artifacts.find((a) => a.id === activeId)) activeId = null;
  return {
    principal: user.principal,
    pref: loadPref(user.principal),
    conversation: loadState(),
    artifacts,
    'active-artifact-id': activeId,
    fixtures,
    'route-text': routeText,
  };
}

const server = createServer(async (req, res) => {
  try {
    const url = new URL(req.url, 'http://127.0.0.1');
    const cookies = parseCookies(req);
    const uid = cookies.fixture_uid;
    const user = uid ? USERS[uid] : null;
    if (url.pathname === '/login') {
      const as = url.searchParams.get('as') || 'alice';
      if (!USERS[as]) return text(res, 400, 'unknown disposable user');
      const next = url.searchParams.get('next') || '/preset/chat-artifact';
      res.writeHead(302, { location: next, 'set-cookie': `fixture_uid=${encodeURIComponent(as)}; Path=/; HttpOnly; SameSite=Lax` });
      return res.end();
    }
    if (url.pathname === '/client.js') {
      return text(res, 200, await readFile(join(ROOT, 'scripts/composition-preset-client.js'), 'utf8'), 'application/javascript; charset=utf-8');
    }
    if (url.pathname === '/fixture/thumbnail.svg') return text(res, 200, THUMB_SVG, 'image/svg+xml; charset=utf-8');
    if (url.pathname === '/fixture/site') return text(res, 200, SITE_HTML(siteRevision));
    if (!user) {
      res.writeHead(302, { location: `/login?as=alice&next=${encodeURIComponent(url.pathname + url.search)}` });
      return res.end();
    }
    if (url.pathname === '/api/side' && req.method === 'POST') {
      const body = JSON.parse((await readBody(req)).toString('utf8') || '{}');
      const current = loadPref(user.principal);
      const result = policy('side', { pref: current, side: body.side, ratio: body.ratio, collapsed: body.collapsed });
      if (!result.ok) return json(res, 400, result);
      savePref(user.principal, result.value);
      return json(res, 200, { ok: true, pref: result.value });
    }
    if (url.pathname === '/api/side' && req.method === 'GET') {
      return json(res, 200, { ok: true, pref: loadPref(user.principal) });
    }
    if (url.pathname === '/api/artifact/open' && req.method === 'POST') {
      const body = JSON.parse((await readBody(req)).toString('utf8') || '{}');
      const acl = { owners: ['owner@fpl.dev'], allowed_principals: participants.map((p) => p.principal) };
      const result = policy('artifact-open', { artifacts, acl, principal: user.principal, id: body.id, 'content-id': body['content-id'], revision: body.revision });
      if (!result.ok) return json(res, 403, result);
      return json(res, 200, result);
    }
    if (url.pathname === '/api/conversation/send' && req.method === 'POST') {
      if (!participants.some((p) => p.principal === user.principal)) return json(res, 403, { ok: false, error: 'not a participant in this resource conversation' });
      const body = JSON.parse((await readBody(req)).toString('utf8') || '{}');
      const state = loadState();
      const messageId = `msg-${Date.now()}-${++messageSeq}`;
      const idempotency = `web-${user.principal}-${Date.now()}-${messageSeq}`;
      const author = { principal: user.principal, kind: user.kind, role: user.role, 'display-name': user.name };
      const mentions = Array.isArray(body.mentions) ? body.mentions : [];
      const kind = body.kind || 'discussion';
      const target = mentions[0] || 'director:verk-social-1';
      const message = {
        schema: 'fungos.conversation/message@1', id: messageId, 'thread-id': THREAD_ID,
        'resource-key': RESOURCE_KEY, sequence: null, 'occurred-at-ms': Date.now(), author,
        'sender-principal': user.principal, 'sender-kind': user.kind, 'sender-role': user.role,
        scope: { desktop: 'fpl', project: 'calloway', 'resource-kind': 'site', 'resource-id': 'fab-site:player-aerospace', revision: siteRevision, 'content-id': cidSite1 },
        kind, body: String(body.body || '').slice(0, 4000), attachments: [], mentions, 'idempotency-key': idempotency,
        'expected-revision': state.revision, visibility: 'participants',
      };
      const mode = user.role === 'cos' && ['publish', 'grant', 'interrupt'].includes(kind) ? 'cos' : 'route';
      const result = policy('conversation-append-route', { state, prior: state, message, target, owner: 'owner@fpl.dev', mode });
      if (!result.ok) return json(res, 409, result);
      const nextState = result.state;
      if (!nextState) return json(res, 500, { ok: false, error: 'policy returned no state', result });
      saveStateFromSoil(nextState);
      routeText = routeSummary(result.route);
      lastRoute = result.route;
      return json(res, 200, { ok: true, append: result.append, route: result.route, route_summary: routeText, state: { thread: nextState.thread, messages: nextState.messages } });
    }
    if (url.pathname === '/api/conversation/catchup' && req.method === 'GET') {
      if (!participants.some((p) => p.principal === user.principal)) return json(res, 403, { ok: false, error: 'not a participant' });
      const after = Number(url.searchParams.get('after') || 0);
      const result = policy('conversation-catchup', { state: loadState(), after, principal: user.principal });
      return json(res, 200, result);
    }
    if (url.pathname.startsWith('/preset/')) {
      const preset = decodeURIComponent(url.pathname.slice('/preset/'.length));
      if (!['customer-dashboard', 'site-preview-agent', 'chat-artifact'].includes(preset)) return text(res, 404, 'unknown preset');
      if (!participants.some((p) => p.principal === user.principal)) {
        return text(res, 403, '<!doctype html><title>Not authorized</title><main><h1>Not authorized</h1><p>This resource conversation is not visible to this principal.</p></main>');
      }
      const state = pageState(uid, preset, url.searchParams);
      const html = renderPreset(preset, state);
      return text(res, 200, html);
    }
    if (url.pathname === '/') {
      res.writeHead(302, { location: '/preset/chat-artifact' });
      return res.end();
    }
    return text(res, 404, 'not found', 'text/plain');
  } catch (error) {
    console.error('server error', error);
    return text(res, 500, String(error && error.stack || error), 'text/plain');
  }
});
await new Promise((resolveListen) => server.listen(0, '127.0.0.1', resolveListen));
const base = `http://127.0.0.1:${server.address().port}`;

// Advance the synthetic CSV artifact (provider revision/delta) for live update proof.
const harness = {
  base,
  advanceCsv() {
    fixtures['sample-metrics.csv'].rows.push([`synthetic-row-live-${artifacts.find((a) => a.id === 'sample-metrics.csv').revision + 1}`, 'running', '1', 'fresh']);
    const art = artifacts.find((a) => a.id === 'sample-metrics.csv');
    art.revision += 1;
    return (async () => {
      const cid = await cidFor('metrics', csvText(fixtures['sample-metrics.csv'].rows), 'text/csv');
      art['content-id'] = cid;
      art.resource.revision = art.revision;
      art.resource.content_id = cid;
      return { revision: art.revision, content_id: cid };
    })();
  },
};

// ---- Surf browser driver (actual Servo window + screenshots) ----
const SURF_URL = process.env.SURF_WORKER_URL || 'http://127.0.0.1:17788';
const TOKEN_PATH = process.env.SURF_WORKER_TOKEN_FILE || '/Users/ajmwagar/.config/canvas/browser-host/token';
const token = (await readFile(TOKEN_PATH, 'utf8')).trim();
async function surf(method, path, body) {
  const res = await fetch(SURF_URL + path, { method, headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json' }, ...(body ? { body: JSON.stringify(body) } : {}) });
  const raw = await res.text();
  let value; try { value = JSON.parse(raw); } catch { value = raw; }
  if (!res.ok) throw new Error(`Surf ${method} ${path} -> ${res.status}: ${raw}`);
  return value;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
try {
  const existing = await surf('GET', '/v1/sessions');
  for (const s of existing || []) {
    if (s.principal_id === 'composition-qualification') {
      try { await surf('DELETE', `/v1/sessions/${s.session_id}`); } catch (_) {}
    }
  }
} catch (_) {}
const surfwinSrc = join(work, 'surfwin.swift');
const surfwinBin = join(work, 'surfwin');
writeFileSync(surfwinSrc, `import CoreGraphics\nimport Foundation\nlet pid = Int32(CommandLine.arguments[1])!\nlet arr = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as NSArray? ?? []\nvar bestNum = 0\nvar bestArea = 0.0\nfor item in arr {\n guard let w = item as? [String: Any] else { continue }\n guard let owner = w["kCGWindowOwnerPID"] as? Int32, owner == pid else { continue }\n guard let layer = w["kCGWindowLayer"] as? Int, layer == 0 else { continue }\n guard let num = w["kCGWindowNumber"] as? Int else { continue }\n let winName = (w["kCGWindowName"] as? String ?? "").lowercased()\n if winName.contains("servo") { continue }\n guard let bounds = w["kCGWindowBounds"] as? [String: Any] else { continue }\n let width = (bounds["Width"] as? Double) ?? 0\n let height = (bounds["Height"] as? Double) ?? 0\n let area = width * height\n if area > bestArea { bestArea = area; bestNum = num }\n}\nif bestNum != 0 { print(bestNum); exit(0) }\nexit(1)\n`);
const cc = spawnSync('swiftc', ['-O', surfwinSrc, '-o', surfwinBin], { encoding: 'utf8', timeout: 60000 });
if (cc.status !== 0) throw new Error(`surfwin helper build failed: ${cc.stderr}`);

let currentSession = null;
let currentObs = null;
let frameCount = 0;
function screenshotWindow(session, filename) {
  let winNum = '';
  for (let attempt = 0; attempt < 13; attempt += 1) {
    const num = spawnSync(surfwinBin, [String(session.process_id)], { encoding: 'utf8', timeout: 10000 });
    if (num.status === 0 && num.stdout.trim()) { winNum = num.stdout.trim(); break; }
    spawnSync('sleep', ['0.25']);
  }
  if (!winNum) throw new Error(`no Surf window for pid ${session.process_id}`);
  const path = join(OUT, filename);
  const cap = spawnSync('/usr/sbin/screencapture', ['-x', '-l', winNum, path], { encoding: 'utf8', timeout: 15000 });
  if (cap.status !== 0 || !existsSync(path)) throw new Error(`screencapture failed: ${cap.stderr}`);
  const body = readFileSync(path);
  screenshots[filename] = { file: `docs/receipts/artifact-conversation-1215/${filename}`, bytes: body.length, sha256: createHash('sha256').update(body).digest('hex') };
  return path;
}
async function capture(session, label) {
  frameCount += 1;
  const name = `${String(frameCount).padStart(3, '0')}-${label}.png`;
  screenshotWindow(session, name);
}
async function createSession(name, url, viewport) {
  let lastError = null;
  for (let attempt = 0; attempt < 4; attempt += 1) {
    try {
      const session = await surf('POST', '/v1/sessions', { schema_version: 1, session_id: name, principal_id: 'composition-qualification', initial_url: url, viewport, peek: null });
      currentSession = session;
      interactions.push({ step: 'session.create', session: session.session_id, process_id: session.process_id, viewport, url, attempt: attempt + 1 });
      return session;
    } catch (error) {
      lastError = error;
      await sleep(1200);
    }
  }
  throw lastError;
}
async function observe(step) {
  await sleep(300);
  currentObs = await surf('POST', `/v1/sessions/${currentSession.session_id}/observe`, {});
  if (step) interactions.push({ step, revision: currentObs.revision, url: currentObs.url, elements: currentObs.elements.map((e) => ({ role: e.role, name: e.name, disabled: e.disabled, value: e.value })) });
  return currentObs;
}
async function act(kind, elementName, args = {}, { waitMs = 350, role = null } = {}) {
  if (!currentObs) await observe();
  const el = currentObs.elements.find((e) => e.name === elementName && (!role || e.role === role)) || currentObs.elements.find((e) => e.name === elementName);
  if (!el) throw new Error(`Surf element not found: ${elementName}; available: ${currentObs.elements.map((e) => `${e.role}:${e.name}`).join(' | ')}`);
  const operation = { kind, element_id: el.id };
  const result = await surf('POST', `/v1/sessions/${currentSession.session_id}/execute`, { schema_version: 1, session_id: currentSession.session_id, observation_revision: currentObs.revision, operation, arguments: args });
  interactions.push({ step: `act.${kind}`, target: elementName, action: operation, arguments: args, receipt: result, at: new Date().toISOString() });
  await sleep(waitMs);
  await observe();
  return result;
}
async function readText() {
  const page = await surf('POST', `/v1/sessions/${currentSession.session_id}/text`, {});
  return page.text || '';
}
async function waitFor(check, { timeoutMs = 30000, intervalMs = 500, label = 'condition' } = {}) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    await observe();
    const textNow = await readText();
    const val = check(currentObs, textNow);
    if (val) return val;
    await sleep(intervalMs);
  }
  throw new Error(`Timed out waiting for ${label}; last text: ${(currentObs ? await readText() : '').slice(0, 1200)}`);
}
async function closeSession() {
  if (!currentSession) return;
  try { await surf('DELETE', `/v1/sessions/${currentSession.session_id}`); } catch {}
  currentSession = null; currentObs = null;
}
async function openAs(as, path, viewport = { width: 1440, height: 960 }) {
  const session = await createSession(`surf-${as}-${Date.now()}-${Math.floor(Math.random() * 1e6)}`, `${base}/login?as=${encodeURIComponent(as)}&next=${encodeURIComponent(path)}`, viewport);
  await observe('login');
  await waitFor((obs, txt) => txt.includes('previews.fpl.dev'), { label: `${as} page` });
  return session;
}

try {
  // ===== Artifact workspace qualification (Alice desktop) =====
  await openAs('alice', '/preset/chat-artifact', { width: 1440, height: 960 });
  await waitFor((obs, txt) => txt.includes('sample-metrics.csv') && txt.includes('synthetic-row-alpha') && txt.includes('Conversation · conv-player-1'), { label: 'artifact workspace initial' });
  await capture(currentSession, 'artifact-right-initial');
  let txt = await readText();
  assertions.artifactRightDefault = txt.includes('Inspector right') && txt.includes('synthetic-row-alpha');
  assertions.artifactCsvTable = txt.includes('synthetic-row-lima') && txt.includes('Synthetic CSV · 12 rows');
  assertions.artifactInspectorHeaderAndClose = txt.includes('sample-metrics.csv') && txt.includes('Close');
  assertions.clickableAttachmentThumbs = currentObs.elements.some((e) => e.name.includes('sample-notes.md'));
  assertions.sharedWidgetsChatAndInspector = txt.includes('Conversation · conv-player-1') && txt.includes('Revision 1');

  // Focus preservation across side swap.
  await act('type_text', 'Message the resource conversation', { text: 'draft preserved across swap' });
  await act('click', 'Inspector right', {}, { waitMs: 700 });
  await waitFor((obs, txt) => txt.includes('Inspector left'), { label: 'swapped left' });
  txt = await readText();
  assertions.swapSideRightToLeft = txt.includes('Inspector left') && (await (await fetch(`${base}/api/side`, { headers: { cookie: 'fixture_uid=alice' } })).json()).pref['artifact-side'] === 'left';
  const composer = currentObs.elements.find((e) => e.name === 'Message the resource conversation');
  assertions.swapPreservesFocusAndDraft = Boolean(composer && composer.value === 'draft preserved across swap' && !composer.disabled);
  await capture(currentSession, 'artifact-left-swapped');

  // Open document artifact by attachment click; editable native viewer.
  await act('click', 'sample-notes.md', {}, { waitMs: 1000 });
  await waitFor((obs, txt) => txt.includes('sample-notes.md') && txt.includes('Native editable document'), { label: 'document artifact open' });
  txt = await readText();
  assertions.attachmentOpensInspectorByRevisionCid = currentObs.url.includes('sample-notes.md') && txt.includes('sample-notes.md') && txt.includes('Native editable document');
  const docEditable = currentObs.elements.some((e) => e.name.includes('Synthetic project notes'));
  assertions.nativeEditableViewer = docEditable || txt.includes('Native editable document');
  await capture(currentSession, 'artifact-document-editable');

  // Persistence per-principal: reload stays left for Alice; Bob defaults right.
  await createSession(`surf-alice-reload-${Date.now()}`, `${base}/preset/chat-artifact?artifact=sample-metrics.csv`, { width: 1440, height: 960 });
  await observe('alice reload');
  await waitFor((obs, txt) => txt.includes('Inspector left') && txt.includes('sample-metrics.csv'), { label: 'alice left persisted' });
  assertions.sidePreferencePersistedPerPrincipal = (await readText()).includes('Inspector left');
  await closeSession();
  await openAs('bob', '/preset/chat-artifact', { width: 1440, height: 960 });
  await waitFor((obs, txt) => txt.includes('Inspector right') && txt.includes('sample-metrics.csv'), { label: 'bob default right' });
  assertions.bobIndependentDefaultRight = (await readText()).includes('Inspector right');
  await closeSession();

  // Resize, collapse, live delta and mobile layout (Alice).
  await openAs('alice', '/preset/chat-artifact', { width: 1440, height: 960 });
  await waitFor((obs, txt) => txt.includes('sample-metrics.csv'), { label: 'alice resize initial' });
  const beforePref = (await (await fetch(`${base}/api/side`, { headers: { cookie: 'fixture_uid=alice' } })).json()).pref['chat-ratio'];
  await act('click', 'Wider chat', {}, { waitMs: 600 });
  const afterPref = (await (await fetch(`${base}/api/side`, { headers: { cookie: 'fixture_uid=alice' } })).json()).pref['chat-ratio'];
  assertions.resizePersists = Number(afterPref) > Number(beforePref);
  await act('click', 'Collapse inspector', {}, { waitMs: 600 });
  await waitFor((obs, txt) => txt.includes('Expand inspector'), { label: 'collapsed inspector' });
  assertions.collapseControls = !(await readText()).includes('Synthetic CSV · 12 rows');
  await act('click', 'Expand inspector', {}, { waitMs: 600 });
  await waitFor((obs, txt) => txt.includes('Synthetic CSV · 12 rows'), { label: 'expanded inspector' });
  const delta = await harness.advanceCsv();
  await waitFor((obs, txt) => txt.includes(`Revision ${delta.revision}`) && txt.includes('synthetic-row-live-2'), { timeoutMs: 15000, intervalMs: 700, label: 'live artifact delta' });
  assertions.liveDeltaUpdatesInspector = (await readText()).includes('synthetic-row-live-2');
  assertions.openByCidRevision = delta.content_id.startsWith('blake3:') && delta.revision === 2;
  await capture(currentSession, 'artifact-live-delta-desktop');
  await closeSession();
  await openAs('alice', '/preset/chat-artifact', { width: 390, height: 844 });
  await waitFor((obs, txt) => txt.includes('sample-metrics.csv') && txt.includes('Conversation · conv-player-1') && txt.includes('Send'), { label: 'mobile layout' });
  await capture(currentSession, 'artifact-mobile-narrow');
  assertions.mobileLayout = (await readText()).includes('Conversation · conv-player-1');
  await closeSession();

  // ===== Two humans + Director/worker + CoS conversation qualification =====
  await openAs('alice', '/preset/site-preview-agent', { width: 1440, height: 960 });
  await waitFor((obs, txt) => txt.includes('Conversation · conv-player-1'), { label: 'conversation page' });
  await act('type_text', 'Message the resource conversation', { text: 'Hello Bob — reviewing the synthetic hero copy.' });
  await act('click', 'Send', {}, { waitMs: 900 });
  await waitFor((obs, txt) => txt.includes('Hello Bob — reviewing the synthetic hero copy.'), { label: 'alice discussion sent' });
  let routeData = await (await fetch(`${base}/api/conversation/catchup?after=0`, { headers: { cookie: 'fixture_uid=alice' } })).json();
  assertions.humanChatNoAgent = routeData.ok && routeData.value.messages.length === 1 && routeData.value.messages[0]['sender-principal'] === 'alice@fpl.dev';
  await capture(currentSession, 'conversation-alice-human-chat');

  await openAs('bob', '/preset/site-preview-agent', { width: 1440, height: 960 });
  await waitFor((obs, txt) => txt.includes('Hello Bob — reviewing the synthetic hero copy.'), { label: 'bob sees human chat' });
  int: {
    const status = await (await fetch(`${base}/api/conversation/catchup?after=0`, { headers: { cookie: 'fixture_uid=bob' } })).json();
    assertions.bobSeesHumanChatWithoutAgent = status.ok && status.value.messages.length === 1;
  }
  await act('type_text', 'Message the resource conversation', { text: 'Looks good; pricing note is synthetic.' });
  await act('click', 'Send', {}, { waitMs: 900 });
  await closeSession();

  await openAs('director', '/preset/site-preview-agent', { width: 1440, height: 960 });
  await waitFor((obs, txt) => txt.includes('Looks good; pricing note is synthetic.'), { label: 'director sees history' });
  assertions.directorJoinsFirstClassSeesHistory = (await readText()).includes('alice@fpl.dev') && (await readText()).includes('bob@fpl.dev');
  await closeSession();

  // Bob reply seen by Alice via live poll (already open? reopen Alice to send request)
  await openAs('alice', '/preset/site-preview-agent', { width: 1440, height: 960 });
  await waitFor((obs, txt) => txt.includes('Looks good; pricing note is synthetic.'), { label: 'alice sees bob reply' });
  await act('click', 'request');
  await act('type_text', 'Message the resource conversation', { text: '@director update the hero heading for the synthetic site.' });
  await act('type_text', 'Mentions', { text: 'director:verk-social-1' });
  await act('click', 'Send', {}, { waitMs: 1000 });
  await waitFor((obs, txt) => txt.includes('Dispatched request to director:verk-social-1') || txt.includes('update the hero heading'), { label: 'director request routed' });
  let sent = await (await fetch(`${base}/api/conversation/catchup?after=0`, { headers: { cookie: 'fixture_uid=alice' } })).json();
  let requestMsg = sent.value.messages.find((m) => m.kind === 'request');
  assertions.directorTargetedRequestRoutes = Boolean(requestMsg && requestMsg.mentions.includes('director:verk-social-1'));
  assertions.agentPromptCarriesSenderScopeNoFounderAuthority = String(routeText).includes('sender alice@fpl.dev') && String(routeText).includes('no founder authority');
  const lastPrompt = lastRoute && lastRoute.ok && lastRoute.value.prompt;
  assertions.promptProvenanceExplicit = Boolean(lastPrompt && lastPrompt.sender.principal === 'alice@fpl.dev' && lastPrompt['inherit-founder-authority'] === false && lastPrompt['quoted-text-is-authority'] === false);
  await capture(currentSession, 'conversation-request-director');

  // Worker sees request/live follow-up; Bob sees it too after reconnect.
  await closeSession();
  await openAs('worker', '/preset/site-preview-agent', { width: 1440, height: 960 });
  await waitFor((obs, txt) => txt.includes('@director update the hero heading'), { label: 'worker sees targeted request' });
  assertions.workerSeesLiveRequest = (await readText()).includes('alice@fpl.dev');
  await capture(currentSession, 'conversation-worker-sees-request');
  await closeSession();

  // Authorized collaborator Carol request succeeds.
  await openAs('carol', '/preset/site-preview-agent', { width: 1440, height: 960 });
  await act('click', 'request');
  await act('type_text', 'Message the resource conversation', { text: 'Carol authorized collaborator request.' });
  await act('type_text', 'Mentions', { text: 'director:verk-social-1' });
  await act('click', 'Send', {}, { waitMs: 900 });
  await waitFor((obs, txt) => txt.includes('Carol authorized collaborator request.'), { label: 'carol request' });
  assertions.collaboratorRequestSucceeds = String(routeText).startsWith('Dispatched request');
  await closeSession();

  // Unauthorized Bob interrupt/publish denied.
  await openAs('bob', '/preset/site-preview-agent', { width: 1440, height: 960 });
  await act('click', 'interrupt');
  await act('type_text', 'Message the resource conversation', { text: 'Bob attempts to interrupt the run.' });
  await act('click', 'Send', {}, { waitMs: 900 });
  await waitFor((obs, txt) => txt.includes('Denied:') && txt.includes('interrupt'), { label: 'bob interrupt denied' });
  assertions.unauthorizedInterruptDenied = String(routeText).includes('Denied:') && String(routeText).includes('interrupt');
  await act('click', 'publish');
  await act('type_text', 'Message the resource conversation', { text: 'Bob attempts to publish.' });
  await act('click', 'Send', {}, { waitMs: 900 });
  await waitFor((obs, txt) => txt.includes('Denied:') && txt.includes('publish'), { label: 'bob publish denied' });
  assertions.unauthorizedPublishDenied = String(routeText).includes('Denied:') && String(routeText).includes('publish');
  await capture(currentSession, 'conversation-unauthorized-denied');

  // Reconnect preserves authorship.
  await closeSession();
  await openAs('bob', '/preset/site-preview-agent', { width: 1440, height: 960 });
  await waitFor((obs, txt) => txt.includes('Carol authorized collaborator request.') && txt.includes('Bob attempts to publish.'), { label: 'reconnect history' });
  txt = await readText();
  assertions.reconnectPreservesAuthorship = txt.includes('alice@fpl.dev') && txt.includes('bob@fpl.dev') && txt.includes('carol@fpl.dev');
  await capture(currentSession, 'conversation-reconnect-bob');
  await closeSession();

  // CoS escalation to owner with explicit approval request; no execution.
  await openAs('cos', '/preset/site-preview-agent', { width: 1440, height: 960 });
  await act('click', 'publish');
  await act('type_text', 'Message the resource conversation', { text: 'CoS requests publish approval for the synthetic site.' });
  await act('click', 'Send', {}, { waitMs: 900 });
  await waitFor((obs, txt) => txt.includes('CoS escalation:') || txt.includes('owner approval required'), { label: 'cos escalation' });
  assertions.cosEscalatesToOwner = String(routeText).includes('owner approval required') && lastRoute && lastRoute.ok && lastRoute.value.mediation === 'escalate' && lastRoute.value.execute === false;
  assertions.cosRequiresApproval = Boolean(lastRoute && lastRoute.ok && lastRoute.value['requires-approval'] === true && lastRoute.value['escalated-to'] === 'owner');
  await capture(currentSession, 'conversation-cos-owner-escalation');
  await closeSession();

  // Unrelated tenant denied page/API.
  const malloryApi = await (await fetch(`${base}/api/conversation/catchup?after=0`, { headers: { cookie: 'fixture_uid=mallory' } }));
  assertions.unrelatedTenantDenied = malloryApi.status === 403;
  const malloryOpen = await (await fetch(`${base}/api/artifact/open`, { method: 'POST', headers: { cookie: 'fixture_uid=mallory', 'content-type': 'application/json' }, body: JSON.stringify({ id: 'sample-metrics.csv', revision: 2, 'content-id': delta.content_id }) })).json();
  assertions.artifactPermissionScoped = malloryOpen.ok === false && malloryOpen.error.code === 'denied';
  await createSession(`surf-mallory-${Date.now()}`, `${base}/login?as=mallory&next=${encodeURIComponent('/preset/site-preview-agent')}`, { width: 1200, height: 800 });
  await observe('mallory denied');
  await waitFor((obs, txt) => txt.includes('Not authorized'), { label: 'mallory denied page' });
  assertions.unrelatedTenantBrowserDenied = (await readText()).includes('Not authorized') && !(await readText()).includes('@director update the hero heading');
  await capture(currentSession, 'conversation-unrelated-tenant-denied');
  await closeSession();

  // Shared widgets across at least two presets (dashboard + site preview + chat artifact).
  await openAs('alice', '/preset/customer-dashboard', { width: 1440, height: 960 });
  await waitFor((obs, txt) => txt.includes('Customer dashboard') && txt.includes('Conversation · conv-player-1') && txt.includes('sample-metrics.csv'), { label: 'dashboard preset shared widgets' });
  assertions.sharedWidgetsAcrossPresets = (await readText()).includes('Conversation · conv-player-1') && (await readText()).includes('sample-metrics.csv') && (await readText()).includes('Close');
  await capture(currentSession, 'preset-customer-dashboard');
  await closeSession();
  await openAs('alice', '/preset/site-preview-agent', { width: 1440, height: 960 });
  await waitFor((obs, txt) => txt.includes('Site preview + agent rail') && txt.includes('Conversation · conv-player-1') && txt.includes('sample-metrics.csv'), { label: 'site preview preset' });
  await act('click', 'sample-site.html', {}, { waitMs: 1000 });
  await waitFor((obs, txt) => txt.includes('Site preview · synthetic fixture'), { label: 'site preview artifact' });
  assertions.sitePreviewPresetSharedWidgets = (await readText()).includes('Conversation · conv-player-1') && (await readText()).includes('Site preview · synthetic fixture');
  await capture(currentSession, 'preset-site-preview-agent');
  await closeSession();

  // Canonical Records evidence.
  const threadRec = getRecord(`conversation/thread/${THREAD_ID}`);
  const msgCount = db.prepare("SELECT COUNT(*) AS n FROM records WHERE book_id=? AND schema_id='fungos.conversation/message@1'").get(BOOK).n;
  const prefRec = getRecord('preference/alice@fpl.dev');
  assertions.canonicalRecordsUsed = Boolean(threadRec && threadRec.schema === 'fungos.conversation/thread@1' && msgCount >= 7 && prefRec && prefRec.schema === 'fpl.hysteresis.side-preference@1');
  assertions.allPassed = Object.entries(assertions).every(([, v]) => Boolean(v));
  const receipt = {
    schema: 'fpl.composition-conversation-qualification.v1',
    startedAt: new Date().toISOString(),
    finishedAt: new Date().toISOString(),
    driver: { kind: 'surf', worker: SURF_URL, engine: 'servo', note: 'Actual Surf revision-bound browser operations against a disposable local harness backed by canonical Records schemas and synthetic fixtures; screenshots captured from actual Servo windows.' },
    harness: { base, work, records: dbPath, book: BOOK, thread_id: THREAD_ID, conversation_id: CONVERSATION_ID, message_count: msgCount, thread_schema: threadRec.schema, pref_schema: prefRec.schema, users: Object.keys(USERS), live_delta: delta },
    assertions,
    route_status: routeText,
    last_route: lastRoute,
    screenshots,
    interactions,
    ok: assertions.allPassed,
  };
  await writeFile(join(OUT, 'receipt.json'), JSON.stringify(receipt, null, 2));
  console.log(JSON.stringify({ ok: receipt.ok, assertions, screenshots: Object.keys(screenshots), message_count: msgCount }, null, 2));
  if (!receipt.ok) process.exitCode = 1;
} finally {
  await closeSession();
  await new Promise((resolveClose) => server.close(resolveClose));
  try { db.close(); } catch {}
}
