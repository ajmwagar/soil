// SPDX-License-Identifier: MIT OR Apache-2.0
// Bounded WebGPU scalar-field animation for the typed WaveLab contract.
//
// Contract: soil.field.scalar.animation.v1. Soil owns the scientific arrays and
// scalar-field records; this module only presents them. The WGSL below is fixed
// module source. A scene can never supply shader text, bind layouts, URLs or
// credentials. If WebGPU is unavailable (or the device is lost) the same typed
// scene is drawn by the Canvas2D fallback, with the same playback/scrub/hover.
const SCHEMA = 'soil.field.scalar.animation.v1';
const FIELD_SCHEMA = 'soil.field.scalar.v1';
const MAX_GRID = 256;
const MAX_FRAMES = 256;
const MAX_SOURCES = 8;
const ANALYTIC_KIND = 'two-source-interference@1';
const MAX_FRAMEBUFFER_DIM = 4096;
const MAX_DPR = 2;
// Plot geometry is computed from the scientific domain, not from the widget
// width. Equal physical extents therefore stay square and unequal extents keep
// the domain's aspect ratio; one CSS/device pixel always represents the same
// distance on both axes. Margins are compact and responsive.
const PLOT_MARGINS = {
  narrow: { left: 34, right: 60, top: 18, bottom: 30 },
  medium: { left: 42, right: 72, top: 22, bottom: 36 },
  wide: { left: 48, right: 84, top: 24, bottom: 38 },
};
const THEME = {
  light: {
    background: '#ffffff', panel: '#f8fafc', border: '#d9e0ea', plot: '#ffffff',
    text: '#0f172a', muted: '#64748b', axis: '#475569',
    grid: 'rgba(148,163,184,.35)', accent: '#2563eb',
    tipBg: 'rgba(15,23,42,.94)', tipFg: '#f8fafc', warn: '#b45309',
  },
  dark: {
    background: '#0b1020', panel: '#111827', border: '#263349', plot: '#0b1020',
    text: '#e5e7eb', muted: '#94a3b8', axis: '#cbd5e1',
    grid: 'rgba(148,163,184,.22)', accent: '#60a5fa',
    tipBg: 'rgba(2,6,23,.96)', tipFg: '#f8fafc', warn: '#fbbf24',
  },
};

const STYLE = `
.mu-wavelab{--wl-fg:#0f172a;--wl-muted:#64748b;--wl-bg:#ffffff;--wl-panel:#f8fafc;--wl-border:#d9e0ea;--wl-plot:#ffffff;--wl-grid:rgba(148,163,184,.35);--wl-axis:#475569;--wl-accent:#2563eb;--wl-tip-bg:rgba(15,23,42,.94);--wl-tip-fg:#f8fafc;--wl-warn:#b45309;font:13px/1.45 ui-sans-serif,system-ui;color:var(--wl-fg);background:var(--wl-bg);border:1px solid var(--wl-border);border-radius:8px;overflow:hidden;color-scheme:light}
.mu-wavelab[data-theme="dark"]{--wl-fg:#e5e7eb;--wl-muted:#94a3b8;--wl-bg:#0b1020;--wl-panel:#111827;--wl-border:#263349;--wl-plot:#0b1020;--wl-grid:rgba(148,163,184,.22);--wl-axis:#cbd5e1;--wl-accent:#60a5fa;--wl-tip-bg:rgba(2,6,23,.96);--wl-tip-fg:#f8fafc;--wl-warn:#fbbf24;color-scheme:dark}
.mu-wavelab .wl-head{display:flex;gap:8px;align-items:baseline;padding:6px 10px;border-bottom:1px solid var(--wl-border);background:var(--wl-panel)}
.mu-wavelab .wl-title{font-weight:650;font-size:14px}.mu-wavelab .wl-mode{color:var(--wl-muted);font-size:10.5px}
.mu-wavelab .wl-mode b{color:var(--wl-fg)}
.mu-wavelab .wl-wrap{position:relative;background:var(--wl-plot);overflow:hidden;touch-action:none;height:clamp(320px,52vh,640px);min-height:280px}
.mu-wavelab .wl-params{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:4px 10px;padding:6px 10px;border-bottom:1px solid var(--wl-border);background:var(--wl-panel)}
.mu-wavelab .wl-params[hidden]{display:none}
.mu-wavelab .wl-control{min-width:0}.mu-wavelab .wl-control label{display:flex;justify-content:space-between;gap:6px;color:var(--wl-muted);font-size:10px;margin-bottom:1px}.mu-wavelab .wl-control output{color:var(--wl-fg);font:10px/1.2 ui-monospace,monospace}.mu-wavelab .wl-control input{width:100%;accent-color:var(--wl-accent)}
.mu-wavelab canvas{position:absolute;inset:0;display:block;width:100%;height:100%}
.mu-wavelab canvas.wl-overlay{pointer-events:none}
.mu-wavelab .wl-tip{position:absolute;display:none;z-index:4;max-width:250px;padding:5px 7px;border:1px solid var(--wl-border);border-radius:6px;background:var(--wl-tip-bg);color:var(--wl-tip-fg);font:11px/1.35 ui-monospace,monospace;pointer-events:none;white-space:pre}
.mu-wavelab .wl-controls{display:flex;gap:6px;align-items:center;padding:5px 10px;border-top:1px solid var(--wl-border);background:var(--wl-panel)}
.mu-wavelab button{font:11px/1.2 ui-sans-serif,system-ui;border:1px solid var(--wl-border);background:var(--wl-bg);border-radius:5px;padding:4px 7px;color:var(--wl-fg);cursor:pointer}
.mu-wavelab button:hover{background:var(--wl-panel);border-color:var(--wl-axis)}
.mu-wavelab input[type=range]{flex:1;min-width:80px;accent-color:var(--wl-accent)}
.mu-wavelab .wl-time,.mu-wavelab .wl-status{font:10.5px/1.2 ui-monospace,monospace;color:var(--wl-muted);white-space:nowrap}
.mu-wavelab .wl-status{margin-left:auto}
.mu-wavelab .wl-fallback{color:var(--wl-warn)}
@media(max-width:640px){.mu-wavelab .wl-wrap{height:clamp(300px,46vh,420px)}.mu-wavelab .wl-head{flex-wrap:wrap}.mu-wavelab .wl-controls{flex-wrap:wrap}.mu-wavelab .wl-status{width:100%;margin-left:0}}
`;

const FIELD_WGSL = `
struct Params { z0: f32, z1: f32, pad0: f32, pad1: f32 };
@group(0) @binding(0) var field_tex: texture_2d<f32>;
@group(0) @binding(1) var<uniform> params: Params;

fn viridis(t: f32) -> vec3<f32> {
  let x = clamp(t, 0.0, 1.0);
  // Fixed polynomial approximation of the Viridis perceptual ramp.
  let r = clamp(-0.014 + 1.44 * x - 1.00 * x * x + 0.11 * x * x * x, 0.0, 1.0);
  let g = clamp(0.09 + 1.28 * x - 2.10 * x * x + 1.20 * x * x * x, 0.0, 1.0);
  let b = clamp(0.30 + 1.10 * x - 3.80 * x * x + 2.90 * x * x * x, 0.0, 1.0);
  return vec3<f32>(r, g, b);
}
struct VOut { @builtin(position) pos: vec4<f32>, @location(0) uv: vec2<f32> };
@vertex
fn vs_main(@builtin(vertex_index) vi: u32) -> VOut {
  var p = array<vec2<f32>, 3>(vec2<f32>(-1.0, -3.0), vec2<f32>(-1.0, 1.0), vec2<f32>(3.0, 1.0));
  var uv = array<vec2<f32>, 3>(vec2<f32>(0.0, 2.0), vec2<f32>(0.0, 0.0), vec2<f32>(2.0, 0.0));
  var out: VOut;
  out.pos = vec4<f32>(p[vi], 0.0, 1.0);
  out.uv = uv[vi];
  return out;
}
@fragment
fn fs_main(in: VOut) -> @location(0) vec4<f32> {
  let dims = vec2<i32>(textureDimensions(field_tex));
  let uv = clamp(in.uv, vec2<f32>(0.0, 0.0), vec2<f32>(0.999999, 0.999999));
  let xy = vec2<i32>(uv * vec2<f32>(dims));
  let raw = textureLoad(field_tex, xy, 0).r;
  let span = max(params.z1 - params.z0, 1e-12);
  return vec4<f32>(viridis((raw - params.z0) / span), 1.0);
}
`;


const ANALYTIC_WGSL = `
struct WaveParams {
  domain: vec4<f32>,
  time: f32,
  wavelength: f32,
  speed: f32,
  count: u32,
  z0: f32,
  z1: f32,
  regularization: f32,
  pad: f32,
  sources: array<vec4<f32>, 8>,
};
@group(0) @binding(0) var<uniform> params: WaveParams;

fn viridis(t: f32) -> vec3<f32> {
  let x = clamp(t, 0.0, 1.0);
  let r = clamp(-0.014 + 1.44 * x - 1.00 * x * x + 0.11 * x * x * x, 0.0, 1.0);
  let g = clamp(0.09 + 1.28 * x - 2.10 * x * x + 1.20 * x * x * x, 0.0, 1.0);
  let b = clamp(0.30 + 1.10 * x - 3.80 * x * x + 2.90 * x * x * x, 0.0, 1.0);
  return vec3<f32>(r, g, b);
}
fn two_source_field(x: f32, y: f32) -> f32 {
  let k = 6.283185307179586 / max(params.wavelength, 1e-12);
  let omega = k * params.speed;
  var sum = 0.0;
  for (var i: u32 = 0u; i < 8u; i = i + 1u) {
    if (i >= params.count) { break; }
    let src = params.sources[i];
    let dx = x - src.x;
    let dy = y - src.y;
    let r = max(sqrt(dx * dx + dy * dy), params.regularization);
    sum = sum + (src.z / r) * sin(k * r - omega * params.time + src.w);
  }
  return sum;
}
struct VOut { @builtin(position) pos: vec4<f32>, @location(0) uv: vec2<f32> };
@vertex
fn vs_main(@builtin(vertex_index) vi: u32) -> VOut {
  var p = array<vec2<f32>, 3>(vec2<f32>(-1.0, -3.0), vec2<f32>(-1.0, 1.0), vec2<f32>(3.0, 1.0));
  var uv = array<vec2<f32>, 3>(vec2<f32>(0.0, 2.0), vec2<f32>(0.0, 0.0), vec2<f32>(2.0, 0.0));
  var out: VOut;
  out.pos = vec4<f32>(p[vi], 0.0, 1.0);
  out.uv = uv[vi];
  return out;
}
@fragment
fn fs_main(in: VOut) -> @location(0) vec4<f32> {
  let uv = clamp(in.uv, vec2<f32>(0.0, 0.0), vec2<f32>(1.0, 1.0));
  let x = mix(params.domain.x, params.domain.y, uv.x);
  let y = mix(params.domain.w, params.domain.z, uv.y);
  let raw = two_source_field(x, y);
  let span = max(params.z1 - params.z0, 1e-12);
  return vec4<f32>(viridis((raw - params.z0) / span), 1.0);
}
`;

function ensureStyle() {
  if (document.getElementById('mu-wavelab-style')) return;
  const style = document.createElement('style');
  style.id = 'mu-wavelab-style';
  style.textContent = STYLE;
  document.head.appendChild(style);
}

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function finite(value, fallback = 0) { const n = Number(value); return Number.isFinite(n) ? n : fallback; }
function fmt(value) {
  const n = Number(value); if (!Number.isFinite(n)) return '—';
  const a = Math.abs(n);
  if (a !== 0 && (a < 0.01 || a >= 100000)) return n.toExponential(1);
  if (a >= 100) return n.toFixed(0);
  if (a >= 10) return n.toFixed(1);
  return n.toFixed(3).replace(/0+$/, '').replace(/\.$/, '');
}
function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
function niceTicks(lo, hi, count = 5) {
  if (!(hi > lo)) hi = lo + 1;
  const raw = (hi - lo) / count;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const norm = raw / mag;
  const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10) * mag;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-6; v += step) out.push(v);
  return out;
}
function decodeBase64F32(text, expected) {
  const binary = atob(String(text || ''));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  if (bytes.byteLength % 4 !== 0) throw new Error('field array is not aligned float32');
  const values = new Float32Array(bytes.buffer);
  if (values.length !== expected) throw new Error(`field array has ${values.length} values, expected ${expected}`);
  return values;
}
function normalizeValues(frame, expected, index) {
  if (typeof frame['values-base64'] === 'string') return decodeBase64F32(frame['values-base64'], expected);
  if (Array.isArray(frame.values)) {
    const values = new Float32Array(expected);
    for (let i = 0; i < expected; i += 1) {
      const n = Number(frame.values[i]);
      values[i] = Number.isFinite(n) ? n : NaN;
    }
    return values;
  }
  throw new Error(`frame ${index} has no typed values`);
}

export function normalizeScene(raw) {
  if (!raw || typeof raw !== 'object') throw new Error('scene is not an object');
  if (raw.schema !== SCHEMA) throw new Error(`scene schema ${raw.schema || '(missing)'} is not ${SCHEMA}`);
  const grid = raw.grid || raw.field || {};
  const nx = Math.floor(finite(grid.nx, 128));
  const ny = Math.floor(finite(grid.ny, 128));
  if (!(nx >= 1 && ny >= 1 && nx <= MAX_GRID && ny <= MAX_GRID)) throw new Error('field grid is outside the bound');
  const x0 = finite(grid.x0, -1), x1 = finite(grid.x1, 1);
  const y0 = finite(grid.y0, -1), y1 = finite(grid.y1, 1);
  if (!(x1 > x0) || !(y1 > y0)) throw new Error('field domain must be increasing');
  const fps = clamp(finite((raw.playback || {}).fps, 24), 1, 60);
  const model = raw.model;
  let decoded = [];
  let analytic = null;
  if (model) {
    if (model.kind !== ANALYTIC_KIND) throw new Error(`model kind ${model.kind || '(missing)'} is not ${ANALYTIC_KIND}`);
    if (model.evaluation && model.evaluation !== 'wgsl-fragment') throw new Error('analytic model evaluation must be wgsl-fragment');
    const sources = Array.isArray(model.sources) ? model.sources : [];
    if (!(sources.length >= 1 && sources.length <= MAX_SOURCES)) throw new Error(`source count is outside 1..${MAX_SOURCES}`);
    const parsedSources = sources.map((source, index) => {
      const item = { x: finite(source.x), y: finite(source.y), amplitude: finite(source.amplitude), phase: finite(source.phase) };
      if (!Object.values(item).every(Number.isFinite)) throw new Error(`source ${index} has a non-finite parameter`);
      if (Math.abs(item.amplitude) > 100) throw new Error(`source ${index} amplitude is outside the bound`);
      return item;
    });
    const wavelength = finite(model.wavelength_m, NaN);
    const speed = finite(model.speed_m_s, NaN);
    const regularization = finite(model.regularization_m, 0.005);
    const duration = finite(model.time?.duration_s, 2);
    const startTime = finite(model.time?.start_s, 0);
    if (!(wavelength > 0) || !(speed >= 0) || !(regularization > 0)) throw new Error('analytic wave parameters are invalid');
    if (!(duration > 0 && duration <= 60) || startTime < 0) throw new Error('analytic timebase is outside the bound');
    const display = model.display || raw.display || {};
    const zMin = finite(display['z-min'], -1), zMax = finite(display['z-max'], 1);
    if (!(zMax > zMin)) throw new Error('analytic display range must be increasing');
    const frameCount = Math.max(2, Math.min(MAX_FRAMES, Math.round(duration * fps) + 1));
    decoded = Array.from({ length: frameCount }, (_, index) => ({ index, t: startTime + index / fps, zMin, zMax }));
    analytic = {
      kind: model.kind,
      evaluation: 'wgsl-fragment',
      sources: parsedSources,
      wavelength,
      speed,
      regularization,
      startTime,
      duration,
      frameCount,
      wavenumber: 2 * Math.PI / wavelength,
      angularFrequency: 2 * Math.PI * speed / wavelength,
      displayRule: String(display.rule || 'explicit display clipping'),
      probe: model.probe || null,
    };
  } else {
    const frames = raw.frames;
    if (!Array.isArray(frames) || frames.length < 1 || frames.length > MAX_FRAMES) throw new Error('frame count is outside the bound');
    decoded = frames.map((frame, index) => {
      const values = normalizeValues(frame || {}, nx * ny, index);
      let lo = Infinity, hi = -Infinity;
      for (const value of values) if (Number.isFinite(value)) { lo = Math.min(lo, value); hi = Math.max(hi, value); }
      return {
        index,
        t: finite(frame.t, index / fps),
        values,
        zMin: Number.isFinite(lo) ? lo : 0,
        zMax: Number.isFinite(hi) ? hi : 1,
      };
    });
  }
  const zMin = analytic ? finite((model.display || raw.display || {})['z-min'], -1) : (Number.isFinite(Number(raw['z-min'])) ? Number(raw['z-min']) : Math.min(...decoded.map((f) => f.zMin)));
  const zMax = analytic ? finite((model.display || raw.display || {})['z-max'], 1) : (Number.isFinite(Number(raw['z-max'])) ? Number(raw['z-max']) : Math.max(...decoded.map((f) => f.zMax)));
  const display = raw.display || (model && model.display) || {};
  const displayMin = analytic ? zMin : (Number.isFinite(Number(display['z-min'])) ? Number(display['z-min']) : zMin);
  const displayMax = analytic ? zMax : (Number.isFinite(Number(display['z-max'])) ? Number(display['z-max']) : zMax);
  return {
    schema: SCHEMA,
    provider: String(raw.provider || 'unknown'),
    title: String(raw.title || 'Scalar field animation'),
    subtitle: String(raw.subtitle || ''),
    source: String(raw.source || ''),
    units: { x: String((raw.units || {}).x || ''), y: String((raw.units || {}).y || ''), z: String((raw.units || {}).z || ''), t: String((raw.units || {}).t || 's') },
    grid: { nx, ny, x0, x1, y0, y1 },
    playback: { fps, loop: (raw.playback || {}).loop !== false, frameCount: decoded.length },
    frames: decoded,
    analytic,
    zMin: Math.min(displayMin, displayMax - 1e-12),
    zMax: Math.max(displayMax, displayMin + 1e-12),
    actualZMin: Math.min(zMin, zMax - 1e-12),
    actualZMax: Math.max(zMax, zMin + 1e-12),
    displayClipped: !!analytic || displayMin !== zMin || displayMax !== zMax || !!display.rule,
    displayRule: String(display.rule || (analytic ? analytic.displayRule : '')),
    fieldSchema: String((raw.field || {}).schema || FIELD_SCHEMA),
    controls: Array.isArray(raw.controls) ? raw.controls.map((control) => ({ ...control })) : [],
    reactiveRequestId: Number.isFinite(Number(raw.reactive_request_id)) ? Number(raw.reactive_request_id) : -1,
    reactiveTiming: raw.reactive_timing && typeof raw.reactive_timing === 'object' ? raw.reactive_timing : null,
    localRevision: 0,
  };
}

function analyticValue(scene, x, y, time) {
  const model = scene.analytic;
  if (!model) return NaN;
  const k = 2 * Math.PI / model.wavelength;
  const omega = k * model.speed;
  let sum = 0;
  for (const source of model.sources) {
    const dx = x - source.x, dy = y - source.y;
    const r = Math.max(Math.hypot(dx, dy), model.regularization);
    sum += (source.amplitude / r) * Math.sin(k * r - omega * time + source.phase);
  }
  return sum;
}

function dataColorRGB(t) {
  const x = clamp(t, 0, 1);
  const r = clamp(-0.014 + 1.44 * x - 1.00 * x * x + 0.11 * x * x * x, 0, 1);
  const g = clamp(0.09 + 1.28 * x - 2.10 * x * x + 1.20 * x * x * x, 0, 1);
  const b = clamp(0.30 + 1.10 * x - 3.80 * x * x + 2.90 * x * x * x, 0, 1);
  return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
}
function dataColor(t) { const [r, g, b] = dataColorRGB(t); return `rgb(${r},${g},${b})`; }
function hexRgb(hex) {
  const text = String(hex || '').trim();
  const m = /^#([0-9a-f]{6})$/i.exec(text);
  if (m) {
    const n = parseInt(m[1], 16);
    return { r: ((n >> 16) & 255) / 255, g: ((n >> 8) & 255) / 255, b: (n & 255) / 255 };
  }
  const short = /^#([0-9a-f]{3})$/i.exec(text);
  if (short) {
    const [r, g, b] = short[1].split('').map((c) => parseInt(c + c, 16) / 255);
    return { r, g, b };
  }
  return { r: 1, g: 1, b: 1 };
}
function detectTheme() {
  const roots = [document.documentElement, document.body].filter(Boolean);
  for (const node of roots) {
    const flag = node.getAttribute && node.getAttribute('data-jp-theme-light');
    if (flag === 'false') return 'dark';
    if (flag === 'true') return 'light';
    if (node.classList && (node.classList.contains('jp-mod-theme-dark') || node.classList.contains('theme-dark'))) return 'dark';
  }
  try { if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) return 'dark'; } catch (_) { /* no media query */ }
  try {
    const bg = getComputedStyle(document.body).backgroundColor || '';
    const m = /rgba?\((\d+)[, ]+(\d+)[, ]+(\d+)/.exec(bg);
    if (m) {
      const [r, g, b] = [Number(m[1]), Number(m[2]), Number(m[3])];
      if ((0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 < 0.45) return 'dark';
    }
  } catch (_) { /* computed style can fail in detached documents */ }
  return 'light';
}

async function createWebGpu(canvas, onLost) {
  if (!navigator.gpu) throw new Error('navigator.gpu is absent');
  if (typeof navigator.gpu.requestAdapter !== 'function') throw new Error('requestAdapter is absent');
  const adapter = await navigator.gpu.requestAdapter({ powerPreference: 'high-performance' });
  if (!adapter) throw new Error('no WebGPU adapter');
  const device = await adapter.requestDevice();
  const context = canvas.getContext('webgpu');
  if (!context) throw new Error('no WebGPU canvas context');
  const format = navigator.gpu.getPreferredCanvasFormat();
  context.configure({ device, format, alphaMode: 'opaque', usage: GPUTextureUsage.RENDER_ATTACHMENT | GPUTextureUsage.COPY_SRC });

  const arrayModule = device.createShaderModule({ code: FIELD_WGSL });
  const arrayPipeline = device.createRenderPipeline({
    layout: 'auto',
    vertex: { module: arrayModule, entryPoint: 'vs_main' },
    fragment: { module: arrayModule, entryPoint: 'fs_main', targets: [{ format }] },
    primitive: { topology: 'triangle-list' },
  });
  const analyticModule = device.createShaderModule({ code: ANALYTIC_WGSL });
  const analyticPipeline = device.createRenderPipeline({
    layout: 'auto',
    vertex: { module: analyticModule, entryPoint: 'vs_main' },
    fragment: { module: analyticModule, entryPoint: 'fs_main', targets: [{ format }] },
    primitive: { topology: 'triangle-list' },
  });

  const rawInfo = adapter.info || {};
  const isFallbackAdapter = !!adapter.isFallbackAdapter;
  const adapterText = `${rawInfo.vendor || ''} ${rawInfo.architecture || ''} ${rawInfo.device || ''} ${rawInfo.description || ''}`;
  const softwareAdapter = isFallbackAdapter || /swiftshader|llvmpipe|softpipe|software|mesa offscreen/i.test(adapterText);
  const info = { vendor: rawInfo.vendor || '', architecture: rawInfo.architecture || '', device: rawInfo.device || '', description: rawInfo.description || '', backend: rawInfo.backend || '', isFallbackAdapter, software: softwareAdapter, class: softwareAdapter ? 'software' : 'hardware' };
  let state = null;
  device.lost.then((lost) => { onLost({ reason: lost.reason || 'unknown', message: lost.message || '' }); });

  const uniformBytes = 176;
  function configure(scene) {
    if (state) {
      try { state.texture?.destroy(); } catch (_) {}
      try { state.uniform?.destroy(); } catch (_) {}
    }
    if (scene.analytic) {
      const uniform = device.createBuffer({ size: uniformBytes, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
      const bindGroup = device.createBindGroup({ layout: analyticPipeline.getBindGroupLayout(0), entries: [{ binding: 0, resource: { buffer: uniform } }] });
      state = { mode: 'analytic', uniform, bindGroup, bytes: new ArrayBuffer(uniformBytes) };
    } else {
      const { nx, ny } = scene.grid;
      const texture = device.createTexture({ size: [nx, ny, 1], format: 'r32float', usage: GPUTextureUsage.TEXTURE_BINDING | GPUTextureUsage.COPY_DST });
      const uniform = device.createBuffer({ size: 16, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
      const bindGroup = device.createBindGroup({ layout: arrayPipeline.getBindGroupLayout(0), entries: [{ binding: 0, resource: texture.createView() }, { binding: 1, resource: { buffer: uniform } }] });
      state = { mode: 'array', texture, uniform, bindGroup, nx, ny };
    }
  }
  function writeAnalytic(scene, time) {
    const bytes = state.bytes;
    const f = new Float32Array(bytes);
    const view = new DataView(bytes);
    const model = scene.analytic;
    f[0] = scene.grid.x0; f[1] = scene.grid.x1; f[2] = scene.grid.y0; f[3] = scene.grid.y1;
    f[4] = time;
    f[5] = model.wavelength;
    f[6] = model.speed;
    view.setUint32(28, model.sources.length, true);
    f[8] = scene.zMin; f[9] = scene.zMax; f[10] = model.regularization; f[11] = 0;
    for (let i = 0; i < MAX_SOURCES; i += 1) {
      const source = model.sources[i] || { x: 0, y: 0, amplitude: 0, phase: 0 };
      const offset = 12 + i * 4;
      f[offset] = source.x; f[offset + 1] = source.y; f[offset + 2] = source.amplitude; f[offset + 3] = source.phase;
    }
    device.queue.writeBuffer(state.uniform, 0, bytes);
  }
  let currentScene = null;
  function uploadScene(scene, time) {
    if (!state) throw new Error('GPU scene is not configured');
    if (state.mode === 'analytic') writeAnalytic(scene, time);
  }
  function uploadFrame(frame, zMin, zMax) {
    if (!state) throw new Error('GPU scene is not configured');
    if (state.mode === 'analytic') return;
    device.queue.writeTexture({ texture: state.texture }, frame.values, { bytesPerRow: state.nx * 4, rowsPerImage: state.ny }, [state.nx, state.ny, 1]);
    device.queue.writeBuffer(state.uniform, 0, new Float32Array([zMin, zMax, 0, 0]));
  }
  function render(rect, wantRead = false, background = '#ffffff') {
    if (!state) throw new Error('GPU scene is not configured');
    const encoder = device.createCommandEncoder();
    const texture = context.getCurrentTexture();
    const bg = hexRgb(background);
    const pass = encoder.beginRenderPass({ colorAttachments: [{ view: texture.createView(), clearValue: { ...bg, a: 1 }, loadOp: 'clear', storeOp: 'store' }] });
    pass.setViewport(rect.x, rect.y, Math.max(1, rect.w), Math.max(1, rect.h), 0, 1);
    pass.setPipeline(state.mode === 'analytic' ? analyticPipeline : arrayPipeline);
    pass.setBindGroup(0, state.bindGroup);
    pass.draw(3);
    pass.end();
    let readback = null;
    if (wantRead) {
      const width = canvas.width, height = canvas.height;
      const aligned = Math.ceil(width * 4 / 256) * 256;
      readback = { buffer: device.createBuffer({ size: aligned * height, usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ }), width, height, aligned, format };
      encoder.copyTextureToBuffer({ texture }, { buffer: readback.buffer, bytesPerRow: aligned, rowsPerImage: height }, [width, height, 1]);
    }
    device.queue.submit([encoder.finish()]);
    return readback;
  }
  async function finish(readback) {
    await device.queue.onSubmittedWorkDone();
    if (!readback) return null;
    await readback.buffer.mapAsync(GPUMapMode.READ);
    const mapped = new Uint8Array(readback.buffer.getMappedRange());
    const packed = new Uint8Array(readback.width * readback.height * 4);
    const swap = String(readback.format).startsWith('bgra');
    for (let y = 0; y < readback.height; y += 1) {
      const src = y * readback.aligned, dst = y * readback.width * 4;
      for (let x = 0; x < readback.width; x += 1) {
        const s = src + x * 4, d = dst + x * 4;
        packed[d] = mapped[s + (swap ? 2 : 0)];
        packed[d + 1] = mapped[s + 1];
        packed[d + 2] = mapped[s + (swap ? 0 : 2)];
        packed[d + 3] = mapped[s + 3];
      }
    }
    readback.buffer.unmap();
    readback.buffer.destroy();
    return packed;
  }
  return {
    kind: 'webgpu', adapterInfo: info, device, context,
    configure(scene) { currentScene = scene; configure(scene); },
    uploadScene, uploadFrame, render, finish,
    get mode() { return state?.mode || null; },
    destroy() { try { state?.texture?.destroy(); } catch (_) {}; try { state?.uniform?.destroy(); } catch (_) {}; device.destroy(); },
  };
}

function base64Bytes(bytes) {
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  return btoa(binary);
}

export async function mount(el, rawScene, opts = {}) {
  ensureStyle();
  if (!el.dataset.wlReady) {
    el.innerHTML = `<div class="mu-wavelab">
      <div class="wl-head"><strong class="wl-title"></strong><span class="wl-mode"></span></div>
      <div class="wl-params" hidden></div>
      <div class="wl-wrap"><canvas class="wl-gpu" aria-label="Animated scalar field"></canvas><canvas class="wl-overlay" role="img"></canvas><div class="wl-tip" role="status"></div></div>
      <div class="wl-controls"><button data-a="play" type="button">Pause</button><button data-a="start" type="button">Start</button><button data-a="step-back" type="button">−1</button><button data-a="step" type="button">+1</button><input data-a="time" type="range" min="0" max="1" step="0.001" aria-label="Animation time"><span class="wl-time"></span><span class="wl-status"></span></div>
    </div>`;
    el.dataset.wlReady = '1';
  }
  const root = el.querySelector('.mu-wavelab');
  let theme = detectTheme();
  root.dataset.theme = theme;
  const palette = () => THEME[theme] || THEME.light;
  const gpuCanvas = el.querySelector('.wl-gpu');
  const overlay = el.querySelector('.wl-overlay');
  const ctx2d = overlay.getContext('2d');
  const tip = el.querySelector('.wl-tip');
  const status = el.querySelector('.wl-status');
  const timeLabel = el.querySelector('.wl-time');
  const range = el.querySelector('[data-a=time]');
  const paramsEl = el.querySelector('.wl-params');
  const controlNodes = new Map();
  let scene = normalizeScene(rawScene);
  const onEvent = typeof opts.onEvent === 'function' ? opts.onEvent : () => {};
  const state = {
    time: clamp(finite(opts.time, 0), 0, scene.frames[scene.frames.length - 1].t), playing: opts.autoplay !== false,
    deviceLost: null, hover: null, frameIndex: 0, lastRenderMs: null, renderSamples: [], lastNow: 0,
    localRevision: 0, remoteSeq: 0, latestRemoteRequestId: -1, lastAppliedRequestId: -1,
    requests: new Map(), localValues: new Map(), remotePending: false, staleIgnored: 0, remoteApplied: 0,
    renderQueued: false, lastLocalInputAt: null, overlayDirty: true, lastOverlayAt: 0, lastChromeAt: 0,
    frameIntervals: [], inputToPaint: [], remoteLatency: [], longTasks: [], localUpdates: 0,
    remoteRequests: 0, domRebuilds: 0, startedAt: performance.now(),
  };
  let remoteTimer = 0;
  let colorbarCache = { key: '', canvas: null };
  const fallbackField = { canvas: document.createElement('canvas'), ctx: null, image: null, nx: 0, ny: 0 };
  try { new PerformanceObserver((list) => { for (const entry of list.getEntries()) { state.longTasks.push({ start: entry.startTime, duration: entry.duration, name: entry.name }); if (state.longTasks.length > 200) state.longTasks.shift(); } }).observe({ type: 'longtask', buffered: true }); } catch (_) { /* unsupported engine */ }
  let gpu = null;
  let mode = 'fallback';
  let fallbackReason = '';
  let destroyed = false;
  let raf = 0;
  let lastPlayTick = 0;

  let viewport = { cssW: 320, cssH: 300, w: 320, h: 300, scaleX: 1, scaleY: 1 };
  let layoutCache = { key: '', value: null };
  const plotMargins = (cssW) => cssW < 520 ? PLOT_MARGINS.narrow : (cssW < 760 ? PLOT_MARGINS.medium : PLOT_MARGINS.wide);
  // The plot aspect is fixed by the scientific domain. Give the wrapper the
  // height that fits that aspect at the current width (bounded), so a narrow
  // notebook does not get a tall empty band above and below a small square.
  const fitWrapHeight = (cssW) => {
    const parent = gpuCanvas.parentElement;
    const margins = plotMargins(cssW);
    const availW = Math.max(1, cssW - margins.left - margins.right);
    const dx = Math.max(1e-12, scene.grid.x1 - scene.grid.x0);
    const dy = Math.max(1e-12, scene.grid.y1 - scene.grid.y0);
    const desired = availW * (dy / dx) + margins.top + margins.bottom;
    const viewportCap = (window.innerHeight || 900) * (cssW < 640 ? 0.46 : 0.62);
    const height = Math.round(clamp(desired, 300, Math.max(300, Math.min(640, viewportCap))));
    if (Math.abs((parent.getBoundingClientRect().height || 0) - height) > 1) parent.style.height = `${height}px`;
  };
  const size = () => {
    const rect = gpuCanvas.parentElement.getBoundingClientRect();
    const cssW = Math.max(1, rect.width);
    fitWrapHeight(cssW);
    const fitted = gpuCanvas.parentElement.getBoundingClientRect();
    const cssH = Math.max(1, fitted.height);
    const dpr = clamp(window.devicePixelRatio || 1, 1, MAX_DPR);
    let w = Math.round(cssW * dpr), h = Math.round(cssH * dpr);
    if (w > MAX_FRAMEBUFFER_DIM || h > MAX_FRAMEBUFFER_DIM) {
      const scale = Math.min(MAX_FRAMEBUFFER_DIM / w, MAX_FRAMEBUFFER_DIM / h);
      w = Math.max(1, Math.floor(w * scale)); h = Math.max(1, Math.floor(h * scale));
    }
    gpuCanvas.width = w; gpuCanvas.height = h; gpuCanvas.style.width = '100%'; gpuCanvas.style.height = '100%';
    overlay.width = w; overlay.height = h; overlay.style.width = '100%'; overlay.style.height = '100%';
    viewport = { cssW, cssH, w, h, scaleX: w / cssW, scaleY: h / cssH };
    layoutCache.key = '';
    return viewport;
  };
  const layout = () => {
    const domain = scene.grid;
    const key = `${viewport.cssW}|${viewport.cssH}|${viewport.w}|${viewport.h}|${domain.x0}|${domain.x1}|${domain.y0}|${domain.y1}`;
    if (layoutCache.key === key) return layoutCache.value;
    const margins = plotMargins(viewport.cssW);
    const availW = Math.max(1, viewport.cssW - margins.left - margins.right);
    const availH = Math.max(1, viewport.cssH - margins.top - margins.bottom);
    const dx = Math.max(1e-12, domain.x1 - domain.x0);
    const dy = Math.max(1e-12, domain.y1 - domain.y0);
    const aspect = dx / dy;
    let plotW, plotH;
    if (availW / availH > aspect) { plotH = availH; plotW = plotH * aspect; }
    else { plotW = availW; plotH = plotW / aspect; }
    const plotCss = {
      x: margins.left + (availW - plotW) / 2,
      y: margins.top + (availH - plotH) / 2,
      w: plotW, h: plotH,
    };
    const plot = {
      x: Math.round(plotCss.x * viewport.scaleX),
      y: Math.round(plotCss.y * viewport.scaleY),
      w: Math.max(1, Math.round(plotCss.w * viewport.scaleX)),
      h: Math.max(1, Math.round(plotCss.h * viewport.scaleY)),
    };
    const ppuX = plot.w / dx, ppuY = plot.h / dy;
    const value = {
      cssW: viewport.cssW, cssH: viewport.cssH,
      framebuffer: { w: viewport.w, h: viewport.h },
      scaleX: viewport.scaleX, scaleY: viewport.scaleY,
      margins, plot, plotCss,
      pixelsPerUnit: { x: ppuX, y: ppuY },
      equalUnitsPerPixel: Math.abs(ppuX - ppuY) <= Math.max(1e-6, 0.005 * Math.max(ppuX, ppuY)),
      domainAspect: aspect,
    };
    layoutCache = { key, value };
    return value;
  };
  const plotRect = () => layout().plot;
  const frameAt = (time) => {
    let best = scene.frames[0], bestD = Infinity;
    for (const frame of scene.frames) {
      const d = Math.abs(frame.t - time);
      if (d < bestD) { bestD = d; best = frame; }
    }
    return best;
  };
  const emit = (kind, extra = {}) => onEvent({ schema: 'soil.wavelab.animation.event.v1', kind, time: state.time, frame: state.frameIndex, ...extra, ts: Date.now() });
  const recordLocalPaint = (startedAt, parameter, value) => {
    requestAnimationFrame(() => requestAnimationFrame(() => {
      const sample = { ms: performance.now() - startedAt, parameter, value, t: performance.now() };
      state.inputToPaint.push(sample);
      if (state.inputToPaint.length > 240) state.inputToPaint.shift();
    }));
  };

  // The analytic field is already a fixed WGSL evaluator. Parameter changes that
  // map directly to its compact model can therefore be shown locally, on the
  // next frame, without a kernel roundtrip. The kernel remains the authority for
  // the committed value and its provenance; a release/debounce sends one request.
  const applyControlLocal = (control, value) => {
    if (!scene.analytic) return false;
    const id = String(control.id || '').toLowerCase();
    const model = scene.analytic;
    if (id.includes('wavelength')) {
      if (!(value > 0)) return false;
      model.wavelength = value;
      model.wavenumber = 2 * Math.PI / value;
      model.angularFrequency = 2 * Math.PI * model.speed / value;
    } else if (id.includes('separation')) {
      if (!(value >= 0) || model.sources.length < 2) return false;
      model.sources[0].x = -value / 2;
      if (model.sources.length > 1) model.sources[1].x = value / 2;
    } else if (id.includes('speed')) {
      if (!(value >= 0)) return false;
      model.speed = value;
      model.angularFrequency = 2 * Math.PI * model.speed / model.wavelength;
    } else {
      return false;
    }
    control.value = value;
    control._localValue = value;
    scene.controls = scene.controls.map((item) => String(item.id) === String(control.id) ? { ...item, value } : item);
    scene.localRevision = (scene.localRevision || 0) + 1;
    state.localRevision = scene.localRevision;
    state.localValues.set(String(control.id), { value, revision: scene.localRevision });
    scene.localPreview = true;
    state.overlayDirty = true;
    return true;
  };

  const scheduleLocalRender = () => {
    if (destroyed || state.renderQueued) return;
    state.renderQueued = true;
    requestAnimationFrame(() => {
      state.renderQueued = false;
      renderFrame({ forceOverlay: true }).catch(fallback);
    });
  };

  const commitRemote = (control, value) => {
    if (!control || value == null || destroyed) return;
    if (control._lastCommitted === value) return;
    control._lastCommitted = value;
    const requestId = ++state.remoteSeq;
    state.remoteRequests += 1;
    state.latestRemoteRequestId = requestId;
    state.remotePending = true;
    state.requests.set(requestId, {
      localRevision: scene.localRevision,
      parameter: String(control.id),
      value,
      sentAt: performance.now(),
    });
    if (state.requests.size > 32) {
      const oldest = state.requests.keys().next().value;
      state.requests.delete(oldest);
    }
    emit('parameter', {
      parameter: String(control.id), value, previous: control.value,
      phase: 'commit', request_id: requestId, sent_at: performance.now(),
    });
    if (status) {
      status.textContent = `${mode === 'webgpu' ? 'WebGPU' : 'Canvas2D fallback'} · local · recomputing…`;
      status.classList.toggle('wl-fallback', mode !== 'webgpu');
    }
  };

  const syncControls = (controls) => {
    const wanted = Array.isArray(controls) ? controls.filter((c) => c && c.id) : [];
    paramsEl.hidden = wanted.length === 0;
    const ids = new Set(wanted.map((c) => String(c.id)));
    for (const [id, node] of controlNodes) {
      if (!ids.has(id)) { node.remove(); controlNodes.delete(id); }
    }
    wanted.forEach((control, index) => {
      const id = String(control.id);
      let node = controlNodes.get(id);
      if (!node) {
        node = document.createElement('div'); node.className = 'wl-control'; node.dataset.param = id;
        const label = document.createElement('label');
        const name = document.createElement('span'); name.className = 'wl-control-name';
        const output = document.createElement('output');
        label.append(name, output);
        const input = document.createElement('input');
        input.type = control.kind === 'text' ? 'text' : control.kind === 'number' ? 'number' : 'range';
        const readValue = (active) => active.kind === 'text' ? String(input.value) : Number(input.value);
        const markLocal = (active, value) => {
          if (!(active.kind === 'text') && !Number.isFinite(value)) return false;
          if (active._last === value) return true;
          active._last = value;
          output.textContent = String(value) + (active.unit ? ' ' + active.unit : '');
          const startedAt = performance.now();
          state.lastLocalInputAt = startedAt;
          const local = applyControlLocal(active, value);
          if (local) {
            state.localUpdates += 1;
            scheduleLocalRender();
            recordLocalPaint(startedAt, id, value);
          }
          emit('parameter', {
            parameter: id, value, previous: active.value,
            phase: 'input', local, request_id: null,
          });
          return local;
        };
        input.addEventListener('pointerdown', () => { node._wlDragging = true; }, { passive: true });
        input.addEventListener('pointerup', () => { node._wlDragging = false; }, { passive: true });
        input.addEventListener('pointercancel', () => { node._wlDragging = false; }, { passive: true });
        input.addEventListener('input', () => {
          const active = node._wlControl || control;
          const value = readValue(active);
          if (!markLocal(active, value)) return;
          clearTimeout(remoteTimer);
          // A pointer drag commits once on release/change. The idle debounce is
          // only for keyboard/number editing, so a slow sustained drag cannot
          // enqueue one Loam request per tick.
          if (!node._wlDragging) remoteTimer = window.setTimeout(() => commitRemote(active, value), 300);
        }, { passive: true });
        input.addEventListener('change', () => {
          const active = node._wlControl || control;
          const value = readValue(active);
          node._wlDragging = false;
          if (!markLocal(active, value)) return;
          clearTimeout(remoteTimer);
          commitRemote(active, value);
        }, { passive: true });
        node.append(label, input); node._wlInput = input; node._wlName = name; node._wlOutput = output;
        controlNodes.set(id, node);
      }
      const input = node._wlInput;
      node._wlControl = control;
      node._wlName.textContent = control.label || id;
      const local = state.localValues.get(id);
      const shown = local ? local.value : control.value;
      node._wlOutput.textContent = String(shown ?? '') + (control.unit ? ' ' + control.unit : '');
      input.setAttribute('aria-label', control.label || id);
      input.setAttribute('min', control.min ?? '');
      input.setAttribute('max', control.max ?? '');
      input.setAttribute('step', control.step ?? (control.kind === 'number' ? 'any' : '1'));
      if (document.activeElement !== input && local == null) input.value = String(control.value ?? '');
      control._last = shown;
      if (control.kind === 'text' && document.activeElement === input) input.value = String(control.value ?? '');
      const at = paramsEl.children[index] || null;
      if (node.parentElement !== paramsEl) paramsEl.insertBefore(node, at);
      else if (node !== at) paramsEl.insertBefore(node, at);
    });
  };

  const updateChrome = () => {
    const frame = scene.frames[state.frameIndex];
    const duration = Math.max(1e-9, scene.frames[scene.frames.length - 1].t);
    range.max = String(duration); range.value = String(clamp(state.time, 0, duration));
    timeLabel.textContent = `${state.time.toFixed(3)} / ${duration.toFixed(3)} ${scene.units.t || 's'} · frame ${state.frameIndex + 1}/${scene.frames.length}`;
    const adapter = gpu?.adapterInfo || {};
    const adapterText = adapter.vendor || adapter.architecture ? ` · ${adapter.vendor || ''} ${adapter.architecture || ''}`.trimEnd() : '';
    const pending = state.remotePending ? ' · recomputing…' : (scene.localPreview ? ' · local' : '');
    status.textContent = `${mode === 'webgpu' ? 'WebGPU' : 'Canvas2D fallback'}${adapterText} · ${scene.analytic ? 'analytic WGSL' : scene.grid.nx + '×' + scene.grid.ny} · ${state.lastRenderMs == null ? '—' : state.lastRenderMs.toFixed(2) + ' ms'}${pending}`;
    status.classList.toggle('wl-fallback', mode !== 'webgpu');
    el.querySelector('[data-a=play]').textContent = state.playing ? 'Pause' : 'Play';
    el.querySelector('.wl-mode').innerHTML = `<b>${esc(scene.provider)}</b> · ${esc(scene.fieldSchema)} · z ${fmt(scene.zMin)}…${fmt(scene.zMax)}`;
    el.querySelector('.wl-title').textContent = scene.title;
    range.setAttribute('aria-valuetext', `${state.time.toFixed(3)} seconds, frame ${state.frameIndex + 1} of ${scene.frames.length}`);
    if (state.deviceLost) status.textContent = `WebGPU device lost (${state.deviceLost.reason}); Canvas2D fallback`;
    updateHoverReadout();
  };

  const drawOverlay = () => {
    const dims = { w: overlay.width, h: overlay.height };
    ctx2d.setTransform(1, 0, 0, 1, 0, 0);
    ctx2d.clearRect(0, 0, dims.w, dims.h);
    const lay = layout();
    const { scaleX, scaleY, plot: rect } = lay;
    const pal = palette();
    const frame = scene.frames[state.frameIndex];
    if (mode !== 'webgpu') {
      // Canvas2D fallback paints the same bounded field through one tiny
      // ImageData buffer and one scaled drawImage. Per-cell fillStyle/fillRect
      // at this size is hundreds of thousands of style changes per second and
      // was the fallback's long-task source.
      const nx = scene.analytic ? Math.min(scene.grid.nx, 128) : scene.grid.nx;
      const ny = scene.analytic ? Math.min(scene.grid.ny, 128) : scene.grid.ny;
      if (fallbackField.nx !== nx || fallbackField.ny !== ny || !fallbackField.image) {
        fallbackField.canvas.width = nx; fallbackField.canvas.height = ny;
        fallbackField.ctx = fallbackField.canvas.getContext('2d', { alpha: false });
        fallbackField.image = fallbackField.ctx.createImageData(nx, ny);
        fallbackField.nx = nx; fallbackField.ny = ny;
      }
      const data = fallbackField.image.data;
      const span = scene.zMax - scene.zMin || 1;
      for (let j = 0; j < ny; j += 1) for (let i = 0; i < nx; i += 1) {
        const x = scene.grid.x0 + (i + 0.5) / nx * (scene.grid.x1 - scene.grid.x0);
        const y = scene.grid.y1 - (j + 0.5) / ny * (scene.grid.y1 - scene.grid.y0);
        const value = scene.analytic ? analyticValue(scene, x, y, state.time) : frame.values[j * nx + i];
        const [r, g, b] = dataColorRGB(Number.isFinite(value) ? (value - scene.zMin) / span : 0);
        const offset = (j * nx + i) * 4;
        data[offset] = r; data[offset + 1] = g; data[offset + 2] = b; data[offset + 3] = 255;
      }
      fallbackField.ctx.putImageData(fallbackField.image, 0, 0);
      ctx2d.imageSmoothingEnabled = true;
      ctx2d.drawImage(fallbackField.canvas, rect.x, rect.y, rect.w, rect.h);
    }
    ctx2d.save();
    ctx2d.strokeStyle = pal.axis; ctx2d.fillStyle = pal.muted;
    ctx2d.lineWidth = Math.max(1, scaleX); ctx2d.font = `${Math.max(9, Math.round(10 * scaleY))}px ui-sans-serif,system-ui`;
    ctx2d.strokeRect(rect.x, rect.y, rect.w, rect.h);
    for (const tick of niceTicks(scene.grid.x0, scene.grid.x1, 6)) {
      const x = rect.x + (tick - scene.grid.x0) / (scene.grid.x1 - scene.grid.x0) * rect.w;
      ctx2d.strokeStyle = pal.grid; ctx2d.beginPath(); ctx2d.moveTo(x, rect.y); ctx2d.lineTo(x, rect.y + rect.h); ctx2d.stroke();
      ctx2d.fillStyle = pal.muted; ctx2d.textAlign = 'center'; ctx2d.fillText(fmt(tick), x, rect.y + rect.h + 12 * scaleY);
    }
    for (const tick of niceTicks(scene.grid.y0, scene.grid.y1, 6)) {
      const y = rect.y + (1 - (tick - scene.grid.y0) / (scene.grid.y1 - scene.grid.y0)) * rect.h;
      ctx2d.strokeStyle = pal.grid; ctx2d.beginPath(); ctx2d.moveTo(rect.x, y); ctx2d.lineTo(rect.x + rect.w, y); ctx2d.stroke();
      ctx2d.fillStyle = pal.muted; ctx2d.textAlign = 'right'; ctx2d.fillText(fmt(tick), rect.x - 5 * scaleX, y + 4 * scaleY);
    }
    ctx2d.fillStyle = pal.axis; ctx2d.textAlign = 'center';
    ctx2d.fillText(`x (${scene.units.x || 'axis'})`, rect.x + rect.w / 2, dims.h - 8 * scaleY);
    ctx2d.save(); ctx2d.translate(10 * scaleX, rect.y + rect.h / 2); ctx2d.rotate(-Math.PI / 2);
    ctx2d.fillText(`y (${scene.units.y || 'axis'})`, 0, 0); ctx2d.restore();
    // Compact colorbar in the reserved right margin, adjacent to the plot.
    const barX = rect.x + rect.w + 6 * scaleX, barY = rect.y;
    const barW = Math.max(8, 10 * scaleX), barH = Math.min(rect.h, 150 * scaleY);
    const steps = 48;
    for (let k = 0; k < steps; k += 1) {
      ctx2d.fillStyle = dataColor(1 - k / (steps - 1));
      ctx2d.fillRect(barX, barY + k * barH / steps, barW, Math.ceil(barH / steps) + 1);
    }
    ctx2d.strokeStyle = pal.axis; ctx2d.strokeRect(barX, barY, barW, barH);
    ctx2d.fillStyle = pal.muted; ctx2d.textAlign = 'left'; ctx2d.font = `${Math.max(9, Math.round(9.5 * scaleY))}px ui-monospace,monospace`;
    ctx2d.fillText(fmt(scene.zMax), barX + barW + 3 * scaleX, barY + 7 * scaleY);
    ctx2d.fillText(fmt(scene.zMin), barX + barW + 3 * scaleX, barY + barH);
    if (scene.displayClipped) {
      ctx2d.fillStyle = pal.warn;
      ctx2d.fillText('clipped', barX, barY + barH + 12 * scaleY);
    }
    if (state.hover) {
      const hx = rect.x + (state.hover.x - scene.grid.x0) / (scene.grid.x1 - scene.grid.x0) * rect.w;
      const hy = rect.y + (1 - (state.hover.y - scene.grid.y0) / (scene.grid.y1 - scene.grid.y0)) * rect.h;
      const cw = rect.w / scene.grid.nx, ch = rect.h / scene.grid.ny;
      ctx2d.strokeStyle = pal.text; ctx2d.lineWidth = Math.max(1.5, 2 * scaleX);
      ctx2d.strokeRect(hx - cw / 2, hy - ch / 2, cw, ch);
      ctx2d.fillStyle = pal.text; ctx2d.beginPath(); ctx2d.arc(hx, hy, 3 * scaleX, 0, Math.PI * 2); ctx2d.fill();
    }
    ctx2d.restore();
  };

  const updateHoverReadout = () => {
    if (!state.hover) { tip.style.display = 'none'; return; }
    const frame = scene.frames[state.frameIndex];
    const idx = state.hover.j * scene.grid.nx + state.hover.i;
    const value = scene.analytic ? analyticValue(scene, state.hover.x, state.hover.y, state.time) : frame.values[idx];
    tip.style.display = 'block';
    tip.style.left = `${state.hover.cssX + 12}px`;
    tip.style.top = `${state.hover.cssY + 12}px`;
    tip.textContent = `i=${state.hover.i} j=${state.hover.j}\nx=${fmt(state.hover.x)} ${scene.units.x || ''} y=${fmt(state.hover.y)} ${scene.units.y || ''}\nz=${Number.isFinite(value) ? fmt(value) : 'missing'} ${scene.units.z || ''}\nt=${state.time.toFixed(3)} ${scene.units.t || 's'}`;
  };

  const pointerToCell = (clientX, clientY) => {
    const box = gpuCanvas.getBoundingClientRect();
    const p = layout().plotCss;
    const xCss = clientX - box.left, yCss = clientY - box.top;
    if (xCss < p.x || xCss > p.x + p.w || yCss < p.y || yCss > p.y + p.h) return null;
    const u = (xCss - p.x) / p.w, v = (yCss - p.y) / p.h;
    const x = scene.grid.x0 + u * (scene.grid.x1 - scene.grid.x0);
    const y = scene.grid.y1 - v * (scene.grid.y1 - scene.grid.y0);
    const i = clamp(Math.floor(u * scene.grid.nx), 0, scene.grid.nx - 1);
    const j = clamp(Math.floor(v * scene.grid.ny), 0, scene.grid.ny - 1);
    return { i, j, x, y, cssX: xCss, cssY: yCss, plot_css: p };
  };

  const renderFrame = async (options = {}) => {
    if (destroyed) throw new Error('animation is destroyed');
    const frame = frameAt(state.time);
    state.frameIndex = frame.index;
    const start = performance.now();
    const wantRead = !!options.readPixels;
    let readback = null;
    if (mode === 'webgpu' && gpu) {
      if (scene.analytic) gpu.uploadScene(scene, state.time);
      else gpu.uploadFrame(frame, scene.zMin, scene.zMax);
      readback = gpu.render(plotRect(), wantRead, palette().background);
    }
    const now = performance.now();
    if (mode !== 'webgpu' || options.forceOverlay || state.overlayDirty || now - state.lastOverlayAt > 120) {
      drawOverlay(); state.lastOverlayAt = now; state.overlayDirty = false;
    }
    // Only a readback waits for GPU completion. Normal animation frames submit
    // and return; awaiting onSubmittedWorkDone on every frame serialises the
    // main thread behind the GPU and is a direct cause of visible stutter.
    let pixels = null;
    if (wantRead && gpu && readback) pixels = await gpu.finish(readback);
    state.lastRenderMs = performance.now() - start;
    state.renderSamples.push(state.lastRenderMs);
    if (state.renderSamples.length > 240) state.renderSamples.shift();
    if (options.forceChrome || now - state.lastChromeAt > 80) { updateChrome(); state.lastChromeAt = now; }
    return { frame: frame.index, time: state.time, ms: state.lastRenderMs, mode, pixels };
  };

  const setTime = async (time, options = {}) => {
    const duration = Math.max(1e-9, scene.frames[scene.frames.length - 1].t);
    let t = finite(time, 0);
    if (scene.playback.loop) { t = ((t % duration) + duration) % duration; } else { t = clamp(t, 0, duration); }
    state.time = t;
    state.playing = false;
    cancelAnimationFrame(raf);
    const result = await renderFrame(options);
    emit('seek', { frame: state.frameIndex });
    return result;
  };
  const play = () => { state.playing = true; lastPlayTick = performance.now(); emit('play', {}); updateChrome(); schedule(); };
  const pause = () => { state.playing = false; cancelAnimationFrame(raf); emit('pause', {}); updateChrome(); };
  const schedule = () => {
    cancelAnimationFrame(raf);
    if (destroyed || !state.playing) return;
    raf = requestAnimationFrame(async (now) => {
      if (destroyed || !state.playing) return;
      const dt = Math.max(0, now - (lastPlayTick || now));
      lastPlayTick = now;
      state.frameIntervals.push(dt);
      if (state.frameIntervals.length > 240) state.frameIntervals.shift();
      const duration = Math.max(1e-9, scene.frames[scene.frames.length - 1].t);
      let next = state.time + dt / 1000;
      if (next > duration) next = scene.playback.loop ? (next % duration) : duration;
      if (next >= duration && !scene.playback.loop) { state.playing = false; next = duration; }
      state.time = next;
      try { await renderFrame(); } catch (error) { fallback(error); }
      if (state.playing) schedule();
    });
  };
  const fallback = (error) => {
    if (destroyed) return;
    fallbackReason = error?.message ? String(error.message) : String(error || 'WebGPU unavailable');
    state.deviceLost = state.deviceLost || { reason: 'error', message: fallbackReason };
    if (gpu) { try { gpu.destroy(); } catch (_) {} gpu = null; }
    mode = 'fallback';
    drawOverlay(); updateChrome(); emit('fallback', { reason: fallbackReason });
  };

  // Size before the device is created so the swapchain starts at the real size.
  size();
  try {
    gpu = await createWebGpu(gpuCanvas, (lost) => { state.deviceLost = lost; fallback(new Error(`device lost: ${lost.reason || 'unknown'}`)); });
    gpu.configure(scene);
    mode = 'webgpu';
  } catch (error) {
    fallbackReason = error?.message ? String(error.message) : String(error);
    state.deviceLost = { reason: 'unavailable', message: fallbackReason };
    mode = 'fallback';
  }

  const resize = () => { size(); if (gpu) gpu.configure(scene); renderFrame().catch(fallback); };
  const ro = new ResizeObserver(resize);
  ro.observe(gpuCanvas.parentElement);
  // Follow the actual notebook/browser theme, not an assumed white surface.
  const themeMedia = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  const themeChanged = () => {
    const next = detectTheme();
    if (next === theme) return;
    theme = next; root.dataset.theme = theme; state.overlayDirty = true;
    if (!destroyed) renderFrame({ forceOverlay: true, forceChrome: true }).catch(fallback);
  };
  try { themeMedia?.addEventListener?.('change', themeChanged); } catch (_) { /* older engine */ }
  const themeObserver = new MutationObserver(themeChanged);
  for (const node of [document.documentElement, document.body]) {
    if (node) themeObserver.observe(node, { attributes: true, attributeFilter: ['class', 'data-jp-theme-light', 'data-theme'] });
  }
  let hoverFrame = 0;
  const queueHoverPaint = () => {
    if (hoverFrame) return;
    hoverFrame = requestAnimationFrame(() => {
      hoverFrame = 0; drawOverlay(); updateHoverReadout(); state.lastOverlayAt = performance.now(); state.overlayDirty = false;
    });
  };
  gpuCanvas.addEventListener('pointermove', (event) => {
    const hover = pointerToCell(event.clientX, event.clientY);
    state.hover = hover; state.overlayDirty = true; queueHoverPaint();
    if (hover) emit('hover', hover);
  });
  gpuCanvas.addEventListener('pointerleave', () => { state.hover = null; tip.style.display = 'none'; state.overlayDirty = true; queueHoverPaint(); });
  range.addEventListener('input', () => { setTime(Number(range.value)).catch(fallback); });
  el.querySelector('[data-a=play]').onclick = () => { if (state.playing) pause(); else play(); };
  el.querySelector('[data-a=start]').onclick = () => { setTime(0).catch(fallback); };
  const step = (delta) => {
    const sorted = scene.frames.map((f) => f.t).sort((a, b) => a - b);
    const current = state.frameIndex;
    const next = clamp(current + delta, 0, scene.frames.length - 1);
    setTime(sorted[next]).catch(fallback);
  };
  el.querySelector('[data-a=step-back]').onclick = () => step(-1);
  el.querySelector('[data-a=step]').onclick = () => step(1);

  const validateProbe = () => {
    const probe = scene.analytic?.probe;
    if (!probe || !Array.isArray(probe.values)) return null;
    const nx = Math.max(1, Math.floor(finite(probe.nx, 1)));
    const ny = Math.max(1, Math.floor(finite(probe.ny, 1)));
    if (probe.values.length !== nx * ny) return { ok: false, error: 'probe length mismatch' };
    let maxError = 0;
    for (let j = 0; j < ny; j += 1) for (let i = 0; i < nx; i += 1) {
      const x = finite(probe.x0, scene.grid.x0) + (nx <= 1 ? 0 : i / (nx - 1)) * (finite(probe.x1, scene.grid.x1) - finite(probe.x0, scene.grid.x0));
      const y = finite(probe.y0, scene.grid.y0) + (ny <= 1 ? 0 : j / (ny - 1)) * (finite(probe.y1, scene.grid.y1) - finite(probe.y0, scene.grid.y0));
      const expected = Number(probe.values[j * nx + i]);
      const actual = analyticValue(scene, x, y, finite(probe.t, state.time));
      if (Number.isFinite(expected) && Number.isFinite(actual)) maxError = Math.max(maxError, Math.abs(expected - actual));
    }
    return { ok: maxError <= 1e-6, max_abs_error: maxError, count: nx * ny, t: finite(probe.t, state.time) };
  };

  const readbackQualification = async () => {
    const result = await renderFrame({ readPixels: true });
    const pixels = result.pixels;
    if (!pixels) return { ok: false, error: 'no WebGPU readback' };
    const dims = { width: gpuCanvas.width, height: gpuCanvas.height };
    const rect = plotRect();
    const frame = frameAt(state.time);
    const samples = [];
    let maxDelta = 0, sumDelta = 0;
    const nx = 7, ny = 7;
    for (let j = 0; j < ny; j += 1) for (let i = 0; i < nx; i += 1) {
      const px = clamp(Math.round(rect.x + (i + 0.5) / nx * rect.w), 0, dims.width - 1);
      const py = clamp(Math.round(rect.y + (j + 0.5) / ny * rect.h), 0, dims.height - 1);
      const u = (px - rect.x) / Math.max(1, rect.w);
      const v = (py - rect.y) / Math.max(1, rect.h);
      const x = scene.grid.x0 + u * (scene.grid.x1 - scene.grid.x0);
      const y = scene.grid.y1 - v * (scene.grid.y1 - scene.grid.y0);
      let value;
      if (scene.analytic) value = analyticValue(scene, x, y, state.time);
      else {
        const ix = clamp(Math.floor(u * scene.grid.nx), 0, scene.grid.nx - 1);
        const iy = clamp(Math.floor(v * scene.grid.ny), 0, scene.grid.ny - 1);
        value = frame.values[iy * scene.grid.nx + ix];
      }
      const t = clamp((value - scene.zMin) / (scene.zMax - scene.zMin || 1), 0, 1);
      const expected = dataColor(t).match(/\d+/g).map(Number);
      const offset = (py * dims.width + px) * 4;
      const actual = [pixels[offset], pixels[offset + 1], pixels[offset + 2]];
      const delta = Math.max(...expected.map((c, k) => Math.abs(c - actual[k])));
      maxDelta = Math.max(maxDelta, delta); sumDelta += delta;
      if (samples.length < 12) samples.push({ px, py, x, y, value, expected, actual, max_channel_delta: delta });
    }
    return {
      schema: 'soil.wavelab.readback_qualification.v1',
      ok: maxDelta <= 8,
      mode, framebuffer: dims, plot: rect, time: state.time,
      sample_count: nx * ny, max_channel_delta: maxDelta, mean_channel_delta: sumDelta / (nx * ny),
      probe_validation: validateProbe(), samples,
    };
  };

  const applyRemoteScene = async (nextScene, options = {}) => {
    const normalized = normalizeScene(nextScene);
    const requestId = Number.isFinite(Number(options.requestId ?? normalized.reactiveRequestId))
      ? Number(options.requestId ?? normalized.reactiveRequestId) : -1;
    if (requestId >= 0 && requestId < state.latestRemoteRequestId) {
      state.staleIgnored += 1;
      emit('stale-scene-ignored', { request_id: requestId, latest_request_id: state.latestRemoteRequestId });
      return false;
    }
    if (requestId >= 0 && requestId <= state.lastAppliedRequestId) {
      state.staleIgnored += 1;
      return false;
    }
    const request = state.requests.get(requestId);
    const localAdvanced = request ? state.localRevision > request.localRevision : false;
    const previous = scene;
    const preservedTime = state.time;
    const wasPlaying = state.playing;
    scene = normalized;
    // If the user moved a control while this authoritative response was in
    // flight, keep the newer local analytic value visible until its own commit
    // arrives. The response still supplies the authoritative provenance.
    if (localAdvanced) {
      for (const [id, local] of state.localValues) {
        if (local.revision <= (request?.localRevision ?? -1)) continue;
        const control = scene.controls.find((item) => String(item.id) === id);
        if (control) applyControlLocal(control, local.value);
      }
    }
    if (!(scene.playback.loop)) {
      const end = scene.frames[scene.frames.length - 1].t;
      state.time = clamp(preservedTime, 0, end);
    } else {
      const end = Math.max(1e-9, scene.frames[scene.frames.length - 1].t);
      state.time = ((preservedTime % end) + end) % end;
    }
    state.playing = wasPlaying;
    const domainChanged = previous.grid.x0 !== scene.grid.x0 || previous.grid.x1 !== scene.grid.x1
      || previous.grid.y0 !== scene.grid.y0 || previous.grid.y1 !== scene.grid.y1;
    if (domainChanged) size();
    if (gpu) {
      const sameAnalytic = previous.analytic && scene.analytic;
      const sameArray = !previous.analytic && !scene.analytic && previous.grid.nx === scene.grid.nx && previous.grid.ny === scene.grid.ny;
      if (domainChanged || (!sameAnalytic && !sameArray)) gpu.configure(scene);
    }
    syncControls(scene.controls);
    state.overlayDirty = true;
    await renderFrame({ forceOverlay: true, forceChrome: true });
    if (requestId >= 0) state.lastAppliedRequestId = requestId;
    if (request) state.remoteLatency.push(performance.now() - request.sentAt);
    if (state.remoteLatency.length > 120) state.remoteLatency.shift();
    state.remotePending = false;
    state.remoteApplied += 1;
    emit('remote-scene-applied', { request_id: requestId, local_advanced: localAdvanced });
    return true;
  };

  const api = {
    get scene() { return scene; }, state, canvas: gpuCanvas, overlay,
    get mode() { return mode; },
    get fallbackReason() { return fallbackReason; },
    get adapterInfo() { return gpu?.adapterInfo || null; },
    renderFrame, setTime, play, pause, replaceScene: applyRemoteScene, applyRemoteScene,
    pickAt(clientX, clientY) { return pointerToCell(clientX, clientY); },
    layout() { return layout(); },
    get theme() { return theme; },
    analyticValue(x, y, time = state.time) { return analyticValue(scene, x, y, time); },
    validateProbe,
    readbackQualification,
    async readPixels() { return (await renderFrame({ readPixels: true })).pixels; },
    readPixelsBase64() { return api.readPixels().then((pixels) => pixels ? base64Bytes(pixels) : null); },
    evidence() {
      const samples = state.renderSamples.slice(-60).sort((a, b) => a - b);
      const p50 = samples.length ? samples[Math.floor(samples.length / 2)] : null;
      const p95 = samples.length ? samples[Math.min(samples.length - 1, Math.floor(samples.length * 0.95))] : null;
      return {
        schema: 'soil.wavelab.gpu_evidence.v1', mode, backend: mode === 'webgpu' ? 'WebGPU' : 'Canvas2D',
        adapter: gpu?.adapterInfo || null, fallbackReason: mode === 'webgpu' ? null : fallbackReason,
        deviceLost: state.deviceLost, theme,
        highDpi: (() => {
          const lay = layout();
          return {
            cssWidth: lay.cssW, cssHeight: lay.cssH,
            framebufferWidth: lay.framebuffer.w, framebufferHeight: lay.framebuffer.h,
            framebufferBytes: lay.framebuffer.w * lay.framebuffer.h * 4,
            plotFramebuffer: lay.plot, plotCss: lay.plotCss, margins: lay.margins,
            pixelsPerUnit: lay.pixelsPerUnit, equalUnitsPerPixel: lay.equalUnitsPerPixel,
            domainAspect: lay.domainAspect, devicePixelRatio: window.devicePixelRatio || 1,
            cap: MAX_FRAMEBUFFER_DIM,
          };
        })(),
        scene: { grid: scene.grid, frames: scene.frames.length, duration_s: scene.frames[scene.frames.length - 1].t, fps: scene.playback.fps, z_min: scene.zMin, z_max: scene.zMax, actual_z_min: scene.actualZMin, actual_z_max: scene.actualZMax, display_clipped: scene.displayClipped, analytic: !!scene.analytic, evaluation: scene.analytic ? 'wgsl-fragment' : 'texture-array', model_kind: scene.analytic?.kind || null, sources: scene.analytic?.sources?.length || 0, fallback_grid: scene.analytic ? [Math.min(scene.grid.nx, 128), Math.min(scene.grid.ny, 128)] : [scene.grid.nx, scene.grid.ny] },
        timing_ms: { p50, p95, samples: samples.length },
        interaction: (() => {
          const quant=(values,q)=>{ if(!values.length) return null; const sorted=[...values].sort((a,b)=>a-b); return sorted[Math.min(sorted.length-1,Math.floor(sorted.length*q))]; };
          const local=state.inputToPaint.map((item)=>item.ms), frames=state.frameIntervals.filter((ms)=>ms>0&&ms<1000), remote=state.remoteLatency, longs=state.longTasks.map((item)=>item.duration);
          return {
            local_input_to_paint_ms: { n: local.length, p50: quant(local,.5), p95: quant(local,.95), p99: quant(local,.99), max: local.length?Math.max(...local):null },
            frame_intervals_ms: { n: frames.length, p50: quant(frames,.5), p95: quant(frames,.95), p99: quant(frames,.99), max: frames.length?Math.max(...frames):null },
            remote_latency_ms: { n: remote.length, p50: quant(remote,.5), p95: quant(remote,.95), p99: quant(remote,.99), max: remote.length?Math.max(...remote):null },
            long_tasks: { n: longs.length, total_ms: longs.reduce((a,b)=>a+b,0), p95: quant(longs,.95), max: longs.length?Math.max(...longs):null },
            local_updates: state.localUpdates, remote_requests: state.remoteRequests, remote_applied: state.remoteApplied,
            stale_ignored: state.staleIgnored, remote_pending: state.remotePending, local_revision: state.localRevision,
          };
        })(),
        probe_validation: validateProbe(),
        analytic_model: scene.analytic ? { kind: scene.analytic.kind, evaluation: scene.analytic.evaluation, sources: scene.analytic.sources.length, wavelength_m: scene.analytic.wavelength, speed_m_s: scene.analytic.speed, wavenumber_rad_m: scene.analytic.wavenumber, angular_frequency_rad_s: scene.analytic.angularFrequency, regularization_m: scene.analytic.regularization } : null,
      };
    },
    destroy() {
      destroyed = true; cancelAnimationFrame(raf); ro.disconnect();
      try { themeObserver.disconnect(); } catch (_) {}
      try { themeMedia?.removeEventListener?.('change', themeChanged); } catch (_) {}
      try { gpu?.destroy(); } catch (_) {} gpu = null;
    },
    testHooks: opts.testHooks ? {
      loseDevice() { gpu?.device.destroy(); },
      get gpu() { return gpu; },
      get domRebuilds() { return state.domRebuilds; },
      get remoteSeq() { return state.remoteSeq; },
      get localRevision() { return state.localRevision; },
    } : undefined,
  };
  syncControls(scene.controls);
  await renderFrame();
  if (state.playing) play();
  el._wlApi = api;
  updateChrome();
  return api;
}

export default {
  async render({ model, el }) {
    let current = null;
    let mountedScene = null;
    let disposed = false;
    el._wlModel = model;
    const setRenderer = () => {
      if (!current) return;
      model.set('renderer', current.mode === 'webgpu' ? `webgpu:${current.adapterInfo?.vendor || 'adapter'}` : 'canvas2d-fallback');
      model.set('fallback_reason', current.fallbackReason || '');
      model.save_changes();
    };
    const mountScene = async (scene) => {
      if (disposed || !scene || !scene.schema) return;
      if (!current) {
        el.innerHTML = '';
        delete el.dataset.wlReady;
        current = await mount(el, scene, {
          autoplay: true,
          testHooks: false,
          onEvent: (event) => {
            // Local preview ticks stay in the browser. Only a release/debounce
            // commit crosses the Comm boundary to the authoritative Soil cell.
            if (event.kind === 'parameter' && event.phase === 'input') return;
            model.set('last_event', event);
            model.save_changes();
          },
        });
        mountedScene = scene;
        el._wlApi = current;
        const rootEl = el.querySelector('.mu-wavelab');
        if (rootEl) { rootEl._wlApi = current; rootEl._wlModel = model; }
        setRenderer();
        if (!model.get('status') || model.get('status') === 'starting') {
          model.set('status', current.mode === 'webgpu' ? 'live · webgpu' : 'live · fallback');
          model.save_changes();
        }
        return;
      }
      // A new authoritative scene updates the existing renderer in place. It
      // must never rebuild the DOM, canvas, device or control nodes: that is
      // what made a slider drag lose focus and restart the animation.
      const applied = await current.replaceScene(scene);
      if (applied) mountedScene = scene;
      setRenderer();
    };
    const paintStatus = () => {
      const node = el.querySelector('.wl-status');
      if (node && model.get('status')) node.dataset.liveStatus = model.get('status');
    };
    model.on('change:scene', () => {
      const scene = model.get('scene') || {};
      mountScene(scene).catch(() => {
        // Keep the last-good scene visible and surface the failure in status.
        if (current) {
          model.set('status', 'stale: scene update failed; last-good scene retained');
          model.save_changes();
        }
      });
    });
    model.on('change:status', paintStatus);
    const initial = model.get('scene') || {};
    if (initial.schema) await mountScene(initial);
    else el.innerHTML = '<div class="mu-wavelab" style="padding:14px;color:#b45309">No live WaveLab scene. The cached replay remains available in the notebook.</div>';
    return () => { disposed = true; try { current?.destroy(); } catch (_) {} current = null; };
  },
};
