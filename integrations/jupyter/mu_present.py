#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Versioned Mu/Present renderer (canonical SVG-first presentation).

Consumes the typed ``soil.mu.plot.v1`` spec produced by Soil. Soil owns all
computation and provenance; this renderer owns presentation and typed browser
events only. SVG is always the first paint. There is no WebGPU path here: a GPU
renderer may only be promoted after a real visible-mark pixel test, and the
canonical Present renderer remains the default for Journals.
"""
import anywidget
import traitlets

MU_RENDERER_VERSION = "0.6.0"


class MuPresent(anywidget.AnyWidget):
    _esm = r"""
    const COLORS = ['#2f6fed','#d97706','#0f766e','#7c3aed','#be123c','#0891b2'];
    const W = 720, H = 330, L = 54, R = 18, T = 18, B = 52;
    const MIN_SPAN_RATIO = 0.01; // Zoom in at most 100x; never collapse the domain.

    function esc(value) {
      return String(value ?? '').replace(/[&<>"']/g, (c) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
      }[c]));
    }
    function num(value) { const n = +value; return Number.isFinite(n) ? n : 0; }
    function fmt(value) {
      const a = Math.abs(value);
      if (a !== 0 && (a < 0.01 || a >= 100000)) return value.toExponential(1);
      if (a >= 100) return value.toFixed(0);
      if (a >= 10) return value.toFixed(1);
      return value.toFixed(2).replace(/\.00$/, '');
    }
    function ticks(lo, hi, count) {
      if (!(hi > lo)) hi = lo + 1;
      const raw = (hi - lo) / count;
      const mag = Math.pow(10, Math.floor(Math.log10(raw)));
      const norm = raw / mag;
      const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10) * mag;
      const out = [];
      for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-6; v += step) out.push(v);
      return out;
    }
    function tickCount(pixels, lo, hi) {
      return Math.max(lo, Math.min(hi, Math.floor(pixels / 92)));
    }
    const FIELD_STOPS = [
      [0.00, [68, 1, 84]], [0.14, [72, 40, 120]], [0.28, [62, 74, 137]],
      [0.42, [49, 104, 142]], [0.57, [38, 130, 142]], [0.71, [31, 158, 137]],
      [0.85, [53, 183, 121]], [1.00, [253, 231, 37]],
    ];
    function fieldColor(t) {
      const value = Math.max(0, Math.min(1, Number.isFinite(t) ? t : 0));
      for (let i = 1; i < FIELD_STOPS.length; i += 1) {
        const [at, rgb] = FIELD_STOPS[i];
        const [before, prev] = FIELD_STOPS[i - 1];
        if (value <= at) {
          const u = (value - before) / Math.max(1e-12, at - before);
          return `rgb(${Math.round(prev[0] + (rgb[0] - prev[0]) * u)},${Math.round(prev[1] + (rgb[1] - prev[1]) * u)},${Math.round(prev[2] + (rgb[2] - prev[2]) * u)})`;
        }
      }
      return `rgb(${FIELD_STOPS[FIELD_STOPS.length - 1][1].join(',')})`;
    }
    function normalizeField(raw) {
      const source = raw.field || {};
      const nx = Math.max(1, Math.min(120, Math.floor(num(source.nx)) || 1));
      const ny = Math.max(1, Math.min(120, Math.floor(num(source.ny)) || 1));
      const rawValues = Array.isArray(source.values) ? source.values : [];
      const values = [];
      for (let index = 0; index < nx * ny; index += 1) {
        const value = Number(rawValues[index]);
        values.push(Number.isFinite(value) ? value : null);
      }
      let z0 = Number(source['z-min']);
      let z1 = Number(source['z-max']);
      if (!Number.isFinite(z0) || !Number.isFinite(z1)) {
        let lo = Infinity, hi = -Infinity;
        for (const value of values) if (value !== null) { lo = Math.min(lo, value); hi = Math.max(hi, value); }
        z0 = Number.isFinite(lo) ? lo : 0;
        z1 = Number.isFinite(hi) ? hi : 1;
      }
      if (!(z1 > z0)) z1 = z0 + 1;
      let x0 = num(source.x0), x1 = num(source.x1);
      let y0 = num(source.y0), y1 = num(source.y1);
      if (!(x1 > x0)) x1 = x0 + 1;
      if (!(y1 > y0)) y1 = y0 + 1;
      const rows = [];
      const cellW = (x1 - x0) / nx, cellH = (y1 - y0) / ny;
      for (let j = 0; j < ny; j += 1) for (let i = 0; i < nx; i += 1) {
        const value = values[j * nx + i];
        rows.push({id: `${i}:${j}`, label: `i=${i}, j=${j}`,
          series: raw.title || 'field', x: x0 + (i + 0.5) * cellW,
          y: y0 + (j + 0.5) * cellH, z: value});
      }
      return {series: [], rows, bounds: {x0, x1, y0, y1}, total: nx * ny,
        field: {nx, ny, x0, x1, y0, y1, z0, z1, values,
          label: raw['z-label'] || source.unit || 'value', unit: source.unit || ''}};
    }
    function normalize(raw) {
      if (String(raw.kind || '').toLowerCase() === 'heatmap') return normalizeField(raw);
      const series = (raw.series || []).map((s, si) => ({
        name: s.name || `series ${si + 1}`,
        color: s.color || COLORS[si % COLORS.length],
        kind: s.kind || raw.kind || 'line',
        points: (s.points || []).map((p, pi) => {
          const o = Array.isArray(p) ? {x: p[0], y: p[1]} : (p || {});
          const x = Number(o.x);
          const y = (o.y === null || o.y === undefined || o.y === '') ? NaN : Number(o.y);
          return {
            x: Number.isFinite(x) ? x : null,
            y: Number.isFinite(y) ? y : null,
            pi,
            id: o.id ?? null, label: o.label ?? null,
          };
        }).filter((p) => p.x !== null),
      }));
      let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
      for (const s of series) for (const p of s.points) {
        x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x);
        if (p.y !== null) { y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y); }
      }
      if (!Number.isFinite(x0)) { x0 = 0; x1 = 1; }
      if (!Number.isFinite(y0)) { y0 = 0; y1 = 1; }
      if (x1 === x0) { x0 -= 0.5; x1 += 0.5; }
      if (y1 === y0) { y0 -= 0.5; y1 += 0.5; }
      if (raw.kind === 'bars' || raw.kind === 'histogram') { y0 = Math.min(y0, 0); y1 = Math.max(y1, 0); }
      const px = (x1 - x0) * 0.03, py = (y1 - y0) * 0.08;
      const bounds = {x0: x0 - px, x1: x1 + px, y0: y0 - py, y1: y1 + py};
      const rows = [];
      if (Array.isArray(raw.table) && raw.table.length) {
        raw.table.forEach((r, i) => rows.push({
          id: r.id ?? null, label: r.label ?? r.id ?? String(i),
          series: r.series ?? '', x: r.x ?? null, y: r.y ?? null,
        }));
      } else {
        series.forEach((s, si) => s.points.forEach((p) => {
          const row = {
            id: p.id ?? `${s.name}:${p.pi}`, label: p.label ?? p.id ?? `${s.name} ${p.pi + 1}`,
            series: s.name, x: p.x, y: p.y, _si: si, _pi: p.pi,
          };
          p._row = row;
          rows.push(row);
        }));
      }
      // Bounded index: one sorted unique-x array per series. Duplicate x uses
      // the first source point as the canonical sample; later duplicates stay
      // visible/exportable but cannot make hover flicker between values.
      for (const s of series) {
        const sorted = s.points.slice().sort((a, b) => (a.x - b.x) || (a.pi - b.pi));
        const xs = [], first = [];
        for (const p of sorted) {
          if (!xs.length || p.x !== xs[xs.length - 1]) { xs.push(p.x); first.push(p); }
        }
        s._xs = xs;
        s._first = first;
      }
      return {series, rows, bounds, total: series.reduce((n, s) => n + s.points.length, 0)};
    }

    export default {
      render({model, el}) {
        el.innerHTML = `<div class="mu-card">
          <div class="mu-head">
            <strong class="mu-title"></strong>
            <button class="mu-menu-btn" type="button" aria-haspopup="true" aria-expanded="false" title="Chart options" aria-label="Chart options">⋯</button>
            <div class="mu-menu" role="menu" hidden>
              <button role="menuitem" data-act="table" type="button">Show table</button>
              <button role="menuitem" data-act="csv" type="button">Download CSV</button>
              <button role="menuitem" data-act="json" type="button">Download JSON</button>
              <button role="menuitem" data-act="svg" type="button">Export SVG</button>
              <button role="menuitem" data-act="png" type="button">Export PNG</button>
              <button role="menuitem" data-act="source" type="button">Show source</button>
              <button role="menuitemcheckbox" data-act="autoy" type="button" aria-checked="false" hidden>Auto-scale Y</button>
              <button role="menuitemcheckbox" data-act="xy" type="button" aria-checked="false" hidden>Enable XY zoom (scatter)</button>
              <button role="menuitem" data-act="reset" type="button">Reset view</button>
            </div>
          </div>
          <div class="mu-controls" role="group" aria-label="Plot parameters" hidden></div>
          <div class="mu-plot"><svg role="img" tabindex="0"></svg><div class="mu-tip" role="status"></div></div>
          <div class="mu-legend" aria-label="Legend"></div>
          <div class="mu-table-wrap" hidden><div class="mu-table"></div></div>
          <div class="mu-source" hidden></div>
          <span class="mu-status" role="status" aria-live="polite"></span>
        </div>`;
        const titleEl = el.querySelector('.mu-title');
        const menuBtn = el.querySelector('.mu-menu-btn');
        const menu = el.querySelector('.mu-menu');
        const svg = el.querySelector('svg');
        const tip = el.querySelector('.mu-tip');
        const legend = el.querySelector('.mu-legend');
        const tableWrap = el.querySelector('.mu-table-wrap');
        const tableEl = el.querySelector('.mu-table');
        const sourceEl = el.querySelector('.mu-source');
        const controlsEl = el.querySelector('.mu-controls');
        const statusEl = el.querySelector('.mu-status');
        const autoYBtn = menu.querySelector('[data-act="autoy"]');
        const xyBtn = menu.querySelector('[data-act="xy"]');
        let selected = null, hover = null, drag = null;
        const controlNodes = new Map();
        let data = normalize(model.get('spec') || {});
        let full = {...data.bounds};
        let view = {...full};
        let autoY = false;
        let xyZoom = false;
        const clipId = `mu-clip-${Math.random().toString(36).slice(2)}`;

        function pointKind() {
          const spec = model.get('spec') || {};
          const all = [spec.kind, ...(spec.series || []).map((s) => s.kind)].filter(Boolean).join(' ').toLowerCase();
          if (/heatmap|field/.test(String(spec.kind || '').toLowerCase())) return 'heatmap';
          if (/bar|histogram/.test(all)) return 'bars';
          if (/scatter|point/.test(all)) return 'scatter';
          return 'line';
        }
        function interaction() {
          const kind = pointKind();
          if (kind === 'bars') return 'bars';
          if (kind === 'heatmap') return 'heatmap';
          return kind === 'scatter' ? 'scatter' : 'line';
        }
        function allowY() { return interaction() === 'scatter' && xyZoom; }
        function allowXZoom() { return interaction() !== 'bars' && interaction() !== 'heatmap'; }
        function allowPan() { return interaction() !== 'bars' && interaction() !== 'heatmap'; }
        function minSpan(lo, hi) { return Math.max((hi - lo) * MIN_SPAN_RATIO, 1e-9); }
        function clampX(x0, x1, anchor) {
          const total = full.x1 - full.x0;
          const floor = minSpan(full.x0, full.x1);
          let span = Math.max(floor, Math.min(x1 - x0, total));
          const cx = Number.isFinite(anchor) ? anchor : (x0 + x1) / 2;
          let nx0 = cx - (cx - x0) / ((x1 - x0) || 1) * span;
          let nx1 = nx0 + span;
          if (nx0 < full.x0) { nx0 = full.x0; nx1 = nx0 + span; }
          if (nx1 > full.x1) { nx1 = full.x1; nx0 = nx1 - span; }
          return {x0: nx0, x1: nx1};
        }
        function clampY(y0, y1, anchor) {
          const total = full.y1 - full.y0;
          const floor = minSpan(full.y0, full.y1);
          let span = Math.max(floor, Math.min(y1 - y0, total));
          const cy = Number.isFinite(anchor) ? anchor : (y0 + y1) / 2;
          let ny0 = cy - (cy - y0) / ((y1 - y0) || 1) * span;
          let ny1 = ny0 + span;
          if (ny0 < full.y0) { ny0 = full.y0; ny1 = ny0 + span; }
          if (ny1 > full.y1) { ny1 = full.y1; ny0 = ny1 - span; }
          return {y0: ny0, y1: ny1};
        }
        function visibleY() {
          let y0 = Infinity, y1 = -Infinity;
          for (const s of data.series) for (const p of s.points) {
            if (p.x < view.x0 || p.x > view.x1 || p.y === null) continue;
            y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y);
          }
          if (!Number.isFinite(y0)) return {y0: full.y0, y1: full.y1};
          if (y1 === y0) { y0 -= 0.5; y1 += 0.5; }
          const pad = (y1 - y0) * 0.08;
          return {y0: y0 - pad, y1: y1 + pad};
        }
        function applyY() {
          if (interaction() === 'bars') {
            view.y0 = full.y0; view.y1 = full.y1;
            return;
          }
          if (allowY()) return; // Scatter XY mode owns its current Y domain.
          if (autoY) {
            const y = visibleY();
            view.y0 = y.y0; view.y1 = y.y1;
          } else {
            view.y0 = full.y0; view.y1 = full.y1;
          }
        }
        function syncModeChrome() {
          const kind = interaction();
          autoYBtn.hidden = kind !== 'line';
          xyBtn.hidden = kind !== 'scatter';
          autoYBtn.setAttribute('aria-checked', String(autoY));
          xyBtn.setAttribute('aria-checked', String(xyZoom));
          autoYBtn.textContent = autoY ? 'Auto-scale Y ✓' : 'Auto-scale Y';
          xyBtn.textContent = xyZoom ? 'Disable XY zoom' : 'Enable XY zoom (scatter)';
          svg.style.touchAction = 'pan-y';
          svg.setAttribute('aria-label', `${(model.get('spec') || {}).title || 'Mu plot'}; ${kind === 'heatmap' ? 'scalar field; hover cells for values; no continuous zoom' : kind === 'bars' ? 'bars; no continuous zoom' : kind === 'scatter' && xyZoom ? 'scatter; X and Y zoom enabled' : 'X zoom and horizontal pan; fixed Y domain'}; Home resets`);
        }

        const color = (i) => data.series[i]?.color || COLORS[i % COLORS.length];
        const sx = (x) => L + (x - view.x0) / (view.x1 - view.x0 || 1) * (W - L - R);
        const sy = (y) => T + (1 - (y - view.y0) / (view.y1 - view.y0 || 1)) * (H - T - B);

        function emit(kind, row, extra = {}) {
          const event = {
            schema: 'mu.present.event.v1', kind,
            id: row?.id ?? null, label: row?.label ?? null,
            series: row?.series ?? null, x: row?.x ?? null, y: row?.y ?? null,
            z: row?.z ?? null, ts: Date.now(), ...extra,
          };
          model.set('last_event', event);
          model.save_changes();
        }

        function coerceControl(control, raw) {
          if (control.kind === 'number' || control.kind === 'range') {
            const value = Number(raw);
            return Number.isFinite(value) ? value : control.value;
          }
          return String(raw ?? '');
        }

        function controlText(control, value) {
          const unit = control.unit ? ` ${control.unit}` : '';
          if (typeof value === 'number') {
            return `${Number.isInteger(value) ? value : fmt(value)}${unit}`;
          }
          return String(value ?? '') + unit;
        }

        function syncControls(controls) {
          const wanted = Array.isArray(controls) ? controls.filter((c) => c && c.id) : [];
          controlsEl.hidden = wanted.length === 0;
          const ids = new Set(wanted.map((c) => String(c.id)));
          for (const [id, node] of controlNodes) {
            if (!ids.has(id)) { node.remove(); controlNodes.delete(id); }
          }
          wanted.forEach((control, index) => {
            const id = String(control.id);
            let node = controlNodes.get(id);
            if (!node) {
              node = document.createElement('div');
              node.className = 'mu-control';
              node.dataset.param = id;
              const label = document.createElement('label');
              const name = document.createElement('span');
              name.className = 'mu-control-name';
              const output = document.createElement('output');
              output.className = 'mu-control-value';
              label.append(name, output);
              const input = document.createElement('input');
              input.type = control.kind === 'text' ? 'text' : control.kind === 'number' ? 'number' : 'range';
              const changed = () => {
                const active = node._muControl || control;
                const value = coerceControl(active, input.value);
                if (active._last === value) return;
                active._last = value;
                output.textContent = controlText(active, value);
                emit('parameter', null, {parameter: id, value, previous: active.value});
              };
              input.addEventListener('input', changed);
              input.addEventListener('change', changed);
              node.append(label, input);
              node._muInput = input;
              node._muName = name;
              node._muOutput = output;
              controlNodes.set(id, node);
            }
            const input = node._muInput;
            const value = control.value;
            node._muControl = control;
            node._muName.textContent = control.label || id;
            node._muOutput.textContent = controlText(control, value);
            input.setAttribute('aria-label', control.label || id);
            input.setAttribute('min', control.min ?? '');
            input.setAttribute('max', control.max ?? '');
            input.setAttribute('step', control.step ?? (control.kind === 'number' ? 'any' : '1'));
            if (document.activeElement !== input) input.value = String(value ?? '');
            control._last = value;
            const parent = controlsEl;
            const at = parent.children[index] || null;
            if (node.parentElement !== parent) parent.insertBefore(node, at);
            else if (node !== at) parent.insertBefore(node, at);
          });
        }

        function markParts() {
          const parts = [];
          const kind = String(data.series[0]?.kind || '').toLowerCase();
          data.series.forEach((s, si) => {
            const pts = s.points;
            const c = color(si);
            if (/bar|histogram/.test(String(s.kind).toLowerCase()) || /bar|histogram/.test(kind)) {
              const baseY = sy(Math.max(view.y0, Math.min(view.y1, 0)));
              const bw = Math.max(2, Math.min(44, (W - L - R) / Math.max(1, pts.length) * 0.62));
              pts.forEach((p) => {
                if (p.y === null) return;
                const x = sx(p.x), y = sy(p.y);
                const top = Math.min(y, baseY), height = Math.max(1, Math.abs(baseY - y));
                parts.push(`<rect x="${(x - bw / 2).toFixed(2)}" y="${top.toFixed(2)}" width="${bw.toFixed(2)}" height="${height.toFixed(2)}" rx="2" fill="${esc(c)}"><title>${esc(p.label ?? p.id ?? '')}</title></rect>`);
              });
              return;
            }
            if (/scatter|point/.test(String(s.kind).toLowerCase())) {
              pts.forEach((p) => {
                if (p.y === null) return;
                parts.push(`<circle cx="${sx(p.x).toFixed(2)}" cy="${sy(p.y).toFixed(2)}" r="3.4" fill="${esc(c)}"><title>${esc(p.label ?? p.id ?? '')}</title></circle>`);
              });
              return;
            }
            let d = '', drawing = false;
            for (const p of pts) {
              if (p.y === null) { drawing = false; continue; }
              d += `${drawing ? 'L' : 'M'}${sx(p.x).toFixed(2)} ${sy(p.y).toFixed(2)}`;
              drawing = true;
            }
            if (d) parts.push(`<path d="${d}" fill="none" stroke="${esc(c)}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`);
          });
          return parts.join('');
        }

        function drawField(spec) {
          const dataField = data.field;
          const field = dataField;
          const valueAt = (i, j) => {
            const value = field.values[j * field.nx + i];
            return value === null || value === undefined ? null : Number(value);
          };
          const xt = ticks(view.x0, view.x1, tickCount(W - L - R, 4, 8));
          const yt = ticks(view.y0, view.y1, tickCount(H - T - B, 4, 7));
          const grid = [];
          for (const y of yt) {
            const py = sy(y);
            grid.push(`<line x1="${L}" y1="${py.toFixed(2)}" x2="${W - R}" y2="${py.toFixed(2)}" stroke="var(--mu-grid)" stroke-dasharray="2 5"/>`);
            grid.push(`<text x="${L - 8}" y="${(py + 3.5).toFixed(2)}" text-anchor="end" class="mu-tick">${esc(fmt(y))}</text>`);
          }
          for (const x of xt) {
            const px = sx(x);
            grid.push(`<text x="${px.toFixed(2)}" y="${H - B + 18}" text-anchor="middle" class="mu-tick">${esc(fmt(x))}</text>`);
          }
          grid.push(`<line x1="${L}" y1="${H - B}" x2="${W - R}" y2="${H - B}" stroke="var(--mu-axis)"/>`);
          grid.push(`<line x1="${L}" y1="${T}" x2="${L}" y2="${H - B}" stroke="var(--mu-axis)"/>`);
          grid.push(`<text x="${L}" y="${H - 8}" class="mu-axis-label">${esc(spec['x-label'] || 'x')}</text>`);
          grid.push(`<text x="13" y="${((T + H - B) / 2).toFixed(2)}" transform="rotate(-90 13 ${((T + H - B) / 2).toFixed(2)})" text-anchor="middle" class="mu-axis-label">${esc(spec['y-label'] || 'y')}</text>`);
          const cellW = (field.x1 - field.x0) / field.nx;
          const cellH = (field.y1 - field.y0) / field.ny;
          const cells = [];
          for (let j = 0; j < field.ny; j += 1) for (let i = 0; i < field.nx; i += 1) {
            const value = valueAt(i, j);
            if (value === null) continue;
            const left = field.x0 + i * cellW;
            const bottom = field.y0 + j * cellH;
            const x = sx(left), y = sy(bottom + cellH);
            const w = Math.max(0.5, sx(left + cellW) - x);
            const h = Math.max(0.5, sy(bottom) - y);
            const t = (value - field.z0) / (field.z1 - field.z0 || 1);
            cells.push(`<rect x="${x.toFixed(2)}" y="${y.toFixed(2)}" width="${w.toFixed(2)}" height="${h.toFixed(2)}" fill="${fieldColor(t)}"><title>${esc(`${field.label}: ${fmt(value)}`)}</title></rect>`);
          }
          let highlight = '';
          if (hover?.primary?.id) {
            const [hi, hj] = String(hover.primary.id).split(':').map(Number);
            if (Number.isFinite(hi) && Number.isFinite(hj)) {
              const left = field.x0 + hi * cellW, bottom = field.y0 + hj * cellH;
              highlight = `<rect x="${sx(left).toFixed(2)}" y="${sy(bottom + cellH).toFixed(2)}" width="${Math.max(1, sx(left + cellW) - sx(left)).toFixed(2)}" height="${Math.max(1, sy(bottom) - sy(bottom + cellH)).toFixed(2)}" fill="none" stroke="var(--mu-ink)" stroke-width="1.5"/>`;
            }
          }
          if (selected?.row?.id) {
            const [si, sj] = String(selected.row.id).split(':').map(Number);
            if (Number.isFinite(si) && Number.isFinite(sj)) {
              const left = field.x0 + si * cellW, bottom = field.y0 + sj * cellH;
              highlight += `<rect x="${sx(left).toFixed(2)}" y="${sy(bottom + cellH).toFixed(2)}" width="${Math.max(1, sx(left + cellW) - sx(left)).toFixed(2)}" height="${Math.max(1, sy(bottom) - sy(bottom + cellH)).toFixed(2)}" fill="none" stroke="var(--mu-accent)" stroke-width="2"/>`;
            }
          }
          const barX = W - R - 14, barY = T + 4, barH = Math.max(40, H - T - B - 8);
          const bar = [];
          const steps = 24;
          bar.push(`<rect x="${barX - 2}" y="${barY - 2}" width="18" height="${barH + 4}" rx="3" fill="var(--mu-panel)" stroke="var(--mu-line)"/>`);
          for (let k = 0; k < steps; k += 1) {
            const y = barY + barH * k / steps;
            bar.push(`<rect x="${barX}" y="${y.toFixed(2)}" width="14" height="${(barH / steps + 0.5).toFixed(2)}" fill="${fieldColor(1 - k / (steps - 1))}"/>`);
          }
          bar.push(`<text x="${barX + 7}" y="${barY - 7}" text-anchor="middle" class="mu-tick">${esc(field.label)}</text>`);
          bar.push(`<text x="${barX + 7}" y="${barY + barH + 12}" text-anchor="middle" class="mu-tick">${esc(fmt(field.z0))}</text>`);
          bar.push(`<text x="${barX + 7}" y="${barY + 8}" text-anchor="middle" class="mu-tick">${esc(fmt(field.z1))}</text>`);
          svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
          svg.setAttribute('width', String(W));
          svg.setAttribute('height', String(H));
          svg.innerHTML = `<g class="mu-grid">${grid.join('')}</g><g class="mu-marks mu-field" clip-path="url(#${clipId})">${cells.join('')}</g><g class="mu-selection" clip-path="url(#${clipId})">${highlight}</g><g class="mu-colorbar">${bar.join('')}</g><defs><clipPath id="${clipId}"><rect x="${L}" y="${T}" width="${W - L - R}" height="${H - T - B}"/></clipPath></defs>`;
          legend.innerHTML = `<span class="mu-key"><i style="background:${fieldColor(0.15)}"></i>${esc(field.label)} ${esc(fmt(field.z0))}</span><span class="mu-key"><i style="background:${fieldColor(0.85)}"></i>${esc(field.label)} ${esc(fmt(field.z1))}</span>`;
          el._muView = {...view};
          el._muMode = 'heatmap';
          el._muAutoY = false;
          el._muXyZoom = false;
          el._muHover = hover;
          el._muGeometry = {W, H, L, R, T, B};
          el._muField = {nx: field.nx, ny: field.ny, z0: field.z0, z1: field.z1,
            x0: field.x0, x1: field.x1, y0: field.y0, y1: field.y1, cells: field.nx * field.ny};
          const cardEl = el.querySelector('.mu-card');
          if (cardEl) { cardEl._muHover = hover; cardEl._muGeometry = el._muGeometry; cardEl._muField = el._muField; }
        }

        function draw() {
          const spec = model.get('spec') || {};
          titleEl.textContent = spec.title || 'Mu plot';
          const status = String(model.get('status') || 'ready');
          const stale = /^(stale|error)\b/i.test(status);
          statusEl.textContent = `${status} · ${interaction() === 'heatmap' ? 'field; hover cells' : interaction() === 'bars' ? 'no continuous zoom' : allowY() ? 'XY zoom' : 'X zoom'}`;
          statusEl.classList.toggle('mu-stale', stale);
          statusEl.setAttribute('aria-live', stale ? 'assertive' : 'polite');
          if (interaction() === 'heatmap') { drawField(spec); return; }
          const xt = ticks(view.x0, view.x1, tickCount(W - L - R, 4, 8));
          const yt = ticks(view.y0, view.y1, tickCount(H - T - B, 4, 7));
          const grid = [];
          for (const y of yt) {
            const py = sy(y);
            grid.push(`<line x1="${L}" y1="${py.toFixed(2)}" x2="${W - R}" y2="${py.toFixed(2)}" stroke="var(--mu-grid)" stroke-dasharray="2 5"/>`);
            grid.push(`<text x="${L - 8}" y="${(py + 3.5).toFixed(2)}" text-anchor="end" class="mu-tick">${esc(fmt(y))}</text>`);
          }
          for (const x of xt) {
            const px = sx(x);
            grid.push(`<text x="${px.toFixed(2)}" y="${H - B + 18}" text-anchor="middle" class="mu-tick">${esc(fmt(x))}</text>`);
          }
          grid.push(`<line x1="${L}" y1="${H - B}" x2="${W - R}" y2="${H - B}" stroke="var(--mu-axis)"/>`);
          grid.push(`<line x1="${L}" y1="${T}" x2="${L}" y2="${H - B}" stroke="var(--mu-axis)"/>`);
          grid.push(`<text x="${L}" y="${H - 8}" class="mu-axis-label">${esc(spec['x-label'] || 'x')}</text>`);
          grid.push(`<text x="13" y="${((T + H - B) / 2).toFixed(2)}" transform="rotate(-90 13 ${((T + H - B) / 2).toFixed(2)})" text-anchor="middle" class="mu-axis-label">${esc(spec['y-label'] || 'y')}</text>`);
          let transient = '';
          if (hover) {
            const hx = sx(hover.anchorX);
            transient = `<line x1="${hx.toFixed(2)}" y1="${T}" x2="${hx.toFixed(2)}" y2="${H - B}" stroke="var(--mu-muted)" stroke-dasharray="2 4" opacity=".55"/>`;
            if (hover.primary) {
              const px = hover.primary.x, py = hover.primary.y;
              transient += `<line x1="${L}" y1="${sy(py).toFixed(2)}" x2="${W - R}" y2="${sy(py).toFixed(2)}" stroke="var(--mu-muted)" stroke-dasharray="2 4" opacity=".55"/>`;
              hover.rows.forEach((item) => {
                if (item.y === null) return;
                transient += `<circle cx="${sx(item.x).toFixed(2)}" cy="${sy(item.y).toFixed(2)}" r="${item === hover.primary ? 5 : 3.5}" fill="none" stroke="var(--mu-ink)" stroke-width="1.5"/>`;
              });
            }
          }
          const selectedMark = selected?.row && selected.row.y !== null ? `<circle cx="${sx(selected.row.x).toFixed(2)}" cy="${sy(selected.row.y).toFixed(2)}" r="7" fill="none" stroke="var(--mu-accent)" stroke-width="2"/>` : '';
          svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
          svg.setAttribute('width', String(W));
          svg.setAttribute('height', String(H));
          svg.innerHTML = `<defs><clipPath id="${clipId}"><rect x="${L}" y="${T}" width="${W - L - R}" height="${H - T - B}"/></clipPath></defs><g class="mu-grid">${grid.join('')}</g><g class="mu-marks" clip-path="url(#${clipId})">${markParts()}</g><g class="mu-selection" clip-path="url(#${clipId})">${selectedMark}</g><g class="mu-transient" clip-path="url(#${clipId})">${transient}</g>`;
          legend.innerHTML = data.series.map((s, i) => `<span class="mu-key"><i style="background:${esc(color(i))}"></i>${esc(s.name)}</span>`).join('');
          if (!tableWrap.hidden) renderTable();
          el._muView = {...view};
          el._muMode = interaction();
          el._muAutoY = autoY;
          el._muXyZoom = xyZoom;
          el._muHover = hover;
          el._muGeometry = {W, H, L, R, T, B};
          el._muSeries = data.series.map((series) => ({name: series.name, xs: series._xs.slice()}));
          const cardEl = el.querySelector('.mu-card');
          if (cardEl) {
            cardEl._muHover = hover;
            cardEl._muGeometry = {W, H, L, R, T, B};
            cardEl._muSeries = el._muSeries;
          }
        }

        function renderTable() {
          const rows = data.rows;
          const fieldMode = interaction() === 'heatmap';
          const value = (r) => fieldMode ? (r.z === null ? 'missing' : (r.z ?? '')) : (r.y === null ? 'missing' : (r.y ?? ''));
          const body = rows.slice(0, 300).map((r, i) => `<tr data-row="${i}" class="${selected && selected.row === r ? 'sel' : ''}"><td>${esc(r.label)}</td><td>${esc(r.series)}</td><td>${esc(r.x ?? '')}</td><td>${esc(r.y ?? '')}</td><td>${esc(value(r))}</td></tr>`).join('');
          tableEl.innerHTML = `<table><caption>${rows.length} typed rows${rows.length > 300 ? ' (first 300 shown)' : ''}</caption><thead><tr><th>label</th><th>series</th><th>x</th><th>y</th><th>${fieldMode ? 'value' : 'y'}</th></tr></thead><tbody>${body}</tbody></table>`;
          tableEl.querySelectorAll('tr[data-row]').forEach((tr) => tr.addEventListener('click', () => {
            const row = data.rows[+tr.dataset.row];
            if (!row) return;
            selected = {row};
            emit('click', row);
            draw();
          }));
        }

        function lowerBound(xs, x) {
          let lo = 0, hi = xs.length;
          while (lo < hi) {
            const mid = (lo + hi) >> 1;
            if (xs[mid] < x) lo = mid + 1; else hi = mid;
          }
          return lo;
        }
        function upperBound(xs, x) {
          let lo = 0, hi = xs.length;
          while (lo < hi) {
            const mid = (lo + hi) >> 1;
            if (xs[mid] <= x) lo = mid + 1; else hi = mid;
          }
          return lo;
        }
        function nearestIndexInRange(xs, x, lo, hi) {
          if (lo > hi) return null;
          const at = Math.max(lo, Math.min(hi, lowerBound(xs, x)));
          if (at <= lo) return lo;
          if (at > hi) return hi;
          return (x - xs[at - 1] <= xs[at] - x) ? at - 1 : at;
        }
        function visibleRange(series, loX, hiX) {
          if (!series._xs || !series._xs.length) return null;
          const lo = lowerBound(series._xs, loX);
          const hi = upperBound(series._xs, hiX) - 1;
          return lo > hi ? null : {lo, hi};
        }
        function pointerPosition(event) {
          const rect = svg.getBoundingClientRect();
          return {
            mx: (event.clientX - rect.left) * W / Math.max(1, rect.width),
            my: (event.clientY - rect.top) * H / Math.max(1, rect.height),
          };
        }
        function insidePlot(pos) {
          return pos.mx >= L && pos.mx <= W - R && pos.my >= T && pos.my <= H - B;
        }
        function rowFor(series, point) {
          return point._row || {
            id: point.id ?? `${series.name}:${point.pi}`,
            label: point.label ?? point.id ?? `${series.name} ${point.pi + 1}`,
            series: series.name, x: point.x, y: point.y,
          };
        }
        function sameHover(left, right) {
          if (!left || !right || left.mode !== right.mode) return false;
          if (Math.abs(left.anchorX - right.anchorX) > 1e-12) return false;
          if (left.rows.length !== right.rows.length) return false;
          for (let i = 0; i < left.rows.length; i += 1) {
            const a = left.rows[i], b = right.rows[i];
            if (a.series !== b.series || a.x !== b.x || a.y !== b.y || a.exact !== b.exact) return false;
          }
          return true;
        }
        function nearestXHover(event, mode) {
          const pos = pointerPosition(event);
          if (!insidePlot(pos)) return null;
          const pointerX = view.x0 + (pos.mx - L) / Math.max(1, W - L - R) * (view.x1 - view.x0);
          const candidates = [];
          data.series.forEach((series) => {
            const range = visibleRange(series, view.x0, view.x1);
            if (!range) return;
            const index = nearestIndexInRange(series._xs, pointerX, range.lo, range.hi);
            if (index === null) return;
            candidates.push({series, index, x: series._xs[index], point: series._first[index]});
          });
          if (!candidates.length) return null;
          let anchor = candidates[0];
          for (const candidate of candidates.slice(1)) {
            const distance = Math.abs(candidate.x - pointerX);
            const bestDistance = Math.abs(anchor.x - pointerX);
            if (distance < bestDistance - 1e-12 ||
                (Math.abs(distance - bestDistance) <= 1e-12 && candidate.x < anchor.x)) {
              anchor = candidate;
            }
          }
          const anchorX = anchor.x;
          const rows = [];
          data.series.forEach((series) => {
            const range = visibleRange(series, view.x0, view.x1);
            if (!range) return;
            const index = nearestIndexInRange(series._xs, anchorX, range.lo, range.hi);
            if (index === null) return;
            const point = series._first[index];
            const row = rowFor(series, point);
            rows.push({...row, x: point.x, y: point.y,
              exact: Math.abs(point.x - anchorX) <= 1e-12,
              point, series: series.name});
          });
          if (!rows.length) return null;
          const primary = rows.find((row) => row.exact && row.y !== null) ||
                          rows.find((row) => row.y !== null) || null;
          return {mode, anchorX, rows, primary};
        }
        function nearestScatter(event) {
          const pos = pointerPosition(event);
          if (!insidePlot(pos)) return null;
          let best = null, bestDistance = 18;
          data.series.forEach((series) => {
            series.points.forEach((point) => {
              if (point.y === null || point.x < view.x0 || point.x > view.x1 ||
                  point.y < view.y0 || point.y > view.y1) return;
              const distance = Math.hypot(sx(point.x) - pos.mx, sy(point.y) - pos.my);
              if (distance < bestDistance - 1e-9 ||
                  (Math.abs(distance - bestDistance) <= 1e-9 &&
                   (!best || point.x < best.point.x ||
                    (point.x === best.point.x && point.pi < best.point.pi)))) {
                best = {series, point};
                bestDistance = distance;
              }
            });
          });
          if (!best && hover?.mode === 'scatter' && hover.primary) {
            const point = hover.primary.point;
            const distance = Math.hypot(sx(point.x) - pos.mx, sy(point.y) - pos.my);
            if (distance <= 26) best = {series: data.series.find((item) => item.name === hover.primary.series), point};
          }
          if (!best) return null;
          const row = {...rowFor(best.series, best.point), x: best.point.x,
            y: best.point.y, exact: true, point: best.point, series: best.series.name};
          return {mode: 'scatter', anchorX: best.point.x, rows: [row], primary: row};
        }
        function nearestField(event) {
          const pos = pointerPosition(event);
          if (!insidePlot(pos) || !data.field) return null;
          const field = data.field;
          const x = view.x0 + (pos.mx - L) / Math.max(1, W - L - R) * (view.x1 - view.x0);
          const y = view.y0 + (1 - (pos.my - T) / Math.max(1, H - T - B)) * (view.y1 - view.y0);
          const i = Math.max(0, Math.min(field.nx - 1, Math.floor((x - field.x0) / ((field.x1 - field.x0) / field.nx))));
          const j = Math.max(0, Math.min(field.ny - 1, Math.floor((y - field.y0) / ((field.y1 - field.y0) / field.ny))));
          const value = field.values[j * field.nx + i];
          const cellW = (field.x1 - field.x0) / field.nx;
          const cellH = (field.y1 - field.y0) / field.ny;
          const row = {id: `${i}:${j}`, label: `i=${i}, j=${j}`,
            series: (model.get('spec') || {}).title || 'field',
            x: field.x0 + (i + 0.5) * cellW, y: field.y0 + (j + 0.5) * cellH,
            z: value === null || value === undefined ? null : Number(value)};
          return {mode: 'heatmap', anchorX: row.x, rows: [row], primary: row};
        }
        function nearest(event) {
          const kind = interaction();
          if (kind === 'heatmap') return nearestField(event);
          if (kind === 'scatter') return nearestScatter(event);
          return nearestXHover(event, kind);
        }
        function updateTip() {
          if (!hover) { tip.style.display = 'none'; tip.textContent = ''; return; }
          const svgRect = svg.getBoundingClientRect();
          const plotRect = svg.parentElement.getBoundingClientRect();
          const anchorScreenX = svgRect.left - plotRect.left + sx(hover.anchorX) * svgRect.width / W;
          const primaryY = hover.primary ? sy(hover.primary.y) : (T + H - B) / 2;
          const anchorScreenY = svgRect.top - plotRect.top + primaryY * svgRect.height / H;
          if (hover.mode === 'heatmap') {
            const row = hover.primary;
            const label = data.field?.label || 'value';
            tip.textContent = [`x = ${fmt(row.x)}`, `y = ${fmt(row.y)}`,
              row.z === null ? `${label}: missing` : `${label}: ${fmt(row.z)}`].join('\n');
          } else {
            tip.textContent = [`x = ${fmt(hover.anchorX)}`].concat(hover.rows.map((row) => {
              const series = row.series || 'series';
              if (row.y === null) return `${series}: missing`;
              if (row.exact) return `${series}: ${fmt(row.y)}`;
              return `${series}: ${fmt(row.y)} (nearest x = ${fmt(row.x)})`;
            })).join('\n');
          }
          tip.style.left = `${Math.max(0, anchorScreenX + 12)}px`;
          tip.style.top = `${Math.max(0, anchorScreenY + 12)}px`;
          tip.style.display = 'block';
        }
        function setHover(next) {
          const changed = !sameHover(hover, next);
          hover = next;
          if (changed) {
            emit('hover', next?.primary || null, next ? {anchorX: next.anchorX, rows: next.rows.map((row) => ({
              series: row.series, x: row.x, y: row.y, exact: row.exact,
            }))} : {});
            draw();
          }
          updateTip();
        }
        let hoverFrame = null, pointerEvent = null;
        function scheduleHover(event) {
          pointerEvent = {clientX: event.clientX, clientY: event.clientY};
          if (hoverFrame !== null) return;
          hoverFrame = requestAnimationFrame(() => {
            hoverFrame = null;
            if (pointerEvent) setHover(nearest(pointerEvent));
          });
        }
        function reset() {
          view = {...full};
          applyY();
          selected = null; hover = null; drag = null;
          tip.style.display = 'none';
          emit('reset', null);
          draw();
        }

        function exportRows() {
          return data.rows.filter((row) => {
            const x = Number(row.x);
            if (!Number.isFinite(x) || x < view.x0 || x > view.x1) return false;
            if (!allowY()) return true;
            const y = Number(row.y);
            return Number.isFinite(y) && y >= view.y0 && y <= view.y1;
          });
        }

        function download(name, type, body) {
          const blob = new Blob([body], {type});
          const a = document.createElement('a');
          a.href = URL.createObjectURL(blob);
          a.download = name;
          a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 1000);
        }
        function csv() {
          const quote = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
          const fieldMode = interaction() === 'heatmap';
          const lines = [[...(fieldMode ? ['id', 'label', 'series', 'x', 'y', 'value'] : ['id', 'label', 'series', 'x', 'y'])].map(quote).join(',')];
          exportRows().forEach((r) => lines.push([...(fieldMode ? [r.id, r.label, r.series, r.x, r.y, r.z] : [r.id, r.label, r.series, r.x, r.y])].map(quote).join(',')));
          download('mu-plot.csv', 'text/csv;charset=utf-8', lines.join('\n') + '\n');
        }
        function json() {
          const spec = model.get('spec') || {};
          download('mu-plot.json', 'application/json', JSON.stringify({
            schema: spec.schema || 'soil.mu.plot.v1', title: spec.title, source: spec.source || null,
            kind: spec.kind, view: {...view}, field: data.field ? {nx: data.field.nx, ny: data.field.ny,
              x0: data.field.x0, x1: data.field.x1, y0: data.field.y0, y1: data.field.y1,
              z0: data.field.z0, z1: data.field.z1, label: data.field.label} : null,
            rows: exportRows(),
          }, null, 2) + '\n');
        }
        function svgExport() {
          const clone = svg.cloneNode(true);
          clone.querySelectorAll('.mu-transient').forEach((node) => node.remove());
          clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
          download('mu-plot.svg', 'image/svg+xml', new XMLSerializer().serializeToString(clone));
        }
        async function pngExport() {
          const clone = svg.cloneNode(true);
          clone.querySelectorAll('.mu-transient').forEach((node) => node.remove());
          clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
          const text = new XMLSerializer().serializeToString(clone);
          const image = new Image();
          const url = URL.createObjectURL(new Blob([text], {type: 'image/svg+xml'}));
          await new Promise((resolve, reject) => { image.onload = resolve; image.onerror = reject; image.src = url; });
          const canvas = document.createElement('canvas');
          canvas.width = W * 2; canvas.height = H * 2;
          const ctx = canvas.getContext('2d');
          ctx.fillStyle = getComputedStyle(el).getPropertyValue('--mu-bg').trim() || '#fff';
          ctx.fillRect(0, 0, canvas.width, canvas.height);
          ctx.scale(2, 2);
          ctx.drawImage(image, 0, 0, W, H);
          URL.revokeObjectURL(url);
          const a = document.createElement('a');
          a.href = canvas.toDataURL('image/png');
          a.download = 'mu-plot.png';
          a.click();
        }

        function zoomAt(anchorX, anchorY, factor) {
          if (!allowXZoom()) return false;
          const nextX = clampX(anchorX - (anchorX - view.x0) * factor, anchorX + (view.x1 - anchorX) * factor, anchorX);
          if (allowY()) {
            const nextY = clampY(anchorY - (anchorY - view.y0) * factor, anchorY + (view.y1 - anchorY) * factor, anchorY);
            view = {...view, ...nextX, ...nextY};
          } else {
            view = {...view, ...nextX};
          }
          applyY();
          hover = null; tip.style.display = 'none';
          draw();
          emit('zoom', null, {view: {...view}});
          return true;
        }
        function panBy(dx, dy = 0) {
          if (!allowPan()) return false;
          const nextX = clampX(view.x0 + dx, view.x1 + dx, (view.x0 + view.x1) / 2);
          if (allowY() && dy) {
            const nextY = clampY(view.y0 + dy, view.y1 + dy, (view.y0 + view.y1) / 2);
            view = {...view, ...nextX, ...nextY};
          } else {
            view = {...view, ...nextX};
          }
          applyY();
          hover = null; tip.style.display = 'none';
          draw();
          emit('pan', null, {view: {...view}});
          return true;
        }

        svg.addEventListener('pointermove', (event) => {
          if (drag) {
            const rect = svg.getBoundingClientRect();
            const dx = (event.clientX - drag.x) * (W / rect.width) / (W - L - R) * (drag.v.x1 - drag.v.x0);
            const nextX = clampX(drag.v.x0 - dx, drag.v.x1 - dx, (drag.v.x0 + drag.v.x1) / 2);
            if (allowY()) {
              const dy = (event.clientY - drag.y) * (H / rect.height) / (H - T - B) * (drag.v.y1 - drag.v.y0);
              const nextY = clampY(drag.v.y0 + dy, drag.v.y1 + dy, (drag.v.y0 + drag.v.y1) / 2);
              view = {...drag.v, ...nextX, ...nextY};
            } else {
              view = {...drag.v, ...nextX};
            }
            applyY();
            draw();
            return;
          }
          scheduleHover(event);
        });
        svg.addEventListener('pointerdown', (event) => {
          if (event.button !== 0) return;
          drag = allowPan() ? {x: event.clientX, y: event.clientY, v: {...view}} : null;
          if (drag) {
            hover = null;
            tip.style.display = 'none';
            svg.setPointerCapture(event.pointerId);
          }
        });
        svg.addEventListener('pointerup', (event) => {
          if (!drag) return;
          const moved = Math.hypot(event.clientX - drag.x, event.clientY - drag.y);
          drag = null;
          if (moved < 4) {
            const hit = nearest(event);
            if (hit?.primary) {
              selected = {row: hit.primary};
              emit('click', hit.primary);
              draw();
            }
          }
        });
        svg.addEventListener('click', (event) => {
          if (interaction() !== 'heatmap' && interaction() !== 'bars') return;
          const hit = nearest(event);
          if (!hit?.primary) return;
          selected = {row: hit.primary};
          emit('click', hit.primary);
          draw();
        });
        svg.addEventListener('pointerleave', () => {
          drag = null;
          if (hover) emit('hover', null);
          hover = null; tip.style.display = 'none'; draw();
        });
        svg.addEventListener('wheel', (event) => {
          if (!allowXZoom()) return; // Bars keep page scroll and have no continuous zoom.
          // Preserve page scroll for ordinary wheel/trackpad gestures. A
          // trackpad pinch arrives as ctrl+wheel; explicit ctrl/meta+wheel also zooms.
          if (!event.ctrlKey && !event.metaKey) return;
          event.preventDefault();
          const rect = svg.getBoundingClientRect();
          const mx = L + (event.clientX - rect.left) * W / rect.width;
          const my = T + (event.clientY - rect.top) * H / rect.height;
          const x = view.x0 + (mx - L) / (W - L - R) * (view.x1 - view.x0);
          const y = view.y0 + (1 - (my - T) / (H - T - B)) * (view.y1 - view.y0);
          zoomAt(x, y, event.deltaY < 0 ? 0.85 : 1.18);
        }, {passive: false});
        svg.addEventListener('keydown', (event) => {
          const dx = (view.x1 - view.x0) * 0.1, dy = (view.y1 - view.y0) * 0.1;
          if (event.key === 'Home' || event.key === '0') { event.preventDefault(); reset(); return; }
          if (event.key === 'Enter' && hover?.primary) { selected = {row: hover.primary}; emit('click', hover.primary); draw(); return; }
          if (event.key === 'Escape') { hover = null; selected = null; tip.style.display = 'none'; draw(); return; }
          if (!allowPan()) return;
          if (event.key === 'ArrowLeft') { event.preventDefault(); panBy(-dx); }
          else if (event.key === 'ArrowRight') { event.preventDefault(); panBy(dx); }
          else if (event.key === 'ArrowUp' && allowY()) { event.preventDefault(); panBy(0, -dy); }
          else if (event.key === 'ArrowDown' && allowY()) { event.preventDefault(); panBy(0, dy); }
          else if (event.key === '+' || event.key === '=') {
            event.preventDefault();
            const cx = (view.x0 + view.x1) / 2, cy = (view.y0 + view.y1) / 2;
            zoomAt(cx, cy, 0.85);
          } else if (event.key === '-') {
            event.preventDefault();
            const cx = (view.x0 + view.x1) / 2, cy = (view.y0 + view.y1) / 2;
            zoomAt(cx, cy, 1.18);
          }
        });

        menuBtn.addEventListener('click', (event) => {
          event.stopPropagation();
          const open = menu.hidden;
          menu.hidden = !open;
          menuBtn.setAttribute('aria-expanded', String(open));
        });
        document.addEventListener('click', () => { menu.hidden = true; menuBtn.setAttribute('aria-expanded', 'false'); });
        menu.addEventListener('click', (event) => {
          const act = event.target?.dataset?.act;
          if (!act) return;
          menu.hidden = true;
          menuBtn.setAttribute('aria-expanded', 'false');
          if (act === 'table') {
            tableWrap.hidden = !tableWrap.hidden;
            event.target.textContent = tableWrap.hidden ? 'Show table' : 'Hide table';
            if (!tableWrap.hidden) renderTable();
          } else if (act === 'csv') csv();
          else if (act === 'json') json();
          else if (act === 'svg') svgExport();
          else if (act === 'png') pngExport();
          else if (act === 'source') {
            const spec = model.get('spec') || {};
            sourceEl.hidden = !sourceEl.hidden;
            sourceEl.textContent = spec.source || 'soil.mu.plot.v1 · values computed in Soil; no external rows';
            event.target.textContent = sourceEl.hidden ? 'Show source' : 'Hide source';
          } else if (act === 'autoy') {
            autoY = !autoY;
            applyY();
            syncModeChrome();
            draw();
            emit('autoscale-y', null, {enabled: autoY, view: {...view}});
          } else if (act === 'xy') {
            xyZoom = !xyZoom;
            if (!xyZoom) { view.y0 = full.y0; view.y1 = full.y1; }
            syncModeChrome();
            draw();
            emit('xy-zoom', null, {enabled: xyZoom, view: {...view}});
          } else if (act === 'reset') reset();
        });
        syncModeChrome();
        model.on('change:spec', () => {
          data = normalize(model.get('spec') || {});
          full = {...data.bounds};
          view = {...full};
          autoY = false; xyZoom = false;
          selected = null; hover = null;
          syncControls((model.get('spec') || {}).controls || []);
          syncModeChrome();
          draw();
        });
        if (typeof ResizeObserver !== 'undefined') {
          const resizeObserver = new ResizeObserver(() => {
            hover = null;
            tip.style.display = 'none';
            draw();
          });
          resizeObserver.observe(svg);
        }
        model.set('status', 'ready');
        model.save_changes();
        syncControls((model.get('spec') || {}).controls || []);
        draw();
      }
    }
    """
    _css = r"""
    .mu-card{--mu-bg:var(--jp-layout-color0,#fbfbfd);--mu-panel:var(--jp-layout-color0,#fff);--mu-ink:var(--jp-ui-font-color0,#1b1b20);--mu-muted:var(--jp-ui-font-color2,#6b7280);--mu-line:var(--jp-border-color1,#e6e6eb);--mu-grid:var(--jp-border-color2,#e7e7ec);--mu-axis:var(--jp-border-color0,#c9c9d1);--mu-accent:var(--jp-brand-color1,#2563eb);--mu-tip:var(--jp-inverse-layout-color3,#18181b);--mu-tip-ink:var(--jp-layout-color0,#fafafa);color-scheme:light dark;color:var(--mu-ink);background:var(--mu-panel);border:1px solid var(--mu-line);border-radius:10px;overflow:hidden;width:100%;max-width:100%;box-sizing:border-box;font:13px/1.45 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
    .mu-head{display:flex;align-items:center;gap:8px;padding:9px 12px;border-bottom:1px solid var(--mu-line);position:relative}
    .mu-title{font-size:13.5px;font-weight:600;letter-spacing:-.01em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .mu-menu-btn{margin-left:auto;border:1px solid transparent;background:transparent;color:var(--mu-muted);border-radius:6px;font:16px/1 ui-sans-serif,system-ui;padding:2px 8px;cursor:pointer}
    .mu-menu-btn:hover{background:var(--mu-bg);color:var(--mu-ink);border-color:var(--mu-line)}
    .mu-menu{position:absolute;right:8px;top:38px;z-index:8;min-width:150px;padding:4px;border:1px solid var(--mu-line);border-radius:8px;background:var(--mu-panel);box-shadow:0 8px 24px rgba(0,0,0,.12)}
    .mu-menu button{display:block;width:100%;text-align:left;border:0;background:transparent;color:var(--mu-ink);border-radius:5px;padding:6px 8px;font:12px/1.2 ui-sans-serif,system-ui;cursor:pointer}
    .mu-menu button[hidden]{display:none}
    .mu-menu button:hover{background:var(--mu-bg)}
    .mu-controls{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px 14px;padding:9px 12px;border-bottom:1px solid var(--mu-line);background:var(--mu-bg)}
    .mu-controls[hidden]{display:none}
    .mu-control{min-width:0}.mu-control label{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin-bottom:3px;color:var(--mu-muted);font-size:10.5px}
    .mu-control-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.mu-control-value{color:var(--mu-ink);font:10.5px/1.2 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:nowrap}
    .mu-control input[type=range]{width:100%;accent-color:var(--mu-accent);margin:2px 0}
    .mu-control input[type=number],.mu-control input[type=text]{width:100%;box-sizing:border-box;border:1px solid var(--mu-line);border-radius:5px;background:var(--mu-panel);color:var(--mu-ink);padding:4px 6px;font:11px/1.2 ui-monospace,SFMono-Regular,Menlo,monospace}
    .mu-plot{position:relative;background:var(--mu-bg);padding:6px 6px 0;min-height:160px}
    .mu-plot svg{display:block;width:100%;height:auto;max-width:100%;touch-action:pan-y;outline:none}
    .mu-plot svg:focus-visible{box-shadow:inset 0 0 0 2px var(--mu-accent);border-radius:4px}
    .mu-tick{font-size:10.5px;fill:var(--mu-muted)}.mu-axis-label{font-size:10.5px;fill:var(--mu-muted)}
    .mu-legend{display:flex;flex-wrap:wrap;justify-content:center;gap:6px 16px;padding:0 12px 10px;color:var(--mu-muted);font-size:11px}
    .mu-key{display:inline-flex;align-items:center;gap:5px}.mu-key i{display:inline-block;width:9px;height:9px;border-radius:2px}
    .mu-tip{display:none;position:absolute;z-index:4;max-width:240px;padding:4px 7px;border:1px solid var(--mu-line);border-radius:5px;background:var(--mu-tip);color:var(--mu-tip-ink);font:11px/1.35 ui-monospace,SFMono-Regular,Menlo,monospace;pointer-events:none;white-space:pre}
    .mu-table-wrap{max-height:240px;overflow:auto;border-top:1px solid var(--mu-line);padding:8px 12px}
    .mu-table table{border-collapse:collapse;width:100%;font-size:11px}.mu-table caption{caption-side:top;text-align:left;color:var(--mu-muted);font-size:10.5px;padding-bottom:4px}.mu-table th,.mu-table td{border-bottom:1px solid var(--mu-grid);padding:3px 5px;text-align:left;white-space:nowrap}.mu-table tr{cursor:pointer}.mu-table tr.sel{background:color-mix(in srgb,var(--mu-accent) 14%,transparent)}
    .mu-source{border-top:1px solid var(--mu-line);padding:7px 12px;color:var(--mu-muted);font:11px/1.35 ui-monospace,SFMono-Regular,Menlo,monospace}
    .mu-status{position:absolute;left:-9999px;width:1px;height:1px;overflow:hidden}
    .mu-status.mu-stale{position:static;display:block;width:auto;height:auto;overflow:visible;border-top:1px solid var(--mu-line);padding:7px 12px;color:var(--mu-ink);background:color-mix(in srgb,var(--mu-accent) 9%,var(--mu-panel));font:11px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace}
    @media(max-width:520px){.mu-head{padding:7px 9px}.mu-title{font-size:12.5px}.mu-controls{grid-template-columns:1fr;gap:6px;padding:7px 9px}.mu-plot{padding:4px 2px 0}.mu-legend{gap:4px 10px;font-size:10px;padding:0 8px 8px}.mu-menu{right:4px}.mu-table-wrap{padding:6px 8px}}
    @media(max-width:340px){.mu-title{font-size:12px}.mu-menu-btn{padding:2px 5px}.mu-legend{font-size:9.5px}}
    """
    spec = traitlets.Dict(default_value={}).tag(sync=True)
    selected = traitlets.Dict(default_value={}).tag(sync=True)
    last_event = traitlets.Dict(default_value={}).tag(sync=True)
    status = traitlets.Unicode("starting").tag(sync=True)

    def __init__(self, spec=None, **kwargs):
        super().__init__(spec=spec or {}, **kwargs)

    @property
    def renderer_version(self) -> str:
        return MU_RENDERER_VERSION
