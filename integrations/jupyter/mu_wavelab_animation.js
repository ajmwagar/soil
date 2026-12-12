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
const MAX_FRAMEBUFFER_DIM = 4096;
const MAX_DPR = 2;
const MARGIN = { left: 64, right: 112, top: 44, bottom: 58 };

const STYLE = `
.mu-wavelab{font:13px/1.45 ui-sans-serif,system-ui;color:#0f172a;background:#fff;border:1px solid #d9e0ea;border-radius:10px;overflow:hidden}
.mu-wavelab .wl-head{display:flex;gap:10px;align-items:baseline;padding:10px 12px;border-bottom:1px solid #e6ebf2;background:#f8fafc}
.mu-wavelab .wl-title{font-weight:650;font-size:15px}.mu-wavelab .wl-mode{color:#64748b;font-size:11px}
.mu-wavelab .wl-mode b{color:#334155}
.mu-wavelab .wl-wrap{position:relative;background:#fbfcff;overflow:hidden;touch-action:none;min-height:360px}
.mu-wavelab canvas{position:absolute;inset:0;display:block;width:100%;height:100%}
.mu-wavelab canvas.wl-overlay{pointer-events:none}
.mu-wavelab .wl-tip{position:absolute;display:none;z-index:4;max-width:250px;padding:5px 7px;border:1px solid #94a3b8;border-radius:6px;background:rgba(15,23,42,.94);color:#f8fafc;font:11px/1.35 ui-monospace,monospace;pointer-events:none;white-space:pre}
.mu-wavelab .wl-controls{display:flex;gap:8px;align-items:center;padding:8px 12px;border-top:1px solid #e6ebf2;background:#f8fafc}
.mu-wavelab button{font:11px/1.2 ui-sans-serif,system-ui;border:1px solid #cbd5e1;background:#fff;border-radius:6px;padding:5px 9px;color:#334155;cursor:pointer}
.mu-wavelab button:hover{background:#eef2f7}
.mu-wavelab input[type=range]{flex:1;min-width:80px;accent-color:#2563eb}
.mu-wavelab .wl-time,.mu-wavelab .wl-status{font:11px/1.2 ui-monospace,monospace;color:#475569;white-space:nowrap}
.mu-wavelab .wl-status{margin-left:auto}
.mu-wavelab .wl-fallback{color:#b45309}
@media(max-width:640px){.mu-wavelab .wl-head{flex-wrap:wrap}.mu-wavelab .wl-controls{flex-wrap:wrap}.mu-wavelab .wl-status{width:100%;margin-left:0}}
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
  const nx = Math.floor(finite(grid.nx));
  const ny = Math.floor(finite(grid.ny));
  if (!(nx >= 1 && ny >= 1 && nx <= MAX_GRID && ny <= MAX_GRID)) throw new Error('field grid is outside the bound');
  const x0 = finite(grid.x0, -1), x1 = finite(grid.x1, 1);
  const y0 = finite(grid.y0, -1), y1 = finite(grid.y1, 1);
  if (!(x1 > x0) || !(y1 > y0)) throw new Error('field domain must be increasing');
  const frames = raw.frames;
  if (!Array.isArray(frames) || frames.length < 1 || frames.length > MAX_FRAMES) throw new Error('frame count is outside the bound');
  const fps = clamp(finite((raw.playback || {}).fps, 24), 1, 60);
  const decoded = frames.map((frame, index) => {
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
  const zMin = Number.isFinite(Number(raw['z-min'])) ? Number(raw['z-min']) : Math.min(...decoded.map((f) => f.zMin));
  const zMax = Number.isFinite(Number(raw['z-max'])) ? Number(raw['z-max']) : Math.max(...decoded.map((f) => f.zMax));
  const display = raw.display || {};
  const displayMin = Number.isFinite(Number(display['z-min'])) ? Number(display['z-min']) : zMin;
  const displayMax = Number.isFinite(Number(display['z-max'])) ? Number(display['z-max']) : zMax;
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
    zMin: Math.min(displayMin, displayMax - 1e-12),
    zMax: Math.max(displayMax, displayMin + 1e-12),
    actualZMin: Math.min(zMin, zMax - 1e-12),
    actualZMax: Math.max(zMax, zMin + 1e-12),
    displayClipped: displayMin !== zMin || displayMax !== zMax || !!display.rule,
    displayRule: String(display.rule || ''),
    fieldSchema: String((raw.field || {}).schema || FIELD_SCHEMA),
  };
}

function dataColor(t) {
  const x = clamp(t, 0, 1);
  const r = clamp(-0.014 + 1.44 * x - 1.00 * x * x + 0.11 * x * x * x, 0, 1);
  const g = clamp(0.09 + 1.28 * x - 2.10 * x * x + 1.20 * x * x * x, 0, 1);
  const b = clamp(0.30 + 1.10 * x - 3.80 * x * x + 2.90 * x * x * x, 0, 1);
  return `rgb(${Math.round(r * 255)},${Math.round(g * 255)},${Math.round(b * 255)})`;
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
  const module = device.createShaderModule({ code: FIELD_WGSL });
  const pipeline = device.createRenderPipeline({
    layout: 'auto',
    vertex: { module, entryPoint: 'vs_main' },
    fragment: { module, entryPoint: 'fs_main', targets: [{ format }] },
    primitive: { topology: 'triangle-list' },
  });
  const rawInfo = adapter.info || {};
  const info = { vendor: rawInfo.vendor || '', architecture: rawInfo.architecture || '', device: rawInfo.device || '', description: rawInfo.description || '', backend: rawInfo.backend || '' };
  let state = null;
  device.lost.then((lost) => { onLost({ reason: lost.reason || 'unknown', message: lost.message || '' }); });
  return {
    kind: 'webgpu', adapterInfo: info, device, context, pipeline,
    configure(scene) {
      const { nx, ny } = scene.grid;
      const texture = device.createTexture({ size: [nx, ny, 1], format: 'r32float', usage: GPUTextureUsage.TEXTURE_BINDING | GPUTextureUsage.COPY_DST });
      const uniform = device.createBuffer({ size: 16, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
      const bindGroup = device.createBindGroup({ layout: pipeline.getBindGroupLayout(0), entries: [{ binding: 0, resource: texture.createView() }, { binding: 1, resource: { buffer: uniform } }] });
      state = { texture, uniform, bindGroup, nx, ny };
    },
    upload(frame, zMin, zMax) {
      if (!state) throw new Error('GPU scene is not configured');
      device.queue.writeTexture({ texture: state.texture }, frame.values, { bytesPerRow: state.nx * 4, rowsPerImage: state.ny }, [state.nx, state.ny, 1]);
      device.queue.writeBuffer(state.uniform, 0, new Float32Array([zMin, zMax, 0, 0]));
    },
    render(rect, wantRead = false) {
      if (!state) throw new Error('GPU scene is not configured');
      const encoder = device.createCommandEncoder();
      const texture = context.getCurrentTexture();
      const pass = encoder.beginRenderPass({ colorAttachments: [{ view: texture.createView(), clearValue: { r: 0.985, g: 0.99, b: 1, a: 1 }, loadOp: 'clear', storeOp: 'store' }] });
      pass.setViewport(rect.x, rect.y, Math.max(1, rect.w), Math.max(1, rect.h), 0, 1);
      pass.setPipeline(pipeline);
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
    },
    async finish(readback) {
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
    },
    destroy() { state?.texture.destroy(); device.destroy(); },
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
      <div class="wl-wrap"><canvas class="wl-gpu" aria-label="Animated scalar field"></canvas><canvas class="wl-overlay" role="img"></canvas><div class="wl-tip" role="status"></div></div>
      <div class="wl-controls"><button data-a="play" type="button">Pause</button><button data-a="start" type="button">Start</button><button data-a="step-back" type="button">−1</button><button data-a="step" type="button">+1</button><input data-a="time" type="range" min="0" max="1" step="0.001" aria-label="Animation time"><span class="wl-time"></span><span class="wl-status"></span></div>
    </div>`;
    el.dataset.wlReady = '1';
  }
  const root = el.querySelector('.mu-wavelab');
  const gpuCanvas = el.querySelector('.wl-gpu');
  const overlay = el.querySelector('.wl-overlay');
  const ctx2d = overlay.getContext('2d');
  const tip = el.querySelector('.wl-tip');
  const status = el.querySelector('.wl-status');
  const timeLabel = el.querySelector('.wl-time');
  const range = el.querySelector('[data-a=time]');
  const scene = normalizeScene(rawScene);
  const onEvent = typeof opts.onEvent === 'function' ? opts.onEvent : () => {};
  const state = { time: clamp(finite(opts.time, 0), 0, scene.frames[scene.frames.length - 1].t), playing: opts.autoplay !== false, deviceLost: null, hover: null, frameIndex: 0, lastRenderMs: null, renderSamples: [], lastNow: 0 };
  let gpu = null;
  let mode = 'fallback';
  let fallbackReason = '';
  let destroyed = false;
  let raf = 0;
  let lastPlayTick = 0;

  const size = () => {
    const rect = gpuCanvas.parentElement.getBoundingClientRect();
    const cssW = Math.max(320, rect.width);
    const cssH = Math.max(300, rect.height);
    let dpr = clamp(window.devicePixelRatio || 1, 1, MAX_DPR);
    let w = Math.round(cssW * dpr), h = Math.round(cssH * dpr);
    if (w > MAX_FRAMEBUFFER_DIM || h > MAX_FRAMEBUFFER_DIM) {
      const scale = Math.min(MAX_FRAMEBUFFER_DIM / w, MAX_FRAMEBUFFER_DIM / h);
      w = Math.max(1, Math.floor(w * scale)); h = Math.max(1, Math.floor(h * scale)); dpr = w / cssW;
    }
    gpuCanvas.width = w; gpuCanvas.height = h; gpuCanvas.style.width = '100%'; gpuCanvas.style.height = '100%';
    overlay.width = w; overlay.height = h; overlay.style.width = '100%'; overlay.style.height = '100%';
    return { cssW, cssH, w, h, dpr };
  };
  const plotRect = () => {
    const dims = { w: gpuCanvas.width, h: gpuCanvas.height };
    const sx = dims.w / Math.max(1, gpuCanvas.parentElement.clientWidth);
    const sy = dims.h / Math.max(1, gpuCanvas.parentElement.clientHeight);
    return {
      x: Math.round(MARGIN.left * sx), y: Math.round(MARGIN.top * sy),
      w: Math.max(1, Math.round(dims.w - (MARGIN.left + MARGIN.right) * sx)),
      h: Math.max(1, Math.round(dims.h - (MARGIN.top + MARGIN.bottom) * sy)),
    };
  };
  const frameAt = (time) => {
    let best = scene.frames[0], bestD = Infinity;
    for (const frame of scene.frames) {
      const d = Math.abs(frame.t - time);
      if (d < bestD) { bestD = d; best = frame; }
    }
    return best;
  };
  const emit = (kind, extra = {}) => onEvent({ schema: 'soil.wavelab.animation.event.v1', kind, time: state.time, frame: state.frameIndex, ...extra, ts: Date.now() });
  const updateChrome = () => {
    const frame = scene.frames[state.frameIndex];
    const duration = Math.max(1e-9, scene.frames[scene.frames.length - 1].t);
    range.max = String(duration); range.value = String(clamp(state.time, 0, duration));
    timeLabel.textContent = `${state.time.toFixed(3)} / ${duration.toFixed(3)} ${scene.units.t || 's'} · frame ${state.frameIndex + 1}/${scene.frames.length}`;
    const adapter = gpu?.adapterInfo || {};
    const adapterText = adapter.vendor || adapter.architecture ? ` · ${adapter.vendor || ''} ${adapter.architecture || ''}`.trimEnd() : '';
    status.textContent = `${mode === 'webgpu' ? 'WebGPU' : 'Canvas2D fallback'}${adapterText} · ${scene.grid.nx}×${scene.grid.ny} · ${state.lastRenderMs == null ? '—' : state.lastRenderMs.toFixed(2) + ' ms'}`;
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
    const scaleX = dims.w / Math.max(1, gpuCanvas.parentElement.clientWidth);
    const scaleY = dims.h / Math.max(1, gpuCanvas.parentElement.clientHeight);
    const rect = plotRect();
    const frame = scene.frames[state.frameIndex];
    if (mode !== 'webgpu') {
      // Canvas2D fallback paints the same bounded cells, not a blank placeholder.
      for (let j = 0; j < scene.grid.ny; j += 1) for (let i = 0; i < scene.grid.nx; i += 1) {
        const value = frame.values[j * scene.grid.nx + i];
        const t = Number.isFinite(value) ? (value - scene.zMin) / (scene.zMax - scene.zMin || 1) : 0;
        const cw = rect.w / scene.grid.nx, ch = rect.h / scene.grid.ny;
        ctx2d.fillStyle = dataColor(t);
        ctx2d.fillRect(rect.x + i * cw, rect.y + j * ch, Math.ceil(cw), Math.ceil(ch));
      }
    }
    ctx2d.save();
    ctx2d.strokeStyle = '#94a3b8'; ctx2d.fillStyle = '#475569';
    ctx2d.lineWidth = Math.max(1, scaleX); ctx2d.font = `${Math.round(11 * scaleY)}px ui-sans-serif,system-ui`;
    ctx2d.strokeRect(rect.x, rect.y, rect.w, rect.h);
    for (const tick of niceTicks(scene.grid.x0, scene.grid.x1, 6)) {
      const x = rect.x + (tick - scene.grid.x0) / (scene.grid.x1 - scene.grid.x0) * rect.w;
      ctx2d.strokeStyle = 'rgba(148,163,184,.35)'; ctx2d.beginPath(); ctx2d.moveTo(x, rect.y); ctx2d.lineTo(x, rect.y + rect.h); ctx2d.stroke();
      ctx2d.fillStyle = '#64748b'; ctx2d.textAlign = 'center'; ctx2d.fillText(fmt(tick), x, rect.y + rect.h + 16 * scaleY);
    }
    for (const tick of niceTicks(scene.grid.y0, scene.grid.y1, 6)) {
      const y = rect.y + (1 - (tick - scene.grid.y0) / (scene.grid.y1 - scene.grid.y0)) * rect.h;
      ctx2d.strokeStyle = 'rgba(148,163,184,.35)'; ctx2d.beginPath(); ctx2d.moveTo(rect.x, y); ctx2d.lineTo(rect.x + rect.w, y); ctx2d.stroke();
      ctx2d.fillStyle = '#64748b'; ctx2d.textAlign = 'right'; ctx2d.fillText(fmt(tick), rect.x - 8 * scaleX, y + 4 * scaleY);
    }
    ctx2d.fillStyle = '#334155'; ctx2d.textAlign = 'center';
    ctx2d.fillText(`x (${scene.units.x || 'axis'})`, rect.x + rect.w / 2, dims.h - 12 * scaleY);
    ctx2d.save(); ctx2d.translate(14 * scaleX, rect.y + rect.h / 2); ctx2d.rotate(-Math.PI / 2);
    ctx2d.fillText(`y (${scene.units.y || 'axis'})`, 0, 0); ctx2d.restore();
    // Colorbar.
    const barX = rect.x + rect.w + 12 * scaleX, barY = rect.y, barW = Math.max(10, 12 * scaleX), barH = Math.min(rect.h, 180 * scaleY);
    const steps = 48;
    for (let k = 0; k < steps; k += 1) {
      ctx2d.fillStyle = dataColor(1 - k / (steps - 1));
      ctx2d.fillRect(barX, barY + k * barH / steps, barW, Math.ceil(barH / steps) + 1);
    }
    ctx2d.strokeStyle = '#94a3b8'; ctx2d.strokeRect(barX, barY, barW, barH);
    ctx2d.fillStyle = '#475569'; ctx2d.textAlign = 'left'; ctx2d.font = `${Math.round(10 * scaleY)}px ui-monospace,monospace`;
    ctx2d.fillText(fmt(scene.zMax), barX + barW + 4 * scaleX, barY + 8 * scaleY);
    ctx2d.fillText(fmt(scene.zMin), barX + barW + 4 * scaleX, barY + barH);
    if (scene.displayClipped) {
      ctx2d.fillStyle = '#b45309';
      ctx2d.fillText('color clipped', barX - 4 * scaleX, barY + barH + 16 * scaleY);
    }
    if (state.hover) {
      const hx = rect.x + (state.hover.x - scene.grid.x0) / (scene.grid.x1 - scene.grid.x0) * rect.w;
      const hy = rect.y + (1 - (state.hover.y - scene.grid.y0) / (scene.grid.y1 - scene.grid.y0)) * rect.h;
      const cw = rect.w / scene.grid.nx, ch = rect.h / scene.grid.ny;
      ctx2d.strokeStyle = '#0f172a'; ctx2d.lineWidth = Math.max(1.5, 2 * scaleX);
      ctx2d.strokeRect(hx - cw / 2, hy - ch / 2, cw, ch);
      ctx2d.fillStyle = '#0f172a'; ctx2d.beginPath(); ctx2d.arc(hx, hy, 3 * scaleX, 0, Math.PI * 2); ctx2d.fill();
    }
    ctx2d.restore();
  };

  const updateHoverReadout = () => {
    if (!state.hover) { tip.style.display = 'none'; return; }
    const frame = scene.frames[state.frameIndex];
    const idx = state.hover.j * scene.grid.nx + state.hover.i;
    const value = frame.values[idx];
    tip.style.display = 'block';
    tip.style.left = `${state.hover.cssX + 12}px`;
    tip.style.top = `${state.hover.cssY + 12}px`;
    tip.textContent = `i=${state.hover.i} j=${state.hover.j}\nx=${fmt(state.hover.x)} ${scene.units.x || ''} y=${fmt(state.hover.y)} ${scene.units.y || ''}\nz=${Number.isFinite(value) ? fmt(value) : 'missing'} ${scene.units.z || ''}\nt=${state.time.toFixed(3)} ${scene.units.t || 's'}`;
  };

  const pointerToCell = (clientX, clientY) => {
    const box = gpuCanvas.getBoundingClientRect();
    const rect = plotRect();
    const xCss = clientX - box.left, yCss = clientY - box.top;
    const sx = gpuCanvas.width / Math.max(1, box.width), sy = gpuCanvas.height / Math.max(1, box.height);
    const px = xCss * sx, py = yCss * sy;
    if (px < rect.x || px > rect.x + rect.w || py < rect.y || py > rect.y + rect.h) return null;
    const u = (px - rect.x) / rect.w, v = (py - rect.y) / rect.h;
    const x = scene.grid.x0 + u * (scene.grid.x1 - scene.grid.x0);
    const y = scene.grid.y1 - v * (scene.grid.y1 - scene.grid.y0);
    const i = clamp(Math.floor(u * scene.grid.nx), 0, scene.grid.nx - 1);
    const j = clamp(Math.floor(v * scene.grid.ny), 0, scene.grid.ny - 1);
    return { i, j, x, y, cssX: xCss, cssY: yCss };
  };

  const renderFrame = async (options = {}) => {
    if (destroyed) throw new Error('animation is destroyed');
    const frame = frameAt(state.time);
    state.frameIndex = frame.index;
    const start = performance.now();
    let readback = null;
    if (mode === 'webgpu' && gpu) {
      gpu.upload(frame, scene.zMin, scene.zMax);
      readback = gpu.render(plotRect(), !!options.readPixels);
    }
    drawOverlay();
    const pixels = gpu && readback ? await gpu.finish(readback) : (gpu ? (await gpu.finish(null), null) : null);
    state.lastRenderMs = performance.now() - start;
    state.renderSamples.push(state.lastRenderMs);
    if (state.renderSamples.length > 240) state.renderSamples.shift();
    updateChrome();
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
  gpuCanvas.addEventListener('pointermove', (event) => {
    const hover = pointerToCell(event.clientX, event.clientY);
    state.hover = hover;
    drawOverlay(); updateHoverReadout();
    if (hover) emit('hover', hover);
  });
  gpuCanvas.addEventListener('pointerleave', () => { state.hover = null; tip.style.display = 'none'; drawOverlay(); });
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

  const api = {
    scene, state, canvas: gpuCanvas, overlay,
    get mode() { return mode; },
    get fallbackReason() { return fallbackReason; },
    get adapterInfo() { return gpu?.adapterInfo || null; },
    renderFrame, setTime, play, pause,
    pickAt(clientX, clientY) { return pointerToCell(clientX, clientY); },
    async readPixels() { return (await renderFrame({ readPixels: true })).pixels; },
    readPixelsBase64() { return api.readPixels().then((pixels) => pixels ? base64Bytes(pixels) : null); },
    evidence() {
      const samples = state.renderSamples.slice(-60).sort((a, b) => a - b);
      const p50 = samples.length ? samples[Math.floor(samples.length / 2)] : null;
      const p95 = samples.length ? samples[Math.min(samples.length - 1, Math.floor(samples.length * 0.95))] : null;
      return {
        schema: 'soil.wavelab.gpu_evidence.v1', mode, backend: mode === 'webgpu' ? 'WebGPU' : 'Canvas2D',
        adapter: gpu?.adapterInfo || null, fallbackReason: mode === 'webgpu' ? null : fallbackReason,
        deviceLost: state.deviceLost, highDpi: { cssWidth: gpuCanvas.parentElement.clientWidth, cssHeight: gpuCanvas.parentElement.clientHeight, framebufferWidth: gpuCanvas.width, framebufferHeight: gpuCanvas.height, devicePixelRatio: window.devicePixelRatio || 1, cap: MAX_FRAMEBUFFER_DIM },
        scene: { grid: scene.grid, frames: scene.frames.length, duration_s: scene.frames[scene.frames.length - 1].t, fps: scene.playback.fps, z_min: scene.zMin, z_max: scene.zMax, actual_z_min: scene.actualZMin, actual_z_max: scene.actualZMax, display_clipped: scene.displayClipped },
        timing_ms: { p50, p95, samples: samples.length },
      };
    },
    destroy() { destroyed = true; cancelAnimationFrame(raf); ro.disconnect(); try { gpu?.destroy(); } catch (_) {} gpu = null; },
    testHooks: opts.testHooks ? {
      loseDevice() { gpu?.device.destroy(); },
      get gpu() { return gpu; },
    } : undefined,
  };
  await renderFrame();
  if (state.playing) play();
  el._wlApi = api;
  updateChrome();
  return api;
}

export default { mount, normalizeScene };
