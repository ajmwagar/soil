#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Versioned Mu/Present gallery renderer.

Adapted from the existing Journals Present Comm renderer. It consumes a typed
``soil.mu.plot.v1`` spec produced by Soil, renders a Mu card/frame with axes,
legends, linked table, hover, click selection, zoom/pan/reset/export. It does not
compute values and does not hand-code per-example SVG.
"""
import anywidget
import traitlets

MU_RENDERER_VERSION = "0.2.0"


class MuPresent(anywidget.AnyWidget):
    _esm = r"""
    export default {
      render({ model, el }) {
        el.innerHTML = `<div class="mu-card">
          <div class="mu-bar"><strong class="mu-title"></strong><span class="mu-mode"></span>
            <span class="mu-actions"><button data-a="reset">Reset</button><button data-a="export">Export SVG</button></span></div>
          <div class="mu-body"><div class="mu-plot"><svg role="img" aria-label="Mu plot"></svg><div class="mu-tip"></div></div>
          <div class="mu-side"><div class="mu-meta"></div><div class="mu-table"></div></div></div>
          <div class="mu-foot"><span class="mu-status"></span><span class="mu-help">wheel: zoom · drag: pan · hover: value · click: select</span></div>
        </div>`;
        const spec = () => model.get('spec') || {};
        const svg = el.querySelector('svg'), tip = el.querySelector('.mu-tip');
        const table = el.querySelector('.mu-table'), meta = el.querySelector('.mu-meta');
        const status = el.querySelector('.mu-status');
        let view = {scale: 1, tx: 0, ty: 0, drag: null, selected: null, hover: null};
        const W = 680, H = 300, L = 52, R = 16, T = 22, B = 44;
        svg.setAttribute('width', String(W)); svg.setAttribute('height', String(H));
        const xmin = (s) => Math.min(...s.series.flatMap(q => q.points.map(p => +p.x)), 0);
        const xmax = (s) => Math.max(...s.series.flatMap(q => q.points.map(p => +p.x)), 1);
        const ymin = (s) => Math.min(...s.series.flatMap(q => q.points.map(p => +p.y)), 0);
        const ymax = (s) => Math.max(...s.series.flatMap(q => q.points.map(p => +p.y)), 1);
        const sx = (s, x) => L + (W-L-R) * ((+x - xmin(s)) / (xmax(s)-xmin(s) || 1));
        const sy = (s, y) => T + (H-T-B) * (1 - ((+y - ymin(s)) / (ymax(s)-ymin(s) || 1)));
        const color = (i) => ['#2563eb','#dc2626','#059669','#7c3aed','#ea580c'][i%5];
        function draw() {
          const s = spec();
          el.querySelector('.mu-title').textContent = s.title || 'Mu plot';
          el.querySelector('.mu-mode').textContent = (s.kind || 'plot') + ' · ' + (s['x-label']||'x') + ' / ' + (s['y-label']||'y');
          meta.innerHTML = `<b>frame</b> ${s.kind||''}<br><b>series</b> ${(s.series||[]).length}<br><b>selection</b> ${view.selected ?? '—'}`;
          const g = [];
          g.push(`<rect width="${W}" height="${H}" fill="#fbfcff"/>`);
          for (let j=0;j<=4;j++) { const y=T+(H-T-B)*j/4; g.push(`<line x1="${L}" y1="${y}" x2="${W-R}" y2="${y}" stroke="#e5e7eb"/>`); }
          for (let j=0;j<=4;j++) { const x=L+(W-L-R)*j/4; g.push(`<line x1="${x}" y1="${T}" x2="${x}" y2="${H-B}" stroke="#eef2f7"/>`); }
          g.push(`<line x1="${L}" y1="${H-B}" x2="${W-R}" y2="${H-B}" stroke="#64748b"/>`);
          g.push(`<line x1="${L}" y1="${T}" x2="${L}" y2="${H-B}" stroke="#64748b"/>`);
          g.push(`<text x="${L}" y="${H-14}" font-size="11" fill="#475569">${s['x-label']||'x'}</text>`);
          g.push(`<text x="8" y="${T+10}" font-size="11" fill="#475569">${s['y-label']||'y'}</text>`);
          (s.series||[]).forEach((ser,i)=>{
            const pts = (ser.points||[]).map(p=>[sx(s,p.x),sy(s,p.y)]);
            if (s.kind==='bars' || s.kind==='histogram') {
              const bw = Math.max(3,(W-L-R)/(pts.length||1)*0.6);
              pts.forEach((p,j)=>g.push(`<rect data-i="${j}" data-s="${i}" x="${p[0]-bw/2}" y="${p[1]}" width="${bw}" height="${H-B-p[1]}" fill="${color(i)}" opacity=".82"/>`));
            } else {
              if (pts.length>1) g.push(`<polyline fill="none" stroke="${color(i)}" stroke-width="2" points="${pts.map(p=>p.join(',')).join(' ')}"/>`);
              pts.forEach((p,j)=>g.push(`<circle data-i="${j}" data-s="${i}" cx="${p[0]}" cy="${p[1]}" r="${s.kind==='scatter'?5:2.5}" fill="${color(i)}"/>`));
            }
            if (s.legend!==false) g.push(`<rect x="${W-R-120}" y="${T+8+i*18}" width="10" height="10" fill="${color(i)}"/><text x="${W-R-104}" y="${T+17+i*18}" font-size="11">${ser.name||('series '+(i+1))}</text>`);
          });
          g.push(`<g class="mu-selection"></g>`);
          svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
          svg.innerHTML = g.join('');
          renderTable(s);
          status.textContent = model.get('status') || 'ready';
        }
        function renderTable(s) {
          const rows = s.table || [];
          table.innerHTML = `<table><thead><tr><th>label</th><th>x</th><th>y</th></tr></thead><tbody>${rows.map((r,i)=>`<tr data-row="${i}" class="${view.selected===i?'sel':''}"><td>${r.label||i}</td><td>${r.x??''}</td><td>${r.y??''}</td></tr>`).join('')}</tbody></table>`;
          table.querySelectorAll('tr[data-row]').forEach(tr=>tr.addEventListener('click',()=>{ view.selected=Number(tr.dataset.row); selectPoint(view.selected); draw(); }));
        }
        function selectPoint(i) {
          const s=spec(); const row=(s.table||[])[i];
          model.set('selected', row ? Object.assign({index:i}, row) : null);
          model.set('last_event',{schema:'mu.present.event.v1',kind:'click',index:i,label:row?.label,ts:Date.now()});
          model.save_changes();
          meta.innerHTML = `<b>selected</b> ${row?.label ?? i}<br><b>x</b> ${row?.x ?? ''}<br><b>y</b> ${row?.y ?? ''}`;
        }
        function nearest(e) {
          const s=spec(), rect=svg.getBoundingClientRect(), mx=(e.clientX-rect.left)*W/rect.width, my=(e.clientY-rect.top)*H/rect.height;
          let best=null, dist=18;
          (s.series||[]).forEach(ser=>(ser.points||[]).forEach((p,i)=>{const d=Math.hypot(sx(s,p.x)-mx,sy(s,p.y)-my); if(d<dist){dist=d;best={index:i,row:(s.table||[])[i],p};}}));
          return best;
        }
        svg.addEventListener('mousemove',e=>{ const b=nearest(e); if(!b){tip.style.display='none';return;} tip.style.display='block'; tip.style.left=(e.clientX-el.getBoundingClientRect().left+12)+'px'; tip.style.top=(e.clientY-el.getBoundingClientRect().top+12)+'px'; tip.textContent=(b.row?.label||'point')+' · x='+b.p.x+' y='+b.p.y; model.set('last_event',{schema:'mu.present.event.v1',kind:'hover',index:b.index,label:b.row?.label,ts:Date.now()}); model.save_changes(); });
        svg.addEventListener('click',e=>{ const b=nearest(e); if(b) selectPoint(b.index); });
        svg.addEventListener('wheel',e=>{ e.preventDefault(); view.scale=Math.max(.5,Math.min(4,view.scale*(e.deltaY<0?1.15:.87))); draw(); },{passive:false});
        svg.addEventListener('mousedown',e=>{ view.drag={x:e.clientX,y:e.clientY,tx:view.tx,ty:view.ty}; });
        svg.addEventListener('mousemove',e=>{ if(view.drag){ view.tx=view.drag.tx+(e.clientX-view.drag.x); view.ty=view.drag.ty+(e.clientY-view.drag.y); draw(); }});
        svg.addEventListener('mouseup',()=>view.drag=null);
        svg.addEventListener('mouseleave',()=>{view.drag=null;tip.style.display='none';});
        el.querySelector('[data-a=reset]').addEventListener('click',()=>{view={scale:1,tx:0,ty:0,drag:null,selected:null,hover:null};draw();});
        el.querySelector('[data-a=export]').addEventListener('click',()=>{ const blob=new Blob([svg.outerHTML],{type:'image/svg+xml'}); const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download='mu-plot.svg'; a.click(); setTimeout(()=>URL.revokeObjectURL(a.href),1000); });
        model.on('change:spec',draw); draw();
        model.set('status','ready'); model.save_changes();
      }
    }
    """
    _css = r"""
    .mu-card{border:1px solid #dbe3ef;border-radius:10px;background:#fff;font:13px system-ui,sans-serif;overflow:hidden;max-width:980px}
    .mu-bar{display:flex;gap:10px;align-items:baseline;padding:9px 12px;background:#f6f8fc;border-bottom:1px solid #e3e9f2}
    .mu-title{font-size:15px}.mu-mode{color:#64748b;font-size:11px}.mu-actions{margin-left:auto;display:flex;gap:6px}
    .mu-actions button{border:1px solid #cbd5e1;background:#fff;border-radius:5px;padding:2px 7px;cursor:pointer;font-size:11px}
    .mu-body{display:flex;gap:8px;padding:8px}.mu-plot{position:relative;flex:1;min-width:0}.mu-plot svg{display:block;width:100%;height:auto}
    .mu-side{width:250px;max-height:300px;overflow:auto;border-left:1px solid #eef2f7;padding-left:8px}.mu-meta{color:#475569;margin-bottom:6px;line-height:1.5}
    .mu-table table{border-collapse:collapse;width:100%;font-size:11px}.mu-table th,.mu-table td{border-bottom:1px solid #eef2f7;padding:2px 4px;text-align:left}.mu-table tr{cursor:pointer}.mu-table tr.sel{background:#dbeafe}
    .mu-tip{display:none;position:absolute;background:#111827;color:#fff;padding:4px 6px;border-radius:4px;font-size:11px;pointer-events:none;z-index:3}
    .mu-foot{display:flex;justify-content:space-between;padding:5px 12px;border-top:1px solid #eef2f7;color:#64748b;font-size:10px}
    """
    spec = traitlets.Dict(default_value={}).tag(sync=True)
    selected = traitlets.Dict(default_value={}).tag(sync=True)
    last_event = traitlets.Dict(default_value={}).tag(sync=True)
    status = traitlets.Unicode("starting").tag(sync=True)
