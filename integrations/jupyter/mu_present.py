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

MU_RENDERER_VERSION = "0.3.0"


class MuPresent(anywidget.AnyWidget):
    _esm = r"""
    const COLORS = ['#2f6fed','#d97706','#0f766e','#7c3aed','#be123c','#0891b2'];
    const W = 720, H = 330, L = 54, R = 18, T = 18, B = 52;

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
    function normalize(raw) {
      const series = (raw.series || []).map((s, si) => ({
        name: s.name || `series ${si + 1}`,
        color: s.color || COLORS[si % COLORS.length],
        kind: s.kind || raw.kind || 'line',
        points: (s.points || []).map((p, pi) => {
          const o = Array.isArray(p) ? {x: p[0], y: p[1]} : (p || {});
          return {
            x: num(o.x), y: num(o.y), pi,
            id: o.id ?? null, label: o.label ?? null,
          };
        }),
      }));
      let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
      for (const s of series) for (const p of s.points) {
        x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x);
        y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y);
      }
      if (!Number.isFinite(x0)) { x0 = 0; x1 = 1; y0 = 0; y1 = 1; }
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
        series.forEach((s) => s.points.forEach((p, i) => rows.push({
          id: p.id ?? `${s.name}:${p.pi}`, label: p.label ?? p.id ?? `${s.name} ${p.pi + 1}`,
          series: s.name, x: p.x, y: p.y, _si: series.indexOf(s), _pi: p.pi,
        })));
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
              <button role="menuitem" data-act="reset" type="button">Reset view</button>
            </div>
          </div>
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
        const statusEl = el.querySelector('.mu-status');
        let selected = null, hover = null, drag = null;
        let data = normalize(model.get('spec') || {});
        let view = {...data.bounds};

        const color = (i) => data.series[i]?.color || COLORS[i % COLORS.length];
        const sx = (x) => L + (x - view.x0) / (view.x1 - view.x0 || 1) * (W - L - R);
        const sy = (y) => T + (1 - (y - view.y0) / (view.y1 - view.y0 || 1)) * (H - T - B);

        function emit(kind, row, extra = {}) {
          const event = {
            schema: 'mu.present.event.v1', kind,
            id: row?.id ?? null, label: row?.label ?? null,
            series: row?.series ?? null, x: row?.x ?? null, y: row?.y ?? null,
            ts: Date.now(), ...extra,
          };
          model.set('last_event', event);
          model.save_changes();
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
                const x = sx(p.x), y = sy(p.y);
                const top = Math.min(y, baseY), height = Math.max(1, Math.abs(baseY - y));
                parts.push(`<rect x="${(x - bw / 2).toFixed(2)}" y="${top.toFixed(2)}" width="${bw.toFixed(2)}" height="${height.toFixed(2)}" rx="2" fill="${esc(c)}"><title>${esc(p.label ?? p.id ?? '')}</title></rect>`);
              });
              return;
            }
            if (/scatter|point/.test(String(s.kind).toLowerCase())) {
              pts.forEach((p) => parts.push(`<circle cx="${sx(p.x).toFixed(2)}" cy="${sy(p.y).toFixed(2)}" r="3.4" fill="${esc(c)}"><title>${esc(p.label ?? p.id ?? '')}</title></circle>`));
              return;
            }
            const d = pts.map((p, i) => `${i ? 'L' : 'M'}${sx(p.x).toFixed(2)} ${sy(p.y).toFixed(2)}`).join(' ');
            if (d) parts.push(`<path d="${d}" fill="none" stroke="${esc(c)}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`);
          });
          return parts.join('');
        }

        function draw() {
          const spec = model.get('spec') || {};
          titleEl.textContent = spec.title || 'Mu plot';
          statusEl.textContent = model.get('status') || 'ready';
          const xt = ticks(view.x0, view.x1, 6);
          const yt = ticks(view.y0, view.y1, 5);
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
          grid.push(`<text x="10" y="${T + 8}" class="mu-axis-label">${esc(spec['y-label'] || 'y')}</text>`);
          let transient = '';
          if (hover?.row) {
            const hx = sx(hover.row.x), hy = sy(hover.row.y);
            transient = `<line x1="${hx.toFixed(2)}" y1="${T}" x2="${hx.toFixed(2)}" y2="${H - B}" stroke="var(--mu-muted)" stroke-dasharray="2 4" opacity=".5"/><line x1="${L}" y1="${hy.toFixed(2)}" x2="${W - R}" y2="${hy.toFixed(2)}" stroke="var(--mu-muted)" stroke-dasharray="2 4" opacity=".5"/><circle cx="${hx.toFixed(2)}" cy="${hy.toFixed(2)}" r="5" fill="none" stroke="var(--mu-ink)" stroke-width="1.5"/>`;
          }
          const selectedMark = selected?.row ? `<circle cx="${sx(selected.row.x).toFixed(2)}" cy="${sy(selected.row.y).toFixed(2)}" r="7" fill="none" stroke="var(--mu-accent)" stroke-width="2"/>` : '';
          svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
          svg.setAttribute('width', String(W));
          svg.setAttribute('height', String(H));
          svg.innerHTML = `<g class="mu-grid">${grid.join('')}</g><g class="mu-marks">${markParts()}</g><g class="mu-selection">${selectedMark}</g><g class="mu-transient">${transient}</g>`;
          legend.innerHTML = data.series.map((s, i) => `<span class="mu-key"><i style="background:${esc(color(i))}"></i>${esc(s.name)}</span>`).join('');
          if (!tableWrap.hidden) renderTable();
        }

        function renderTable() {
          const rows = data.rows;
          const body = rows.slice(0, 300).map((r, i) => `<tr data-row="${i}" class="${selected && selected.row === r ? 'sel' : ''}"><td>${esc(r.label)}</td><td>${esc(r.series)}</td><td>${esc(r.x ?? '')}</td><td>${esc(r.y ?? '')}</td></tr>`).join('');
          tableEl.innerHTML = `<table><caption>${rows.length} typed rows${rows.length > 300 ? ' (first 300 shown)' : ''}</caption><thead><tr><th>label</th><th>series</th><th>x</th><th>y</th></tr></thead><tbody>${body}</tbody></table>`;
          tableEl.querySelectorAll('tr[data-row]').forEach((tr) => tr.addEventListener('click', () => {
            const row = data.rows[+tr.dataset.row];
            if (!row) return;
            selected = {row};
            emit('click', row);
            draw();
          }));
        }

        function nearest(event) {
          const rect = svg.getBoundingClientRect();
          const mx = (event.clientX - rect.left) * W / rect.width;
          const my = (event.clientY - rect.top) * H / rect.height;
          let best = null, dist = 18;
          data.series.forEach((s, si) => s.points.forEach((p, pi) => {
            const d = Math.hypot(sx(p.x) - mx, sy(p.y) - my);
            if (d < dist) {
              dist = d;
              const row = data.rows.find((r) => r._si === si && r._pi === pi) || {
                id: p.id ?? `${s.name}:${pi}`, label: p.label ?? p.id ?? `${s.name} ${pi + 1}`,
                series: s.name, x: p.x, y: p.y,
              };
              best = {row, screen: {x: sx(p.x), y: sy(p.y)}, px: mx, py: my};
            }
          }));
          return best;
        }

        function reset() {
          view = {...data.bounds};
          selected = null; hover = null; drag = null;
          tip.style.display = 'none';
          emit('reset', null);
          draw();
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
          const lines = [['id', 'label', 'series', 'x', 'y'].map(quote).join(',')];
          data.rows.forEach((r) => lines.push([r.id, r.label, r.series, r.x, r.y].map(quote).join(',')));
          download('mu-plot.csv', 'text/csv;charset=utf-8', lines.join('\n') + '\n');
        }
        function json() {
          const spec = model.get('spec') || {};
          download('mu-plot.json', 'application/json', JSON.stringify({
            schema: spec.schema || 'soil.mu.plot.v1', title: spec.title, source: spec.source || null,
            kind: spec.kind, rows: data.rows,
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

        svg.addEventListener('pointermove', (event) => {
          if (drag) {
            const rect = svg.getBoundingClientRect();
            const dx = (event.clientX - drag.x) * (W / rect.width) / (W - L - R) * (drag.v.x1 - drag.v.x0);
            const dy = (event.clientY - drag.y) * (H / rect.height) / (H - T - B) * (drag.v.y1 - drag.v.y0);
            view = {x0: drag.v.x0 - dx, x1: drag.v.x1 - dx, y0: drag.v.y0 + dy, y1: drag.v.y1 + dy};
            draw();
            return;
          }
          hover = nearest(event);
          if (hover) {
            tip.style.display = 'block';
            tip.style.left = `${hover.screen.x + 12}px`;
            tip.style.top = `${hover.screen.y + 12}px`;
            tip.textContent = `${hover.row.label} · ${fmt(hover.row.x)}, ${fmt(hover.row.y)}`;
            emit('hover', hover.row);
          } else {
            tip.style.display = 'none';
          }
          draw();
        });
        svg.addEventListener('pointerdown', (event) => {
          if (event.button !== 0) return;
          drag = {x: event.clientX, y: event.clientY, v: {...view}};
          svg.setPointerCapture(event.pointerId);
        });
        svg.addEventListener('pointerup', (event) => {
          if (!drag) return;
          const moved = Math.hypot(event.clientX - drag.x, event.clientY - drag.y);
          drag = null;
          if (moved < 4) {
            const hit = nearest(event);
            if (hit) {
              selected = {row: hit.row};
              emit('click', hit.row);
              draw();
            }
          }
        });
        svg.addEventListener('pointerleave', () => {
          drag = null; hover = null; tip.style.display = 'none'; draw();
        });
        svg.addEventListener('wheel', (event) => {
          event.preventDefault();
          const rect = svg.getBoundingClientRect();
          const mx = L + (event.clientX - rect.left) * W / rect.width;
          const my = T + (event.clientY - rect.top) * H / rect.height;
          const x = view.x0 + (mx - L) / (W - L - R) * (view.x1 - view.x0);
          const y = view.y0 + (1 - (my - T) / (H - T - B)) * (view.y1 - view.y0);
          const factor = event.deltaY < 0 ? 0.85 : 1.18;
          view = {x0: x - (x - view.x0) * factor, x1: x + (view.x1 - x) * factor, y0: y - (y - view.y0) * factor, y1: y + (view.y1 - y) * factor};
          draw();
          emit('zoom', null, {view});
        }, {passive: false});
        svg.addEventListener('keydown', (event) => {
          const dx = (view.x1 - view.x0) * 0.1, dy = (view.y1 - view.y0) * 0.1;
          if (event.key === 'ArrowLeft') { event.preventDefault(); view = {...view, x0: view.x0 - dx, x1: view.x1 - dx}; draw(); }
          else if (event.key === 'ArrowRight') { event.preventDefault(); view = {...view, x0: view.x0 + dx, x1: view.x1 + dx}; draw(); }
          else if (event.key === 'ArrowUp') { event.preventDefault(); view = {...view, y0: view.y0 - dy, y1: view.y1 - dy}; draw(); }
          else if (event.key === 'ArrowDown') { event.preventDefault(); view = {...view, y0: view.y0 + dy, y1: view.y1 + dy}; draw(); }
          else if (event.key === '+' || event.key === '=') { event.preventDefault(); const cx = (view.x0 + view.x1) / 2, cy = (view.y0 + view.y1) / 2; view = {x0: cx - (cx - view.x0) * 0.85, x1: cx + (view.x1 - cx) * 0.85, y0: cy - (cy - view.y0) * 0.85, y1: cy + (view.y1 - cy) * 0.85}; draw(); }
          else if (event.key === '-') { event.preventDefault(); const cx = (view.x0 + view.x1) / 2, cy = (view.y0 + view.y1) / 2; view = {x0: cx - (cx - view.x0) * 1.18, x1: cx + (view.x1 - cx) * 1.18, y0: cy - (cy - view.y0) * 1.18, y1: cy + (view.y1 - cy) * 1.18}; draw(); }
          else if (event.key === 'Enter' && hover?.row) { selected = {row: hover.row}; emit('click', hover.row); draw(); }
          else if (event.key === 'Home' || event.key === '0') { event.preventDefault(); reset(); }
          else if (event.key === 'Escape') { hover = null; selected = null; tip.style.display = 'none'; draw(); }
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
          } else if (act === 'reset') reset();
        });
        svg.setAttribute('aria-label', `${(model.get('spec') || {}).title || 'Mu plot'}; SVG marks; arrow keys pan, plus and minus zoom, Home resets`);
        model.on('change:spec', () => {
          data = normalize(model.get('spec') || {});
          view = {...data.bounds};
          selected = null; hover = null;
          draw();
        });
        draw();
        model.set('status', 'ready');
        model.save_changes();
      }
    }
    """
    _css = r"""
    .mu-card{--mu-bg:#fbfbfd;--mu-panel:#fff;--mu-ink:#1b1b20;--mu-muted:#6b7280;--mu-line:#e6e6eb;--mu-grid:#e7e7ec;--mu-axis:#c9c9d1;--mu-accent:#2563eb;--mu-tip:#18181b;--mu-tip-ink:#fafafa;color-scheme:light dark;color:var(--mu-ink);background:var(--mu-panel);border:1px solid var(--mu-line);border-radius:10px;overflow:hidden;width:100%;max-width:100%;box-sizing:border-box;font:13px/1.45 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
    @media(prefers-color-scheme:dark){.mu-card{--mu-bg:#151518;--mu-panel:#1c1c21;--mu-ink:#ededf0;--mu-muted:#a1a1aa;--mu-line:#303038;--mu-grid:#292930;--mu-axis:#4a4a54;--mu-accent:#8ab4ff;--mu-tip:#f4f4f5;--mu-tip-ink:#18181b}}
    .mu-head{display:flex;align-items:center;gap:8px;padding:9px 12px;border-bottom:1px solid var(--mu-line);position:relative}
    .mu-title{font-size:13.5px;font-weight:600;letter-spacing:-.01em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .mu-menu-btn{margin-left:auto;border:1px solid transparent;background:transparent;color:var(--mu-muted);border-radius:6px;font:16px/1 ui-sans-serif,system-ui;padding:2px 8px;cursor:pointer}
    .mu-menu-btn:hover{background:var(--mu-bg);color:var(--mu-ink);border-color:var(--mu-line)}
    .mu-menu{position:absolute;right:8px;top:38px;z-index:8;min-width:150px;padding:4px;border:1px solid var(--mu-line);border-radius:8px;background:var(--mu-panel);box-shadow:0 8px 24px rgba(0,0,0,.12)}
    .mu-menu button{display:block;width:100%;text-align:left;border:0;background:transparent;color:var(--mu-ink);border-radius:5px;padding:6px 8px;font:12px/1.2 ui-sans-serif,system-ui;cursor:pointer}
    .mu-menu button:hover{background:var(--mu-bg)}
    .mu-plot{position:relative;background:var(--mu-bg);padding:6px 6px 0;min-height:160px}
    .mu-plot svg{display:block;width:100%;height:auto;max-width:100%;touch-action:none;outline:none}
    .mu-plot svg:focus-visible{box-shadow:inset 0 0 0 2px var(--mu-accent);border-radius:4px}
    .mu-tick{font-size:10.5px;fill:var(--mu-muted)}.mu-axis-label{font-size:10.5px;fill:var(--mu-muted)}
    .mu-legend{display:flex;flex-wrap:wrap;justify-content:center;gap:6px 16px;padding:0 12px 10px;color:var(--mu-muted);font-size:11px}
    .mu-key{display:inline-flex;align-items:center;gap:5px}.mu-key i{display:inline-block;width:9px;height:9px;border-radius:2px}
    .mu-tip{display:none;position:absolute;z-index:4;max-width:240px;padding:4px 7px;border:1px solid var(--mu-line);border-radius:5px;background:var(--mu-tip);color:var(--mu-tip-ink);font:11px/1.35 ui-monospace,SFMono-Regular,Menlo,monospace;pointer-events:none;white-space:pre}
    .mu-table-wrap{max-height:240px;overflow:auto;border-top:1px solid var(--mu-line);padding:8px 12px}
    .mu-table table{border-collapse:collapse;width:100%;font-size:11px}.mu-table caption{caption-side:top;text-align:left;color:var(--mu-muted);font-size:10.5px;padding-bottom:4px}.mu-table th,.mu-table td{border-bottom:1px solid var(--mu-grid);padding:3px 5px;text-align:left;white-space:nowrap}.mu-table tr{cursor:pointer}.mu-table tr.sel{background:color-mix(in srgb,var(--mu-accent) 14%,transparent)}
    .mu-source{border-top:1px solid var(--mu-line);padding:7px 12px;color:var(--mu-muted);font:11px/1.35 ui-monospace,SFMono-Regular,Menlo,monospace}
    .mu-status{position:absolute;left:-9999px;width:1px;height:1px;overflow:hidden}
    @media(max-width:520px){.mu-head{padding:7px 9px}.mu-title{font-size:12.5px}.mu-plot{padding:4px 2px 0}.mu-legend{gap:4px 10px;font-size:10px;padding:0 8px 8px}.mu-menu{right:4px}.mu-table-wrap{padding:6px 8px}}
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
