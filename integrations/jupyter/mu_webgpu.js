// Reusable Mu Present WebGPU plot mount.
// Contract: soil.mu.plot.v1. This module owns browser GPU presentation and
// pointer events only; Soil owns the typed spec and computation.
const STYLE = `
.mu-webgpu{font:13px/1.45 ui-sans-serif,system-ui;color:#0f172a;background:#fff;border:1px solid #d9e0ea;border-radius:10px;overflow:hidden}
.mu-webgpu .mu-head{display:flex;gap:10px;align-items:center;padding:10px 12px;border-bottom:1px solid #e6ebf2;background:#f8fafc}
.mu-webgpu .mu-title{font-weight:650;font-size:14px}.mu-webgpu .mu-mode{color:#64748b;font-size:11px}
.mu-webgpu .mu-actions{margin-left:auto;display:flex;gap:6px}
.mu-webgpu button{font:11px/1.2 ui-sans-serif,system-ui;border:1px solid #cbd5e1;background:#fff;border-radius:6px;padding:5px 8px;color:#334155;cursor:pointer}
.mu-webgpu button:hover{background:#eef2f7}
.mu-webgpu .mu-body{display:grid;grid-template-columns:minmax(0,1fr) 220px;min-height:320px}
.mu-webgpu .mu-canvas-wrap{position:relative;min-height:320px;background:#fbfcff;overflow:hidden;touch-action:none}
.mu-webgpu canvas{position:absolute;inset:0;display:block;width:100%;height:100%}
.mu-webgpu svg.mu-overlay{position:absolute;inset:0;display:block;width:100%;height:100%;pointer-events:none;overflow:visible}
.mu-webgpu .mu-tip{position:absolute;display:none;z-index:4;max-width:260px;padding:5px 7px;border:1px solid #94a3b8;border-radius:6px;background:rgba(15,23,42,.94);color:#f8fafc;font:11px/1.35 ui-monospace,monospace;pointer-events:none;white-space:pre}
.mu-webgpu .mu-side{border-left:1px solid #e6ebf2;padding:10px;overflow:auto;max-height:460px;background:#fcfdff}
.mu-webgpu .mu-meta{font-size:11px;color:#64748b;margin-bottom:8px}.mu-webgpu .mu-meta b{color:#334155}
.mu-webgpu table{border-collapse:collapse;width:100%;font-size:11px}.mu-webgpu th,.mu-webgpu td{text-align:left;padding:4px 5px;border-bottom:1px solid #edf1f6;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:130px}.mu-webgpu tr{cursor:pointer}.mu-webgpu tr.sel{background:#dbeafe}.mu-webgpu .mu-foot{display:flex;gap:10px;padding:7px 12px;border-top:1px solid #e6ebf2;background:#f8fafc;color:#64748b;font-size:10px}.mu-webgpu .mu-status{margin-left:auto;color:#334155}.mu-webgpu .mu-fallback-note{color:#b45309}
@media(max-width:720px){.mu-webgpu .mu-body{grid-template-columns:1fr}.mu-webgpu .mu-side{border-left:0;border-top:1px solid #e6ebf2;max-height:180px}}
`;
const COLORS = ['#2563eb','#dc2626','#059669','#7c3aed','#ea580c','#0891b2'];
const PLOT = { l: 58, r: 18, t: 22, b: 42 };

function css(el, s) { for (const [k,v] of Object.entries(s)) el.style[k]=v; }
function esc(s){ return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function num(v){ v=+v; return Number.isFinite(v)?v:0; }
function fmt(v){ const a=Math.abs(v); if(a!==0&&(a<0.01||a>=100000)) return v.toExponential(2); return a>=100? v.toFixed(0): a>=10? v.toFixed(1): v.toFixed(2); }
function niceTicks(lo,hi,n=5){
  if(!(hi>lo)) { hi=lo+1; }
  const raw=(hi-lo)/n, mag=Math.pow(10,Math.floor(Math.log10(raw))), norm=raw/mag;
  const step=(norm<=1?1:norm<=2?2:norm<=5?5:10)*mag;
  const out=[]; for(let v=Math.ceil(lo/step)*step; v<=hi+step*1e-6; v+=step) out.push(v);
  return {ticks:out, step};
}

function ensureStyle(){
  if(document.getElementById('mu-webgpu-style')) return;
  const st=document.createElement('style'); st.id='mu-webgpu-style'; st.textContent=STYLE; document.head.appendChild(st);
}

function normalize(spec){
  const series=(spec.series||[]).map((s,si)=>({name:s.name||`series ${si+1}`, color:s.color||COLORS[si%COLORS.length], kind:s.kind||spec.kind||'line', points:(s.points||[]).map((p,pi)=>{ const o=(Array.isArray(p)?{x:p[0],y:p[1]}:p)||{}; return {x:num(o.x),y:num(o.y),id:o.id??null,label:o.label??null,group:o.group??null,pi,si}; })}));
  let x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity;
  for(const s of series) for(const p of s.points){ if(p.x<x0)x0=p.x; if(p.x>x1)x1=p.x; if(p.y<y0)y0=p.y; if(p.y>y1)y1=p.y; }
  if(!Number.isFinite(x0)){ x0=0; x1=1; y0=0; y1=1; }
  if(x1===x0){ x0-=0.5; x1+=0.5; } if(y1===y0){ y0-=0.5; y1+=0.5; }
  const px=(x1-x0)*0.03, py=(y1-y0)*0.06; x0-=px; x1+=px; y0-=py; y1+=py;
  return {series, base:{x0,x1,y0,y1}, total:series.reduce((n,s)=>n+s.points.length,0)};
}

function flatten(spec){
  const total=spec.series.reduce((n,s)=>n+s.points.length,0);
  const xs=new Float64Array(total), ys=new Float64Array(total), sids=new Uint32Array(total), pids=new Uint32Array(total);
  let k=0; spec.series.forEach((s,si)=>{ for(const p of s.points){ xs[k]=p.x; ys[k]=p.y; sids[k]=si; pids[k]=p.pi; k++; }});
  return {xs,ys,sids,pids,total};
}

function buildGrid(flat, base, gridN){
  const cols=gridN, rows=gridN;
  const buckets=new Array(cols*rows);
  const sx=(base.x1-base.x0)||1, sy=(base.y1-base.y0)||1;
  for(let i=0;i<flat.total;i++){
    let cx=Math.floor((flat.xs[i]-base.x0)/sx*cols); if(cx<0)cx=0; else if(cx>=cols)cx=cols-1;
    let cy=Math.floor((flat.ys[i]-base.y0)/sy*rows); if(cy<0)cy=0; else if(cy>=rows)cy=rows-1;
    const idx=cy*cols+cx; (buckets[idx]||(buckets[idx]=[])).push(i);
  }
  return {buckets,cols,rows};
}

function fallbackSvg(api, spec, view, size){
  const {l,r,t,b}=PLOT, w=Math.max(1,size.w-l-r), h=Math.max(1,size.h-t-b);
  const sx=x=>l+(x-view.x0)/(view.x1-view.x0||1)*w, sy=y=>t+(1-(y-view.y0)/(view.y1-view.y0||1))*h;
  const parts=[];
  const xt=niceTicks(view.x0,view.x1,6), yt=niceTicks(view.y0,view.y1,6);
  for(const v of xt.ticks){ const x=sx(v); parts.push(`<line x1="${x}" y1="${t}" x2="${x}" y2="${t+h}" stroke="#e8edf5"/>`); parts.push(`<text x="${x}" y="${size.h-14}" text-anchor="middle" font-size="11" fill="#64748b">${esc(fmt(v))}</text>`); }
  for(const v of yt.ticks){ const y=sy(v); parts.push(`<line x1="${l}" y1="${y}" x2="${l+w}" y2="${y}" stroke="#e8edf5"/>`); parts.push(`<text x="${l-8}" y="${y+4}" text-anchor="end" font-size="11" fill="#64748b">${esc(fmt(v))}</text>`); }
  parts.push(`<line x1="${l}" y1="${t+h}" x2="${l+w}" y2="${t+h}" stroke="#94a3b8"/>`); parts.push(`<line x1="${l}" y1="${t}" x2="${l}" y2="${t+h}" stroke="#94a3b8"/>`);
  spec.series.forEach((s,si)=>{ let d=''; s.points.forEach((p,pi)=>{ const x=sx(p.x), y=sy(p.y); d+=(pi?'L':'M')+x.toFixed(2)+' '+y.toFixed(2); }); parts.push(`<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2"/>`); });
  return parts.join('');
}

async function createWebGpu(canvas, spec, state, callbacks){
  const adapter=await navigator.gpu.requestAdapter({powerPreference:'high-performance'});
  if(!adapter) throw new Error('no WebGPU adapter');
  const device=await adapter.requestDevice();
  const ctx=canvas.getContext('webgpu');
  if(!ctx) throw new Error('no WebGPU canvas context');
  const format=navigator.gpu.getPreferredCanvasFormat();
  ctx.configure({device,format,alphaMode:'premultiplied'});
  const rawInfo=adapter.info||{}; const info={vendor:rawInfo.vendor||'',architecture:rawInfo.architecture||'',device:rawInfo.device||'',description:rawInfo.description||''};
  const flat=flatten(spec);
  const grid=buildGrid(flat,spec.base, flat.total>200000?128:96);
  const uniform=device.createBuffer({size:32,usage:GPUBufferUsage.UNIFORM|GPUBufferUsage.COPY_DST});
  const module=device.createShaderModule({code:`
    struct View { bounds:vec4<f32>, size:vec2<f32>, pad:vec2<f32> };
    @group(0) @binding(0) var<uniform> view:View;
    struct VOut { @builtin(position) pos:vec4<f32>, @location(0) color:vec4<f32> };
    fn map(p:vec2<f32>)->vec2<f32>{ let n=(p-view.bounds.xy)/(view.bounds.zw-view.bounds.xy); return vec2<f32>(n.x*2.0-1.0, 1.0-n.y*2.0); }
    @vertex fn vs_line(@location(0) p:vec2<f32>, @location(1) c:vec4<f32>)->VOut { var o:VOut; o.pos=vec4<f32>(map(p),0.0,1.0); o.color=c; return o; }
    @fragment fn fs(v:VOut)->@location(0) vec4<f32>{ return v.color; }
    @vertex fn vs_point(@builtin(vertex_index) vi:u32,@location(0) center:vec2<f32>,@location(1) size:f32,@location(2) c:vec4<f32>)->VOut {
      var offs=array<vec2<f32>,6>(vec2<f32>(-1,-1),vec2<f32>(1,-1),vec2<f32>(-1,1),vec2<f32>(-1,1),vec2<f32>(1,-1),vec2<f32>(1,1));
      var o:VOut; let half=size/view.size; o.pos=vec4<f32>(map(center)+offs[vi]*half,0.0,1.0); o.color=c; return o;
    }
    @fragment fn fs_point(v:VOut)->@location(0) vec4<f32>{ return v.color; }
  `});
  const bindLayout=device.createBindGroupLayout({entries:[{binding:0,visibility:GPUShaderStage.VERTEX, buffer:{type:'uniform'}}]});
  const bindGroup=device.createBindGroup({layout:bindLayout,entries:[{binding:0,resource:{buffer:uniform}}]});
  const layout=device.createPipelineLayout({bindGroupLayouts:[bindLayout]});
  const linePipeline=device.createRenderPipeline({layout,vertex:{module,entryPoint:'vs_line',buffers:[{arrayStride:24,attributes:[{shaderLocation:0,offset:0,format:'float32x2'},{shaderLocation:1,offset:8,format:'float32x4'}]}]},fragment:{module,entryPoint:'fs',targets:[{format}]},primitive:{topology:'line-strip'}});
  const pointPipeline=device.createRenderPipeline({layout,vertex:{module,entryPoint:'vs_point',buffers:[{arrayStride:32,stepMode:'instance',attributes:[{shaderLocation:0,offset:0,format:'float32x2'},{shaderLocation:1,offset:8,format:'float32'},{shaderLocation:2,offset:16,format:'float32x4'}]}]},fragment:{module,entryPoint:'fs_point',targets:[{format}]},primitive:{topology:'triangle-list'}});
  const lineSeries=[]; const pointSeries=[];
  for(const s of spec.series){
    const isLine = !s.kind || /line|function|series|area|band/.test(s.kind);
    if(isLine && s.points.length>1){
      const arr=new Float32Array(s.points.length*6); const c=hexColor(s.color);
      s.points.forEach((p,i)=>{ const o=i*6; arr[o]=p.x;arr[o+1]=p.y;arr[o+2]=c[0];arr[o+3]=c[1];arr[o+4]=c[2];arr[o+5]=1; });
      const buf=device.createBuffer({size:arr.byteLength,usage:GPUBufferUsage.VERTEX|GPUBufferUsage.COPY_DST}); device.queue.writeBuffer(buf,0,arr);
      lineSeries.push({buf,count:s.points.length});
    } else {
      const arr=new Float32Array(s.points.length*8); const c=hexColor(s.color);
      s.points.forEach((p,i)=>{ const o=i*8; arr[o]=p.x;arr[o+1]=p.y;arr[o+2]=isLine?3:5;arr[o+3]=0;arr[o+4]=c[0];arr[o+5]=c[1];arr[o+6]=c[2];arr[o+7]=1; });
      const buf=device.createBuffer({size:arr.byteLength,usage:GPUBufferUsage.VERTEX|GPUBufferUsage.COPY_DST}); device.queue.writeBuffer(buf,0,arr);
      pointSeries.push({buf,count:s.points.length});
    }
  }
  function hexColor(hex){ const n=parseInt(String(hex||'#2563eb').replace('#',''),16); return [((n>>16)&255)/255,((n>>8)&255)/255,(n&255)/255]; }
  function writeView(view){ device.queue.writeBuffer(uniform,0,new Float32Array([view.x0,view.y0,view.x1,view.y1,callbacks.size().w,callbacks.size().h,0,0])); }
  async function renderFrame(){
    if(!state.view) state.view={...spec.base};
    writeView(state.view);
    const enc=device.createCommandEncoder();
    const pass=enc.beginRenderPass({colorAttachments:[{view:ctx.getCurrentTexture().createView(),clearValue:{r:0.985,g:0.99,b:1,a:1},loadOp:'clear',storeOp:'store'}]});
    pass.setBindGroup(0,bindGroup);
    if(lineSeries.length){ pass.setPipeline(linePipeline); for(const s of lineSeries){ pass.setVertexBuffer(0,s.buf); pass.draw(s.count); } }
    if(pointSeries.length){ pass.setPipeline(pointPipeline); for(const s of pointSeries){ pass.setVertexBuffer(0,s.buf); pass.draw(6,s.count); } }
    pass.end(); device.queue.submit([enc.finish()]);
    await device.queue.onSubmittedWorkDone();
  }
  return {kind:'webgpu', adapterInfo:info, backend:'WebGPU', device, flat, grid, renderFrame, writeView};
}

function pointerToData(api, ev){
  const rect=api.canvas.getBoundingClientRect(); const {l,r,t,b}=PLOT;
  const w=Math.max(1,rect.width-l-r), h=Math.max(1,rect.height-t-b);
  const px=ev.clientX-rect.left, py=ev.clientY-rect.top;
  const v=api.state.view||api.spec.base;
  return {px,py,x:v.x0+(px-l)/w*(v.x1-v.x0),y:v.y0+(1-(py-t)/h)*(v.y1-v.y0)};
}
function pickAt(api, clientX, clientY){
  const t0=performance.now();
  const p=pointerToData(api,{clientX,clientY}); const v=api.state.view||api.spec.base; const flat=api.flat; const grid=api.grid;
  let best=null,bestD=14;
  if(flat.total <= 1000){
    for(let i=0;i<flat.total;i++){ const dx=screenX(api,flat.xs[i])-p.px, dy=screenY(api,flat.ys[i])-p.py; const d=Math.hypot(dx,dy); if(d<bestD){bestD=d;best=i;} }
  } else {
    let cx=Math.floor((p.x-v.x0)/(v.x1-v.x0||1)*grid.cols); let cy=Math.floor((p.y-v.y0)/(v.y1-v.y0||1)*grid.rows);
    // Grid was built on base bounds; map through base bounds instead.
    cx=Math.floor((p.x-api.spec.base.x0)/(api.spec.base.x1-api.spec.base.x0||1)*grid.cols);
    cy=Math.floor((p.y-api.spec.base.y0)/(api.spec.base.y1-api.spec.base.y0||1)*grid.rows);
    for(let yy=cy-1;yy<=cy+1;yy++) for(let xx=cx-1;xx<=cx+1;xx++){
      if(xx<0||yy<0||xx>=grid.cols||yy>=grid.rows) continue;
      const bucket=grid.buckets[yy*grid.cols+xx]; if(!bucket) continue;
      for(const i of bucket){ const dx=screenX(api,flat.xs[i])-p.px, dy=screenY(api,flat.ys[i])-p.py; const d=Math.hypot(dx,dy); if(d<bestD){bestD=d;best=i;} }
    }
  }
  const ms=performance.now()-t0;
  if(best==null) return {hit:null, ms, screen:{x:p.px,y:p.py}, data:{x:p.x,y:p.y}};
  const s=api.spec.series[flat.sids[best]], pi=flat.pids[best], pt=s.points[pi];
  return {hit:{id:pt.id ?? `${s.name}:${pi}`, label:pt.label ?? null, group:pt.group ?? null, series:s.name, index:pi, x:pt.x, y:pt.y}, ms, screen:{x:screenX(api,pt.x),y:screenY(api,pt.y)}, data:{x:p.x,y:p.y}};
}
function screenX(api,x){ const v=api.state.view||api.spec.base; const size=api.callbacks.size(); const w=Math.max(1,size.w-PLOT.l-PLOT.r); return PLOT.l+(x-v.x0)/(v.x1-v.x0||1)*w; }
function screenY(api,y){ const v=api.state.view||api.spec.base; const size=api.callbacks.size(); const h=Math.max(1,size.h-PLOT.t-PLOT.b); return PLOT.t+(1-(y-v.y0)/(v.y1-v.y0||1))*h; }

export async function mount(el, rawSpec, opts={}){
  ensureStyle();
  if(!el.dataset.muReady){ el.innerHTML=`<div class="mu-webgpu"><div class="mu-head"><strong class="mu-title"></strong><span class="mu-mode"></span><span class="mu-actions"><button data-a="reset">Reset</button><button data-a="export">Export SVG</button></span></div><div class="mu-body"><div class="mu-canvas-wrap"><canvas></canvas><svg class="mu-overlay" role="img" aria-label="Mu WebGPU plot"></svg><div class="mu-tip"></div></div><div class="mu-side"><div class="mu-meta"></div><div class="mu-table"></div></div></div><div class="mu-foot"><span class="mu-help">wheel: zoom · drag: pan · hover: value · click: select</span><span class="mu-status"></span></div></div>`; el.dataset.muReady='1'; }
  const root=el.querySelector('.mu-webgpu'), canvas=el.querySelector('canvas'), overlay=el.querySelector('svg'), tip=el.querySelector('.mu-tip'), table=el.querySelector('.mu-table'), meta=el.querySelector('.mu-meta'), status=el.querySelector('.mu-status');
  const spec=normalize(JSON.parse(JSON.stringify(rawSpec)));
  const state={view:{...spec.base},selected:null,hover:null,drag:null};
  const callbacks={size:()=>({w:Math.max(320,root.clientWidth-220),h:Math.max(260,root.clientHeight-84)})};
  const api={canvas,overlay,tip,spec,state,callbacks,flat:flatten(spec),grid:buildGrid(flatten(spec),spec.base,spec.total>200000?128:96),onEvent:opts.onEvent||(()=>{}),status};
  const size=()=>{ const wrap=canvas.parentElement; const r=wrap.getBoundingClientRect(); const dpr=Math.min(2,window.devicePixelRatio||1); canvas.width=Math.max(1,Math.round(r.width*dpr)); canvas.height=Math.max(1,Math.round(r.height*dpr)); canvas.style.width=r.width+'px'; canvas.style.height=r.height+'px'; overlay.setAttribute('viewBox',`0 0 ${r.width} ${r.height}`); overlay.setAttribute('width',r.width); overlay.setAttribute('height',r.height); return {w:r.width,h:r.height,dpr}; };
  api.size=size;
  el.querySelector('.mu-title').textContent=rawSpec.title||'Mu plot';
  el.querySelector('.mu-mode').textContent=(rawSpec.kind||'plot')+' · '+(rawSpec['x-label']||'x')+' / '+(rawSpec['y-label']||'y');
  let gpu=null, mode='fallback', lastFrame=0;
  try { if(!navigator.gpu) throw new Error('navigator.gpu absent'); gpu=await createWebGpu(canvas,spec,state,callbacks); mode='webgpu'; }
  catch(e){ status.textContent='WebGPU unavailable · SVG fallback'; status.classList.add('mu-fallback-note'); if(e) console.warn('Mu WebGPU fallback:',e); }
  api.mode=mode;
  function drawOverlay(){
    const sz=size(); const v=state.view; const {l,r,t,b}=PLOT, w=Math.max(1,sz.w-l-r), h=Math.max(1,sz.h-t-b);
    const parts=[]; const xt=niceTicks(v.x0,v.x1,6), yt=niceTicks(v.y0,v.y1,6);
    for(const val of xt.ticks){ const x=l+(val-v.x0)/(v.x1-v.x0||1)*w; parts.push(`<line x1="${x}" y1="${t}" x2="${x}" y2="${t+h}" stroke="#e8edf5"/>`); parts.push(`<text x="${x}" y="${sz.h-14}" text-anchor="middle" font-size="11" fill="#64748b">${esc(fmt(val))}</text>`); }
    for(const val of yt.ticks){ const y=t+(1-(val-v.y0)/(v.y1-v.y0||1))*h; parts.push(`<line x1="${l}" y1="${y}" x2="${l+w}" y2="${y}" stroke="#e8edf5"/>`); parts.push(`<text x="${l-8}" y="${y+4}" text-anchor="end" font-size="11" fill="#64748b">${esc(fmt(val))}</text>`); }
    parts.push(`<line x1="${l}" y1="${t+h}" x2="${l+w}" y2="${t+h}" stroke="#94a3b8"/><line x1="${l}" y1="${t}" x2="${l}" y2="${t+h}" stroke="#94a3b8"/>`);
    parts.push(`<text x="${l}" y="${sz.h-2}" font-size="11" fill="#475569">${esc(rawSpec['x-label']||'x')}</text><text x="8" y="${t+10}" font-size="11" fill="#475569">${esc(rawSpec['y-label']||'y')}</text>`);
    spec.series.forEach((s,si)=>{ const c=s.color; const x0=l+8, y0=t+8+si*18; parts.push(`<rect x="${x0}" y="${y0-8}" width="10" height="10" rx="2" fill="${c}"/><text x="${x0+15}" y="${y0+1}" font-size="11" fill="#334155">${esc(s.name)}</text>`); });
    if(state.hover){ const p=state.hover.hit; if(p) parts.push(`<circle cx="${state.hover.screen.x}" cy="${state.hover.screen.y}" r="5" fill="none" stroke="#0f172a" stroke-width="1.5"/>`); }
    if(state.selected){ const h=state.selected; parts.push(`<circle cx="${h.screen.x}" cy="${h.screen.y}" r="7" fill="none" stroke="#f59e0b" stroke-width="2.5"/>`); }
    if(mode==='fallback') parts.push(fallbackSvg(api,spec,v,sz));
    overlay.innerHTML=parts.join('');
    overlay.style.pointerEvents='none';
  }
  function drawTable(){
    const rows=rawSpec.table||[]; meta.innerHTML=`<b>renderer</b> ${mode}${gpu?.adapterInfo?.architecture?' · '+esc(gpu.adapterInfo.vendor||'')+' '+esc(gpu.adapterInfo.architecture||''):''}<br><b>points</b> ${spec.total.toLocaleString()}<br><b>selection</b> ${state.selected?.hit?.id??'—'}`;
    table.innerHTML=`<table><thead><tr><th>id/label</th><th>x</th><th>y</th></tr></thead><tbody>${rows.slice(0,80).map((r,i)=>`<tr data-row="${i}" class="${state.selected?.hit?.id===r.id?'sel':''}"><td>${esc(r.label??r.id??i)}</td><td>${esc(r.x??'')}</td><td>${esc(r.y??'')}</td></tr>`).join('')}</tbody></table>`;
    table.querySelectorAll('tr[data-row]').forEach(tr=>tr.onclick=()=>{ const r=rows[+tr.dataset.row]; if(!r)return; const hit={id:r.id??r.label??`table:${tr.dataset.row}`,label:r.label??null,series:'table',index:+tr.dataset.row,x:r.x,y:r.y}; state.selected={hit,screen:{x:screenX(api,hit.x),y:screenY(api,hit.y)}}; emit('click',hit); drawOverlay(); drawTable(); });
  }
  function emit(kind,hit,extra={}){ const ev={schema:'mu.present.event.v1',kind,id:hit?.id??null,label:hit?.label??null,series:hit?.series??null,index:hit?.index??null,x:hit?.x??null,y:hit?.y??null,ts:Date.now(),...extra}; api.lastEvent=ev; opts.onEvent&&opts.onEvent(ev); }
  function showHover(res){
    state.hover=res;
    if(res.hit){ tip.style.display='block'; tip.style.left=(res.screen.x+12)+'px'; tip.style.top=(res.screen.y+12)+'px'; tip.textContent=`${res.hit.id}\n${res.hit.series} · x=${fmt(res.hit.x)} y=${fmt(res.hit.y)}`; }
    else tip.style.display='none';
    drawOverlay();
  }
  api.renderFrame=async()=>{ const t0=performance.now(); if(gpu) await gpu.renderFrame(); drawOverlay(); const dt=performance.now()-t0; lastFrame=dt; return dt; };
  api.pickAt=(x,y)=>pickAt(api,x,y);
  api.screenPoint=(x,y)=>({x:screenX(api,x),y:screenY(api,y)});
  api.reset=()=>{ state.view={...spec.base}; state.selected=null; state.hover=null; tip.style.display='none'; emit('reset',null); drawOverlay(); drawTable(); };
  api.setSpec=(next)=>{ el.dataset.muReady=''; return mount(el,next,opts); };
  const ro=new ResizeObserver(()=>{ size(); if(gpu){ gpu.writeView(state.view); } drawOverlay(); }); ro.observe(canvas.parentElement);
  canvas.addEventListener('pointermove',ev=>{ if(state.drag){ const dx=(ev.clientX-state.drag.x)/canvas.getBoundingClientRect().width*(state.drag.v.x1-state.drag.v.x0); const dy=(ev.clientY-state.drag.y)/canvas.getBoundingClientRect().height*(state.drag.v.y1-state.drag.v.y0); state.view={x0:state.drag.v.x0-dx,x1:state.drag.v.x1-dx,y0:state.drag.v.y0+dy,y1:state.drag.v.y1+dy}; if(gpu)gpu.writeView(state.view); drawOverlay(); return; } const res=pickAt(api,ev.clientX,ev.clientY); const t0=performance.now(); showHover(res); api.hoverLatencyMs=performance.now()-t0; if(res.hit) emit('hover',res.hit,{pick_ms:res.ms}); });
  canvas.addEventListener('pointerdown',ev=>{ if(ev.button!==0)return; state.drag={x:ev.clientX,y:ev.clientY,v:{...state.view}}; canvas.setPointerCapture(ev.pointerId); });
  canvas.addEventListener('pointerup',ev=>{ if(state.drag){ const moved=Math.hypot(ev.clientX-state.drag.x,ev.clientY-state.drag.y); state.drag=null; if(moved<4){ const res=pickAt(api,ev.clientX,ev.clientY); if(res.hit){ state.selected=res; emit('click',res.hit,{pick_ms:res.ms}); drawOverlay(); drawTable(); } } } });
  canvas.addEventListener('pointerleave',()=>{ state.drag=null; state.hover=null; tip.style.display='none'; drawOverlay(); });
  canvas.addEventListener('wheel',ev=>{ ev.preventDefault(); const res=pointerToData(api,ev); const rect=canvas.getBoundingClientRect(); const factor=ev.deltaY<0?0.85:1.18; const v=state.view; const nx0=res.x-(res.x-v.x0)*factor, nx1=res.x+(v.x1-res.x)*factor, ny0=res.y-(res.y-v.y0)*factor, ny1=res.y+(v.y1-res.y)*factor; if((nx1-nx0)>1e-12 && (ny1-ny0)>1e-12){ state.view={x0:nx0,x1:nx1,y0:ny0,y1:ny1}; if(gpu)gpu.writeView(state.view); drawOverlay(); emit('zoom',null,{x0:nx0,x1:nx1,y0:ny0,y1:ny1}); } },{passive:false});
  el.querySelector('[data-a=reset]').onclick=()=>api.reset();
  el.querySelector('[data-a=export]').onclick=()=>{ const blob=new Blob([overlay.outerHTML],{type:'image/svg+xml'}); const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download='mu-plot.svg'; a.click(); setTimeout(()=>URL.revokeObjectURL(a.href),1000); };
  size(); drawOverlay(); drawTable(); await api.renderFrame();
  el._muApi=api;
  status.textContent=`${mode} · ${spec.total.toLocaleString()} points · ${lastFrame.toFixed(1)} ms`;
  api.adapterInfo=gpu?.adapterInfo||null;
  return api;
}

export default {
  async render({model, el}){
    const onEvent=(ev)=>{ model.set('last_event',ev); model.save_changes(); if(ev.kind==='click'){ model.set('selected',ev); model.save_changes(); } };
    let api=await mount(el, model.get('spec')||{}, {onEvent});
    model.set('status', `${api.mode} ready`); model.set('renderer',api.mode); model.save_changes();
    model.on('change:spec',()=>{ mount(el,model.get('spec')||{}, {onEvent}).then(next=>{api=next; model.set('status',`${api.mode} ready`); model.set('renderer',api.mode); model.save_changes();}); });
  }
};
