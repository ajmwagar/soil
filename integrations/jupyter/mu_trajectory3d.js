// SPDX-License-Identifier: MIT OR Apache-2.0
// Generic, bounded 3D trajectory presenter for soil.trajectory3d.scene.v1.
//
// Soil owns the scientific trajectory, units, parameters and provenance. This
// module owns only presentation: compact float32 buffers are decoded once,
// projected by a fixed module shader, and drawn by WebGPU, WebGL2 or Canvas2D.
// A scene can never supply shader text, URLs, credentials or executable code.
const SCHEMA = 'soil.trajectory3d.scene.v1';
const MESH_SCHEMA = 'soil.mesh3d.scene.v1';
const MAX_TRAILS = 8;
const MAX_POINTS = 4096;
const MAX_FRAMEBUFFER_DIM = 4096;
const MAX_DPR = 2;

const STYLE = `
.mu-traj3d{font:13px/1.45 ui-sans-serif,system-ui;color:#0f172a;background:#fff;border:1px solid #d9e0ea;border-radius:10px;overflow:hidden}
.mu-traj3d .mt-head{display:flex;gap:10px;align-items:baseline;padding:10px 12px;border-bottom:1px solid #e6ebf2;background:#f8fafc}
.mu-traj3d .mt-title{font-weight:650;font-size:15px}.mu-traj3d .mt-mode{color:#64748b;font-size:11px}.mu-traj3d .mt-mode b{color:#334155}
.mu-traj3d .mt-wrap{position:relative;background:#fbfcff;overflow:hidden;touch-action:none;min-height:380px}
.mu-traj3d canvas{position:absolute;inset:0;display:block;width:100%;height:100%}
.mu-traj3d canvas.mt-overlay{pointer-events:none}
.mu-traj3d .mt-tip{position:absolute;display:none;z-index:4;max-width:260px;padding:5px 7px;border:1px solid #94a3b8;border-radius:6px;background:rgba(15,23,42,.94);color:#f8fafc;font:11px/1.35 ui-monospace,monospace;pointer-events:none;white-space:pre}
.mu-traj3d .mt-controls{display:flex;gap:8px;align-items:center;padding:8px 12px;border-top:1px solid #e6ebf2;background:#f8fafc;flex-wrap:wrap}
.mu-traj3d button{font:11px/1.2 ui-sans-serif,system-ui;border:1px solid #cbd5e1;background:#fff;border-radius:6px;padding:5px 9px;color:#334155;cursor:pointer}
.mu-traj3d button:hover{background:#eef2f7}
.mu-traj3d input[type=range]{min-width:90px;accent-color:#2563eb}.mu-traj3d .mt-time{flex:1;min-width:140px}
.mu-traj3d .mt-clock,.mu-traj3d .mt-status{font:11px/1.2 ui-monospace,monospace;color:#475569;white-space:nowrap}
.mu-traj3d .mt-status{margin-left:auto}.mu-traj3d .mt-fallback{color:#b45309}
.mu-traj3d .mt-parameters{display:flex;gap:10px;align-items:center;padding:7px 12px;border-top:1px solid #edf1f6;background:#fff;flex-wrap:wrap;font-size:11px;color:#475569}
.mu-traj3d .mt-parameters label{display:flex;gap:5px;align-items:center}.mu-traj3d .mt-parameters input[type=range]{width:90px}.mu-traj3d .mt-parameters input[type=number]{width:66px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 4px;font:11px ui-monospace,monospace}
.mu-traj3d .mt-plots{display:grid;grid-template-columns:1fr 1fr;gap:8px;padding:8px 12px;border-top:1px solid #e6ebf2;background:#fff}
.mu-traj3d .mt-plot-card{min-width:0;border:1px solid #e6ebf2;border-radius:7px;padding:6px 7px;background:#fbfcff}
.mu-traj3d .mt-plot-card span{display:block;font:10.5px/1.3 ui-monospace,monospace;color:#475569;margin-bottom:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mu-traj3d canvas.mt-chart{display:block;width:100%;height:104px}
.mu-traj3d label.mt-trail{display:flex;gap:5px;align-items:center;font:11px ui-monospace,monospace;color:#475569}
.mu-traj3d label.mt-trail input[type=range]{width:86px;accent-color:#2563eb}.mu-traj3d .mt-trail-value{min-width:34px;text-align:right}
@media(max-width:640px){.mu-traj3d .mt-head{flex-wrap:wrap}.mu-traj3d .mt-status{width:100%;margin-left:0}.mu-traj3d .mt-wrap{min-height:320px}.mu-traj3d .mt-plots{grid-template-columns:1fr}}
`;

const LINE_WGSL = `
struct Uniforms { mvp: mat4x4<f32>, color: vec4<f32> };
@group(0) @binding(0) var<uniform> u: Uniforms;
@vertex fn vs_main(@location(0) p: vec3<f32>) -> @builtin(position) vec4<f32> {
  return u.mvp * vec4<f32>(p, 1.0);
}
@fragment fn fs_main() -> @location(0) vec4<f32> { return u.color; }
`;

const MESH_WGSL = `
struct Uniforms { mvp: mat4x4<f32>, light: vec4<f32>, range: vec4<f32> };
@group(0) @binding(0) var<uniform> u: Uniforms;
struct VIn { @location(0) p: vec3<f32>, @location(1) n: vec3<f32>, @location(2) v: f32 };
struct VOut { @builtin(position) pos: vec4<f32>, @location(0) n: vec3<f32>, @location(1) v: f32 };
@vertex fn vs_main(x: VIn) -> VOut {
  var o: VOut;
  o.pos = u.mvp * vec4<f32>(x.p, 1.0);
  o.n = x.n; o.v = x.v; return o;
}
fn ramp(t: f32) -> vec3<f32> {
  let c0 = vec3<f32>(0.188,0.071,0.231); let c1 = vec3<f32>(0.275,0.420,0.890);
  let c2 = vec3<f32>(0.157,0.733,0.922); let c3 = vec3<f32>(0.631,0.988,0.235);
  let c4 = vec3<f32>(1.000,0.780,0.149); let c5 = vec3<f32>(0.812,0.165,0.078);
  if (t < 0.2) { return mix(c0,c1,t/0.2); }
  if (t < 0.4) { return mix(c1,c2,(t-0.2)/0.2); }
  if (t < 0.6) { return mix(c2,c3,(t-0.4)/0.2); }
  if (t < 0.8) { return mix(c3,c4,(t-0.6)/0.2); }
  return mix(c4,c5,(t-0.8)/0.2);
}
@fragment fn fs_main(x: VOut) -> @location(0) vec4<f32> {
  var t = 0.15+0.85*clamp((x.v-u.range.x)/max(1e-9,u.range.y-u.range.x),0.0,1.0);
  let l = 0.40 + 0.60*abs(dot(normalize(x.n), normalize(u.light.xyz)));
  return vec4<f32>(ramp(t)*l, 1.0);
}
`;

function ensureStyle(){ if(document.getElementById('mu-traj3d-style')) return; const s=document.createElement('style'); s.id='mu-traj3d-style'; s.textContent=STYLE; document.head.appendChild(s); }
function esc(v){ return String(v ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function finite(v, fallback=0){ const n=Number(v); return Number.isFinite(n)?n:fallback; }
function clamp(v,lo,hi){ return Math.max(lo, Math.min(hi, v)); }
function fmt(v){ const n=Number(v); if(!Number.isFinite(n)) return '—'; const a=Math.abs(n); if(a!==0&&(a<0.01||a>=100000)) return n.toExponential(1); if(a>=100) return n.toFixed(0); if(a>=10) return n.toFixed(1); return n.toFixed(3).replace(/0+$/,'').replace(/\.$/,''); }
function niceTicks(lo,hi,count=5){ if(!(hi>lo)) hi=lo+1; const raw=(hi-lo)/count, mag=Math.pow(10,Math.floor(Math.log10(raw))), norm=raw/mag; const step=(norm<=1?1:norm<=2?2:norm<=5?5:10)*mag; const out=[]; for(let v=Math.ceil(lo/step)*step; v<=hi+step*1e-6; v+=step) out.push(v); return out; }

function decodeBase64F32(text, expected, label){
  const binary=atob(String(text||'')); const bytes=new Uint8Array(binary.length);
  for(let i=0;i<binary.length;i+=1) bytes[i]=binary.charCodeAt(i);
  if(bytes.byteLength%4!==0) throw new Error(`${label} is not aligned float32`);
  const values=new Float32Array(bytes.buffer);
  if(values.length!==expected) throw new Error(`${label} has ${values.length} values, expected ${expected}`);
  for(let i=0;i<values.length;i+=1) if(!Number.isFinite(values[i])) throw new Error(`${label} contains a non-finite value`);
  return values;
}

function decodeBase64U32(text, expected, label){
  const binary=atob(String(text||'')); const bytes=new Uint8Array(binary.length);
  for(let i=0;i<binary.length;i+=1) bytes[i]=binary.charCodeAt(i);
  if(bytes.byteLength%4!==0) throw new Error(`${label} is not aligned uint32`);
  const values=new Uint32Array(bytes.buffer);
  if(values.length!==expected) throw new Error(`${label} has ${values.length} values, expected ${expected}`);
  return values;
}

function normalizeMeshScene(raw){
  if(!raw||typeof raw!=='object') throw new Error('scene is not an object');
  if(raw.schema!==MESH_SCHEMA) throw new Error(`scene schema ${raw.schema||'(missing)'} is not ${MESH_SCHEMA}`);
  const mesh=raw.mesh||{};
  const vc=Math.floor(finite(mesh['vertex-count'],0)), tc=Math.floor(finite(mesh['triangle-count'],0));
  if(!(vc>=3&&vc<=250000)) throw new Error('mesh vertex-count is outside 3..250000');
  if(!(tc>=1&&tc<=500000)) throw new Error('mesh triangle-count is outside 1..500000');
  if(typeof mesh['positions-base64']!=='string'||typeof mesh['indices-base64']!=='string') throw new Error('mesh has no typed positions/indices');
  const pos=decodeBase64F32(mesh['positions-base64'],vc*3,'mesh positions');
  const idx=decodeBase64U32(mesh['indices-base64'],tc*3,'mesh indices');
  for(let i=0;i<idx.length;i+=1) if(idx[i]>=vc) throw new Error(`mesh index ${idx[i]} is outside ${vc} vertices`);
  const rawFields=Array.isArray(raw.fields)?raw.fields:[];
  const field=rawFields[0]||null;
  let vals=null, fieldMin=0, fieldMax=1;
  if(field){
    if(typeof field['values-base64']!=='string') throw new Error('field has no typed values');
    vals=decodeBase64F32(field['values-base64'],vc,`field ${field.id||'values'}`);
    const actualMin=Math.min(...vals), actualMax=Math.max(...vals);
    fieldMin=field.min==null?actualMin:Number(field.min); fieldMax=field.max==null?actualMax:Number(field.max);
    if(!Number.isFinite(fieldMin)||!Number.isFinite(fieldMax)) throw new Error('field range is not finite');
    if(fieldMax<fieldMin) throw new Error('field maximum is below its minimum');
    const fieldTolerance=Math.max(1e-6,Math.abs(fieldMax-fieldMin)*1e-6); if(actualMin<fieldMin-fieldTolerance||actualMax>fieldMax+fieldTolerance) throw new Error('field values fall outside the declared range');
    if(!(fieldMax>fieldMin)) fieldMax=fieldMin+1; // a constant field is valid; widen only for colour mapping
  }
  // Expand indexed triangles to face records once, with normals for honest shading.
  const verts=new Float32Array(tc*21);
  for(let t=0;t<tc;t+=1){
    const ia=idx[t*3], ib=idx[t*3+1], ic=idx[t*3+2];
    const ax=pos[ia*3],ay=pos[ia*3+1],az=pos[ia*3+2];
    const bx=pos[ib*3],by=pos[ib*3+1],bz=pos[ib*3+2];
    const cx=pos[ic*3],cy=pos[ic*3+1],cz=pos[ic*3+2];
    const ux=bx-ax,uy=by-ay,uz=bz-az, vx=cx-ax,vy=cy-ay,vz=cz-az;
    let nx=uy*vz-uz*vy, ny=uz*vx-ux*vz, nz=ux*vy-uy*vx;
    const nl=Math.hypot(nx,ny,nz)||1; nx/=nl;ny/=nl;nz/=nl;
    const ids=[ia,ib,ic], pts=[ax,ay,az,bx,by,bz,cx,cy,cz];
    for(let k=0;k<3;k+=1){ const o=t*21+k*7; verts[o]=pts[k*3];verts[o+1]=pts[k*3+1];verts[o+2]=pts[k*3+2];verts[o+3]=nx;verts[o+4]=ny;verts[o+5]=nz;verts[o+6]=vals?vals[ids[k]]:0; }
  }
  let x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity,z0=Infinity,z1=-Infinity;
  for(let i=0;i<vc;i+=1){ const x=pos[i*3],y=pos[i*3+1],z=pos[i*3+2]; x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);z0=Math.min(z0,z);z1=Math.max(z1,z); }
  const b=raw.bounds||{}; const computed={x:[x0,x1],y:[y0,y1],z:[z0,z1]}; const bounds={};
  for(const k of ['x','y','z']){
    const pair=b[k];
    if(pair!=null){
      if(!Array.isArray(pair)||pair.length<2) throw new Error(`bounds.${k} is not a two-number range`);
      const lo=Number(pair[0]),hi=Number(pair[1]);
      if(!Number.isFinite(lo)||!Number.isFinite(hi)||hi<lo) throw new Error(`bounds.${k} is not a finite ordered range`);
      bounds[k]=[lo,hi];
    } else bounds[k]=[computed[k][0],computed[k][1]];
    if(!Number.isFinite(bounds[k][0])||!Number.isFinite(bounds[k][1])) throw new Error(`scene bounds ${k} are not finite`);
    if(!(bounds[k][1]>bounds[k][0])) bounds[k]=[bounds[k][0]-0.5,bounds[k][1]+0.5];
  }
  const camera=raw.camera||{};
  const markers=(Array.isArray(raw.markers)?raw.markers:[]).slice(0,64).map((marker,index)=>{
    const p=Array.isArray(marker.position)?marker.position:[0,0,0];
    const pp=[Number(p[0]),Number(p[1]),Number(p[2])];
    if(!pp.every(Number.isFinite)) throw new Error(`marker ${index} position is not finite`);
    return {id:String(marker.id||`marker-${index}`), label:String(marker.label||marker.id||`feature ${index}`), feature:marker.feature==null?null:marker.feature, position:pp, color:String(marker.color||'#2f6fed')};
  });
  if(raw.selected_marker!=null&&String(raw.selected_marker)!==''&&!markers.some(m=>m.id===String(raw.selected_marker))) throw new Error('selected_marker does not name a marker');
  const scene={
    schema:MESH_SCHEMA, kind:'mesh', provider:String(raw.provider||'unknown'), title:String(raw.title||'3D mesh field'), subtitle:String(raw.subtitle||''), source:String(raw.source||''), selectedMarker:raw.selected_marker==null?null:String(raw.selected_marker), markers,
    units:{x:String((raw.units||{}).x||''),y:String((raw.units||{}).y||''),z:String((raw.units||{}).z||''),t:String((raw.units||{}).t||'')},
    provenance:raw.provenance||{}, parameters:raw.parameters||{}, parametersSchema:[],
    mesh:{vertexCount:vc,triangleCount:tc,vertices:verts,positions:pos,indices:idx,field:field?{id:String(field.id||'field'),label:String(field.label||field.id||'value'),unit:String(field.unit||''),min:fieldMin,max:fieldMax,method:String(field.method||''),source:String(field.source||''),approximation:!!field.approximation}:null},
    trails:[], bounds, time:{start:0,duration:1,dt:1,fps:1,loop:false},
    camera:{yaw:finite(camera.yaw,0.72),pitch:finite(camera.pitch,0.32),distance:finite(camera.distance,1.85),zoom:clamp(finite(camera.zoom,1),0.2,12),target:[finite(camera.target?.[0],(bounds.x[0]+bounds.x[1])/2),finite(camera.target?.[1],(bounds.y[0]+bounds.y[1])/2),finite(camera.target?.[2],(bounds.z[0]+bounds.z[1])/2)],fov:clamp(finite(camera.fov_deg,42),20,80)},
    probe:null,
  };
  return scene;
}
function normalizeScene(raw){
  if(!raw||typeof raw!=='object') throw new Error('scene is not an object');
  if(raw.schema===MESH_SCHEMA) return normalizeMeshScene(raw);
  return normalizeTrajectoryScene(raw);
}
function normalizeTrajectoryScene(raw){
  if(!raw||typeof raw!=='object') throw new Error('scene is not an object');
  if(raw.schema!==SCHEMA) throw new Error(`scene schema ${raw.schema||'(missing)'} is not ${SCHEMA}`);
  const rawTrails=Array.isArray(raw.trails)?raw.trails:[];
  if(!(rawTrails.length>=1&&rawTrails.length<=MAX_TRAILS)) throw new Error(`trail count is outside 1..${MAX_TRAILS}`);
  const trails=rawTrails.map((trail,index)=>{
    const id=String(trail.id||`trail-${index+1}`), label=String(trail.label||id);
    const points=Math.floor(finite(trail['point-count'], trail.points?trail.points.length:0));
    if(!(points>=2&&points<=MAX_POINTS)) throw new Error(`trail ${id} point count is outside 2..${MAX_POINTS}`);
    let positions;
    if(typeof trail['positions-base64']==='string') positions=decodeBase64F32(trail['positions-base64'], points*3, `trail ${id} positions`);
    else if(Array.isArray(trail.points)){ positions=new Float32Array(points*3); for(let i=0;i<points;i+=1){ const p=trail.points[i]; if(!Array.isArray(p)||p.length<3) throw new Error(`trail ${id} point ${i} is not xyz`); positions[i*3]=finite(p[0]); positions[i*3+1]=finite(p[1]); positions[i*3+2]=finite(p[2]); } }
    else throw new Error(`trail ${id} has no typed positions`);
    const t0=finite(trail['t0'], finite((raw.time||{}).start, 0));
    let times=null;
    if(typeof trail['times-base64']==='string') times=decodeBase64F32(trail['times-base64'], points, `trail ${id} times`);
    const dt=finite(trail.dt, finite((raw.time||{}).dt, 0));
    return {id,label,color:String(trail.color|| '#2563eb'),points,positions,times,t0,dt};
  });
  let x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity,z0=Infinity,z1=-Infinity;
  for(const t of trails) for(let i=0;i<t.points;i+=1){ const x=t.positions[i*3],y=t.positions[i*3+1],z=t.positions[i*3+2]; x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);z0=Math.min(z0,z);z1=Math.max(z1,z); }
  const b=raw.bounds||{};
  const bounds={
    x:[finite(b.x?.[0],x0),finite(b.x?.[1],x1)], y:[finite(b.y?.[0],y0),finite(b.y?.[1],y1)], z:[finite(b.z?.[0],z0),finite(b.z?.[1],z1)],
  };
  for(const k of ['x','y','z']) if(!(bounds[k][1]>bounds[k][0])) bounds[k]=[bounds[k][0]-0.5,bounds[k][1]+0.5];
  const time=raw.time||{}; const duration=finite(time.duration, Math.max(...trails.map(t=>t.t0+(t.points-1)*t.dt),1));
  if(!(duration>0)) throw new Error('scene timebase must be positive');
  const camera=raw.camera||{};
  const cameraState={
    yaw:finite(camera.yaw,0.62), pitch:finite(camera.pitch,0.36), distance:finite(camera.distance,1.9),
    zoom:clamp(finite(camera.zoom,1),0.2,12), target:[finite(camera.target?.[0],(bounds.x[0]+bounds.x[1])/2),finite(camera.target?.[1],(bounds.y[0]+bounds.y[1])/2),finite(camera.target?.[2],(bounds.z[0]+bounds.z[1])/2)],
    fov:clamp(finite(camera.fov_deg,42),20,80),
  };
  const schemaParams=Array.isArray(raw['parameters-schema'])?raw['parameters-schema']:[];
  const params=schemaParams.filter(p=>p&&typeof p==='object').slice(0,12).map((p,i)=>({
    name:String(p.name||`p${i}`),label:String(p.label||p.name||`p${i}`),type:String(p.type||'number'),
    min:finite(p.min,0),max:finite(p.max,1),step:finite(p.step,0.1),value:finite(p.value,finite((raw.parameters||{})[p.name],0)),unit:String(p.unit||''),
  }));
  const rawArt=raw.articulation;
  let articulation=null;
  if(rawArt&&typeof rawArt==='object'&&Array.isArray(rawArt.frames)&&rawArt.frames.length){
    const point=(p)=>{ if(!Array.isArray(p)||p.length<3) throw new Error('articulation point is not xyz'); return [finite(p[0]),finite(p[1]),finite(p[2])]; };
    const frames=rawArt.frames.slice(0,MAX_POINTS).map((frame,fi)=>{
      const links=(Array.isArray(frame.links)?frame.links:[]).slice(0,8).map((link,li)=>({
        id:String(link.id||`link-${li}`), label:String(link.label||link.id||`link-${li}`),
        color:String(link.color||'#2563eb'), from:point(link.from), to:point(link.to),
      }));
      const joints=(Array.isArray(frame.joints)?frame.joints:[]).slice(0,16).map((joint,ji)=>({
        id:String(joint.id||`joint-${ji}`), label:String(joint.label||joint.id||`joint-${ji}`),
        color:String(joint.color||'#0f172a'), position:point(joint.position),
      }));
      return {index:fi,links,joints};
    });
    const target=Array.isArray(rawArt.target)&&rawArt.target.length>=3?point(rawArt.target):null;
    articulation={schema:String(rawArt.schema||'soil.trajectory3d.articulation.v1'),frames,target};
  }
  const rawPres=raw.presentation&&typeof raw.presentation==='object'?raw.presentation:null;
  const presentation=rawPres?{background:String(rawPres.background||''),foreground:String(rawPres.foreground||''),showBounds:rawPres.show_bounds!==false,showAxes:rawPres.show_axes!==false}:null;
  return {
    schema:SCHEMA, provider:String(raw.provider||'unknown'), title:String(raw.title||'3D trajectory'),
    subtitle:String(raw.subtitle||''), source:String(raw.source||''),
    units:{x:String((raw.units||{}).x||''),y:String((raw.units||{}).y||''),z:String((raw.units||{}).z||''),t:String((raw.units||{}).t||'s')},
    provenance:raw.provenance||{}, parameters:raw.parameters||{}, parametersSchema:params,
    trails,bounds,time:{start:finite(time.start,0),duration,dt:finite(time.dt,0),fps:clamp(finite(time.fps,30),1,60),loop:time.loop!==false},
    camera:cameraState, probe:raw.probe||null, articulation, presentation,
  };
}

function cameraMatrices(scene, aspect){
  const c=scene.camera, b=scene.bounds;
  const center=c.target, span=Math.max(b.x[1]-b.x[0],b.y[1]-b.y[0],b.z[1]-b.z[0],1e-6);
  const distance=span*c.distance/c.zoom;
  const cp=Math.cos(c.pitch), sp=Math.sin(c.pitch), cy=Math.cos(c.yaw), sy=Math.sin(c.yaw);
  const eye=[center[0]+distance*cp*sy,center[1]+distance*sp,center[2]+distance*cp*cy];
  const up=Math.abs(c.pitch)>1.45?[0,0,1]:[0,1,0];
  const sub=(a,b)=>[a[0]-b[0],a[1]-b[1],a[2]-b[2]];
  const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
  const norm=a=>{const l=Math.hypot(...a)||1;return [a[0]/l,a[1]/l,a[2]/l];};
  const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
  const f=norm(sub(center,eye)); const s=norm(cross(f,up)); const u=cross(s,f);
  const view=[s[0],u[0],-f[0],0, s[1],u[1],-f[1],0, s[2],u[2],-f[2],0, -dot(s,eye),-dot(u,eye),dot(f,eye),1];
  const near=Math.max(span*0.001,distance*0.01), far=distance+span*5;
  const fov=c.fov*Math.PI/180, q=1/Math.tan(fov/2), nf=1/(near-far);
  const proj=[q/aspect,0,0,0, 0,q,0,0, 0,0,(far+near)*nf,-1, 0,0,2*far*near*nf,0];
  const out=new Float32Array(16);
  for(let col=0;col<4;col+=1) for(let row=0;row<4;row+=1){ let sum=0; for(let k=0;k<4;k+=1) sum+=proj[k*4+row]*view[col*4+k]; out[col*4+row]=sum; }
  return {mvp:out,eye,center};
}
function projectPoint(mvp,p,width,height){
  const x=mvp[0]*p[0]+mvp[4]*p[1]+mvp[8]*p[2]+mvp[12];
  const y=mvp[1]*p[0]+mvp[5]*p[1]+mvp[9]*p[2]+mvp[13];
  const w=mvp[3]*p[0]+mvp[7]*p[1]+mvp[11]*p[2]+mvp[15];
  if(!(w>1e-9)) return null;
  return {x:(x/w*0.5+0.5)*width,y:(1-(y/w*0.5+0.5))*height,w};
}
function hexColor(hex){ const n=parseInt(String(hex||'#2563eb').replace('#',''),16); return [((n>>16)&255)/255,((n>>8)&255)/255,(n&255)/255,1]; }
function trailRange(count, progress, lengthPercent=100){
  const end=Math.max(2,Math.min(count,Math.floor(clamp(finite(progress,0),0,1)*(count-1))+1));
  const keep=Math.max(2,Math.ceil(count*clamp(finite(lengthPercent,100),10,100)/100));
  const first=Math.max(0,end-keep);
  return {first,count:end-first,end};
}
function separationSeries(scene){
  if(!scene.trails||scene.trails.length<2) return null;
  const a=scene.trails[0], b=scene.trails[1];
  const count=Math.min(a.points,b.points);
  const values=new Float64Array(count), times=new Float64Array(count);
  let max=0;
  for(let i=0;i<count;i+=1){
    const dx=a.positions[i*3]-b.positions[i*3], dy=a.positions[i*3+1]-b.positions[i*3+1], dz=a.positions[i*3+2]-b.positions[i*3+2];
    const d=Math.sqrt(dx*dx+dy*dy+dz*dz); values[i]=d; if(d>max) max=d;
    const dt=a.dt||b.dt||scene.time.dt||0; times[i]=(a.t0||scene.time.start||0)+i*dt;
  }
  return {count,values,times,max,initial:values[0]||0,final:values[count-1]||0};
}

async function createWebGpu(canvas, scene, onLost){
  if(!navigator.gpu) throw new Error('navigator.gpu is absent');
  const adapter=await navigator.gpu.requestAdapter({powerPreference:'high-performance'});
  if(!adapter) throw new Error('no WebGPU adapter');
  const device=await adapter.requestDevice();
  const context=canvas.getContext('webgpu'); if(!context) throw new Error('no WebGPU canvas context');
  const format=navigator.gpu.getPreferredCanvasFormat();
  context.configure({device,format,alphaMode:'opaque',usage:GPUTextureUsage.RENDER_ATTACHMENT|GPUTextureUsage.COPY_SRC});
  const lineModule=device.createShaderModule({code:LINE_WGSL});
  const lineLayout=device.createBindGroupLayout({entries:[{binding:0,visibility:GPUShaderStage.VERTEX|GPUShaderStage.FRAGMENT,buffer:{type:'uniform'}}]});
  const linePipelineLayout=device.createPipelineLayout({bindGroupLayouts:[lineLayout]});
  const linePipeline=device.createRenderPipeline({
    layout:linePipelineLayout, vertex:{module:lineModule,entryPoint:'vs_main',buffers:[{arrayStride:12,attributes:[{shaderLocation:0,offset:0,format:'float32x3'}]}]},
    fragment:{module:lineModule,entryPoint:'fs_main',targets:[{format}]},primitive:{topology:'line-strip'},
    depthStencil:{format:'depth24plus',depthWriteEnabled:true,depthCompare:'less'},
  });
  const pointPipeline=device.createRenderPipeline({
    layout:linePipelineLayout,
    vertex:{module:lineModule,entryPoint:'vs_main',buffers:[{arrayStride:12,attributes:[{shaderLocation:0,offset:0,format:'float32x3'}]}]},
    fragment:{module:lineModule,entryPoint:'fs_main',targets:[{format}]},primitive:{topology:'point-list'},
    depthStencil:{format:'depth24plus',depthWriteEnabled:true,depthCompare:'less'},
  });
  const meshModule=device.createShaderModule({code:MESH_WGSL});
  const meshPipeline=device.createRenderPipeline({
    layout:'auto', vertex:{module:meshModule,entryPoint:'vs_main',buffers:[{arrayStride:28,attributes:[
      {shaderLocation:0,offset:0,format:'float32x3'},{shaderLocation:1,offset:12,format:'float32x3'},{shaderLocation:2,offset:24,format:'float32'}]}]},
    fragment:{module:meshModule,entryPoint:'fs_main',targets:[{format}]},primitive:{topology:'triangle-list',cullMode:'none'},
    depthStencil:{format:'depth24plus',depthWriteEnabled:true,depthCompare:'less'},
  });
  const rawInfo=adapter.info||{}; const isFallback=!!adapter.isFallbackAdapter; const text=`${rawInfo.vendor||''} ${rawInfo.architecture||''} ${rawInfo.device||''} ${rawInfo.description||''}`;
  const software=isFallback||/swiftshader|llvmpipe|softpipe|software|mesa offscreen/i.test(text);
  const info={vendor:rawInfo.vendor||'',architecture:rawInfo.architecture||'',device:rawInfo.device||'',description:rawInfo.description||'',backend:rawInfo.backend||'',isFallbackAdapter:isFallback,software,class:software?'software':'hardware'};
  let resources=null, depth=null, depthSize='';
  function destroyResources(){ if(!resources) return; try{ if(resources.kind==='mesh'){resources.vertex.destroy();resources.uniform.destroy();} else {for(const r of resources.trails){r.positions.destroy();r.pointPositions.destroy();r.uniform.destroy();}} }catch(_){} resources=null; }
  function configure(scene){
    destroyResources();
    if(scene.kind==='mesh'){
      const vertex=device.createBuffer({size:scene.mesh.vertices.byteLength,usage:GPUBufferUsage.VERTEX|GPUBufferUsage.COPY_DST});
      device.queue.writeBuffer(vertex,0,scene.mesh.vertices);
      const uniform=device.createBuffer({size:96,usage:GPUBufferUsage.UNIFORM|GPUBufferUsage.COPY_DST});
      const bindGroup=device.createBindGroup({layout:meshPipeline.getBindGroupLayout(0),entries:[{binding:0,resource:{buffer:uniform}}]});
      resources={kind:'mesh',vertex,uniform,bindGroup,count:scene.mesh.triangleCount*3,field:scene.mesh.field};
    } else {
      resources={kind:'trails',trails:scene.trails.map(t=>{
        const positions=device.createBuffer({size:t.positions.byteLength,usage:GPUBufferUsage.VERTEX|GPUBufferUsage.COPY_DST});
        device.queue.writeBuffer(positions,0,t.positions);
        const pointPositions=device.createBuffer({size:t.positions.byteLength,usage:GPUBufferUsage.VERTEX|GPUBufferUsage.COPY_DST});
        device.queue.writeBuffer(pointPositions,0,t.positions);
        const uniform=device.createBuffer({size:80,usage:GPUBufferUsage.UNIFORM|GPUBufferUsage.COPY_DST});
        const bindGroup=device.createBindGroup({layout:lineLayout,entries:[{binding:0,resource:{buffer:uniform}}]});
        return {positions,pointPositions,uniform,bindGroup,count:t.points,color:hexColor(t.color)};
      })};
    }
  }
  function ensureDepth(width,height){ const key=`${width}x${height}`; if(depth&&depthSize===key) return; if(depth) try{depth.destroy();}catch(_){}; depth=device.createTexture({size:[width,height,1],format:'depth24plus',usage:GPUTextureUsage.RENDER_ATTACHMENT}); depthSize=key; }
  function render(scene,progress,wantRead=false,trailLength=100){
    if(!resources) throw new Error('GPU scene is not configured');
    const width=canvas.width,height=canvas.height; ensureDepth(width,height);
    const {mvp}=cameraMatrices(scene,width/height);
    const encoder=device.createCommandEncoder();
    const texture=context.getCurrentTexture();
    const clear=hexColor(scene.presentation?.background||'#fbfcff');
    const pass=encoder.beginRenderPass({colorAttachments:[{view:texture.createView(),clearValue:{r:clear[0],g:clear[1],b:clear[2],a:1},loadOp:'clear',storeOp:'store'}],depthStencilAttachment:{view:depth.createView(),depthClearValue:1,depthLoadOp:'clear',depthStoreOp:'store'}});
    if(resources.kind==='mesh'){
      const u=new Float32Array(24); u.set(mvp,0); u.set([0.45,0.72,0.53,0],16); u.set([resources.field?resources.field.min:0,resources.field?resources.field.max:1,0,0],20);
      device.queue.writeBuffer(resources.uniform,0,u);
      pass.setPipeline(meshPipeline);pass.setBindGroup(0,resources.bindGroup);pass.setVertexBuffer(0,resources.vertex);pass.draw(resources.count);
    } else {
      pass.setPipeline(linePipeline);
      for(const r of resources.trails){
        const n=Math.max(2,Math.min(r.count,Math.floor(progress*(r.count-1))+1));
        const bytes=new Float32Array(20); bytes.set(mvp,0); bytes.set(r.color,16);
        device.queue.writeBuffer(r.uniform,0,bytes);
        pass.setBindGroup(0,r.bindGroup); pass.setVertexBuffer(0,r.positions); pass.draw(n);
      }
    }
    pass.end();
    let readback=null;
    if(wantRead){
      const aligned=Math.ceil(width*4/256)*256;
      readback={buffer:device.createBuffer({size:aligned*height,usage:GPUBufferUsage.COPY_DST|GPUBufferUsage.MAP_READ}),width,height,aligned,format};
      encoder.copyTextureToBuffer({texture},{buffer:readback.buffer,bytesPerRow:aligned,rowsPerImage:height},[width,height,1]);
    }
    device.queue.submit([encoder.finish()]);
    return readback;
  }
  async function finish(readback){
    await device.queue.onSubmittedWorkDone(); if(!readback) return null;
    await readback.buffer.mapAsync(GPUMapMode.READ);
    const mapped=new Uint8Array(readback.buffer.getMappedRange()); const packed=new Uint8Array(readback.width*readback.height*4); const swap=String(readback.format).startsWith('bgra');
    for(let y=0;y<readback.height;y+=1){ const src=y*readback.aligned,dst=y*readback.width*4; for(let x=0;x<readback.width;x+=1){ const s=src+x*4,d=dst+x*4; packed[d]=mapped[s+(swap?2:0)];packed[d+1]=mapped[s+1];packed[d+2]=mapped[s+(swap?0:2)];packed[d+3]=mapped[s+3]; } }
    readback.buffer.unmap(); readback.buffer.destroy(); return packed;
  }
  device.lost.then(lost=>onLost({reason:lost.reason||'unknown',message:lost.message||''}));
  return {kind:'webgpu',adapterInfo:info,device,configure,render,finish,destroy(){ destroyResources(); try{depth?.destroy();}catch(_){} device.destroy(); }};
}

function createWebGl(canvas,scene){
  const gl=canvas.getContext('webgl2',{antialias:true,alpha:false,preserveDrawingBuffer:true}); if(!gl) throw new Error('no WebGL2 context');
  const vsLine=`#version 300 es\nin vec3 p;uniform mat4 mvp;void main(){gl_Position=mvp*vec4(p,1.0);gl_PointSize=3.0;}`;
  const fsLine=`#version 300 es\nprecision mediump float;uniform vec4 color;out vec4 outColor;void main(){outColor=color;}`;
  const vsMesh=`#version 300 es\nin vec3 p;in vec3 n;in float v;uniform mat4 mvp;out vec3 vn;out float vv;void main(){vn=n;vv=v;gl_Position=mvp*vec4(p,1.0);}`;
  const fsMesh=`#version 300 es\nprecision mediump float;in vec3 vn;in float vv;uniform vec2 range;out vec4 outColor;
  vec3 ramp(float t){vec3 c0=vec3(0.188,0.071,0.231),c1=vec3(0.275,0.420,0.890),c2=vec3(0.157,0.733,0.922),c3=vec3(0.631,0.988,0.235),c4=vec3(1.0,0.780,0.149),c5=vec3(0.812,0.165,0.078);if(t<0.2)return mix(c0,c1,t/0.2);if(t<0.4)return mix(c1,c2,(t-0.2)/0.2);if(t<0.6)return mix(c2,c3,(t-0.4)/0.2);if(t<0.8)return mix(c3,c4,(t-0.6)/0.2);return mix(c4,c5,(t-0.8)/0.2);}void main(){float t=clamp((vv-range.x)/max(1e-9,range.y-range.x),0.0,1.0);t=0.15+0.85*t;float l=0.40+0.60*abs(dot(normalize(vn),normalize(vec3(0.45,0.72,0.53))));outColor=vec4(ramp(t)*l,1.0);}`;
  function shader(type,src){ const s=gl.createShader(type); gl.shaderSource(s,src); gl.compileShader(s); if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)||'shader compile failed'); return s; }
  function program(vs,fs){ const p=gl.createProgram(); gl.attachShader(p,shader(gl.VERTEX_SHADER,vs)); gl.attachShader(p,shader(gl.FRAGMENT_SHADER,fs)); gl.linkProgram(p); if(!gl.getProgramParameter(p,gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p)||'program link failed'); return p; }
  const lineProgram=program(vsLine,fsLine), meshProgram=program(vsMesh,fsMesh);
  const locLineP=gl.getAttribLocation(lineProgram,'p'), locLineM=gl.getUniformLocation(lineProgram,'mvp'), locLineC=gl.getUniformLocation(lineProgram,'color');
  const locMeshP=gl.getAttribLocation(meshProgram,'p'), locMeshN=gl.getAttribLocation(meshProgram,'n'), locMeshV=gl.getAttribLocation(meshProgram,'v'), locMeshM=gl.getUniformLocation(meshProgram,'mvp'), locMeshR=gl.getUniformLocation(meshProgram,'range');
  let resources=null;
  function configure(scene){ if(resources){ if(resources.kind==='mesh') gl.deleteBuffer(resources.buffer); else for(const b of resources.trails){gl.deleteBuffer(b.buffer);gl.deleteBuffer(b.pointBuffer);} }
    if(scene.kind==='mesh'){ const buffer=gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER,buffer); gl.bufferData(gl.ARRAY_BUFFER,scene.mesh.vertices,gl.STATIC_DRAW); resources={kind:'mesh',buffer,count:scene.mesh.triangleCount*3,field:scene.mesh.field}; }
    else resources={kind:'trails',trails:scene.trails.map(t=>{ const buffer=gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER,buffer); gl.bufferData(gl.ARRAY_BUFFER,t.positions,gl.STATIC_DRAW); const pointBuffer=gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER,pointBuffer); gl.bufferData(gl.ARRAY_BUFFER,t.positions,gl.STATIC_DRAW); return {buffer,pointBuffer,count:t.points,color:hexColor(t.color)}; })};
  }
  function render(scene,progress,trailLength=100){ const width=canvas.width,height=canvas.height; gl.viewport(0,0,width,height); const clear=hexColor(scene.presentation?.background||'#fbfcff'); gl.clearColor(clear[0],clear[1],clear[2],1); gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL); const {mvp}=cameraMatrices(scene,width/height);
    if(resources.kind==='mesh'){ gl.useProgram(meshProgram);gl.uniformMatrix4fv(locMeshM,false,mvp);gl.uniform2f(locMeshR,resources.field?resources.field.min:0,resources.field?resources.field.max:1);gl.bindBuffer(gl.ARRAY_BUFFER,resources.buffer);gl.enableVertexAttribArray(locMeshP);gl.vertexAttribPointer(locMeshP,3,gl.FLOAT,false,28,0);gl.enableVertexAttribArray(locMeshN);gl.vertexAttribPointer(locMeshN,3,gl.FLOAT,false,28,12);gl.enableVertexAttribArray(locMeshV);gl.vertexAttribPointer(locMeshV,1,gl.FLOAT,false,28,24);gl.drawArrays(gl.TRIANGLES,0,resources.count); }
    else { gl.useProgram(lineProgram);gl.enableVertexAttribArray(locLineP);gl.uniformMatrix4fv(locLineM,false,mvp);for(const b of resources.trails){const range=trailRange(b.count,progress,trailLength);gl.bindBuffer(gl.ARRAY_BUFFER,b.buffer);gl.vertexAttribPointer(locLineP,3,gl.FLOAT,false,0,0);gl.uniform4fv(locLineC,b.color);gl.drawArrays(gl.LINE_STRIP,range.first,range.count);gl.bindBuffer(gl.ARRAY_BUFFER,b.pointBuffer);gl.vertexAttribPointer(locLineP,3,gl.FLOAT,false,0,0);gl.drawArrays(gl.POINTS,range.first,range.count);} }
  }
  function readPixels(){ const width=canvas.width,height=canvas.height; const raw=new Uint8Array(width*height*4); gl.readPixels(0,0,width,height,gl.RGBA,gl.UNSIGNED_BYTE,raw); const flipped=new Uint8Array(raw.length); for(let y=0;y<height;y+=1) flipped.set(raw.subarray((height-1-y)*width*4,(height-y)*width*4),y*width*4); return flipped; }
  return {kind:'webgl',adapterInfo:{vendor:'',architecture:'',class:'webgl2'},configure,render,readPixels,destroy(){ if(resources){ if(resources.kind==='mesh') gl.deleteBuffer(resources.buffer); else for(const b of resources.trails) gl.deleteBuffer(b.buffer); } if(resources&&resources.kind!=='mesh') for(const b of resources.trails){gl.deleteBuffer(b.pointBuffer);} gl.deleteProgram(lineProgram); gl.deleteProgram(meshProgram); }};
}

function base64Bytes(bytes){ let binary=''; const chunk=0x8000; for(let i=0;i<bytes.length;i+=chunk) binary+=String.fromCharCode.apply(null,bytes.subarray(i,i+chunk)); return btoa(binary); }

export async function mount(el,rawScene,opts={}){
  ensureStyle();
  if(!el.dataset.mtReady){
    el.innerHTML=`<div class="mu-traj3d"><div class="mt-head"><strong class="mt-title"></strong><span class="mt-mode"></span></div><div class="mt-wrap"><canvas class="mt-gpu" aria-label="3D trajectory"></canvas><canvas class="mt-gl" aria-label="3D trajectory fallback" hidden></canvas><canvas class="mt-overlay" role="img"></canvas><div class="mt-tip" role="status"></div></div><div class="mt-parameters"></div><div class="mt-plots"><div class="mt-plot-card"><span class="mt-time-label">z(t) · reference and perturbed</span><canvas class="mt-chart mt-time-chart" role="img" aria-label="State versus time"></canvas></div><div class="mt-plot-card"><span class="mt-sep-label">separation |Δ(t)| · log₁₀</span><canvas class="mt-chart mt-sep-chart" role="img" aria-label="Trajectory separation versus time"></canvas></div></div><div class="mt-controls"><button data-a="play" type="button">Pause</button><button data-a="start" type="button">Start</button><button data-a="step-back" type="button">−1</button><button data-a="step" type="button">+1</button><button data-a="reset" type="button">Reset view</button><label class="mt-trail">Trail <input data-a="trail-length" type="range" min="10" max="100" step="5" value="100" aria-label="Visible trail length percent"><span class="mt-trail-value">100%</span></label><input class="mt-time" data-a="time" type="range" min="0" max="1" step="0.001" aria-label="Trajectory time"><span class="mt-clock"></span><span class="mt-status"></span></div></div>`;
    el.dataset.mtReady='1';
  }
  const root=el.querySelector('.mu-traj3d'), gpuCanvas=el.querySelector('.mt-gpu'), glCanvas=el.querySelector('.mt-gl'), overlay=el.querySelector('.mt-overlay'), ctx=overlay.getContext('2d'), tip=el.querySelector('.mt-tip'), status=el.querySelector('.mt-status'), clock=el.querySelector('.mt-clock'), range=el.querySelector('[data-a=time]'), trailRangeInput=el.querySelector('[data-a=trail-length]'), trailValue=el.querySelector('.mt-trail-value'), timeChart=el.querySelector('.mt-time-chart'), sepChart=el.querySelector('.mt-sep-chart');
  const onEvent=typeof opts.onEvent==='function'?opts.onEvent:()=>{};
  const onParameterChange=typeof opts.onParameterChange==='function'?opts.onParameterChange:null;
  let scene=normalizeScene(rawScene);
  let gpu=null,gl=null,mode='canvas',fallbackReason='',destroyed=false,raf=0,lastTick=0;
  const state={time:clamp(finite(opts.time,0),0,scene.time.duration),playing:scene.kind==='mesh'?false:opts.autoplay!==false,trailLength:clamp(finite(opts.trailLength,100),10,100),selectedMarker:opts.selectedMarker||scene.selectedMarker||null,lastRenderMs:null,renderSamples:[],startupMs:null,interactionSamples:[],hover:null,drag:null,deviceLost:null,lastEvent:null};
  const size=()=>{ const rect=gpuCanvas.parentElement.getBoundingClientRect(); const cssW=Math.max(320,rect.width),cssH=Math.max(320,rect.height); let dpr=clamp(window.devicePixelRatio||1,1,MAX_DPR),w=Math.round(cssW*dpr),h=Math.round(cssH*dpr); if(w>MAX_FRAMEBUFFER_DIM||h>MAX_FRAMEBUFFER_DIM){ const s=Math.min(MAX_FRAMEBUFFER_DIM/w,MAX_FRAMEBUFFER_DIM/h); w=Math.floor(w*s);h=Math.floor(h*s);dpr=w/cssW; } for(const c of [gpuCanvas,glCanvas,overlay]){ c.width=w;c.height=h;c.style.width='100%';c.style.height='100%'; } return {cssW,cssH,w,h,dpr}; };
  const activeCanvas=()=>mode==='webgpu'?gpuCanvas:mode==='webgl'?glCanvas:overlay;
  const progress=()=>clamp((state.time-scene.time.start)/scene.time.duration,0,1);
  const emit=(kind,extra={})=>{ const event={schema:'soil.trajectory3d.event.v1',kind,time:state.time,progress:progress(),...extra,ts:Date.now()}; state.lastEvent=event; onEvent(event); return event; };
  const fieldRamp=(t)=>{ t=clamp(finite(t,0),0,1); t=0.15+0.85*t; const stops=[[48,18,59],[70,107,227],[40,187,235],[56,231,153],[161,252,60],[255,199,38],[255,99,31],[207,42,20],[122,4,3]].map(c=>c.map(x=>x/255)); const u=t*8, i=Math.min(7,Math.floor(u)), a=stops[i], b=stops[i+1], k=u-i; return [a[0]+(b[0]-a[0])*k,a[1]+(b[1]-a[1])*k,a[2]+(b[2]-a[2])*k]; };
  const updateChrome=()=>{ const mesh=scene.kind==='mesh'; const count=mesh?scene.mesh.triangleCount:scene.trails.reduce((n,x)=>n+x.points,0); range.style.display=mesh?'none':''; clock.style.display=mesh?'none':''; for(const k of ['play','start','step-back','step']) el.querySelector(`[data-a=${k}]`).style.display=mesh?'none':''; if(!mesh){ range.max=String(scene.time.duration); range.value=String(clamp(state.time,0,scene.time.duration)); const t=state.time; clock.textContent=`t=${t.toFixed(3)} / ${scene.time.duration.toFixed(3)} ${scene.units.t||'s'}`; if(trailRangeInput){trailRangeInput.value=String(state.trailLength);trailRangeInput.disabled=false;} if(trailValue) trailValue.textContent=`${Math.round(state.trailLength)}%`; } else { if(trailRangeInput) trailRangeInput.disabled=true; } const a=gpu?.adapterInfo||{}; const at=a.vendor||a.architecture?` · ${a.vendor||''} ${a.architecture||''}`.trimEnd():''; status.textContent=`${mode==='webgpu'?'WebGPU':mode==='webgl'?'WebGL2':'Canvas2D fallback'}${at} · ${count.toLocaleString()} ${mesh?'tris':'pts'} · ${state.lastRenderMs==null?'—':state.lastRenderMs.toFixed(2)} ms`; status.classList.toggle('mt-fallback',mode==='canvas'); el.querySelector('[data-a=play]').textContent=state.playing?'Pause':'Play'; el.querySelector('.mt-title').textContent=scene.title; el.querySelector('.mt-mode').innerHTML=`<b>${esc(scene.provider)}</b> · ${esc(scene.schema)} · ${mesh?`${scene.mesh.vertexCount} verts / ${scene.mesh.triangleCount} tris`:`${scene.trails.length} trails`} · ${esc(scene.parameters?.model||scene.provenance?.model||(mesh?(scene.mesh.field?.label||'mesh'):'trajectory'))}`; if(state.deviceLost) status.textContent=`WebGPU device lost (${state.deviceLost.reason}); ${mode==='webgl'?'WebGL2':'Canvas2D'} fallback`; };
  const drawOverlay=()=>{
    const w=overlay.width, h=overlay.height, matrices=cameraMatrices(scene,w/h); ctx.setTransform(1,0,0,1,0,0); ctx.clearRect(0,0,w,h);
    const scale=w/Math.max(1,gpuCanvas.parentElement.clientWidth); const f=(n)=>n*scale;
    const fg=scene.presentation?.foreground||'#334155';
    if(mode==='canvas'&&scene.kind==='mesh'){
      const verts=scene.mesh.vertices, field=scene.mesh.field, light=[0.45,0.72,0.53], ll=Math.hypot(...light)||1;
      const tris=[];
      for(let t=0;t<scene.mesh.triangleCount;t+=1){ const o=t*7; const n=[verts[o+3],verts[o+4],verts[o+5]]; const p0=projectPoint(matrices.mvp,[verts[o],verts[o+1],verts[o+2]],w,h); const o1=o+7,p1=projectPoint(matrices.mvp,[verts[o1],verts[o1+1],verts[o1+2]],w,h); const o2=o+14,p2=projectPoint(matrices.mvp,[verts[o2],verts[o2+1],verts[o2+2]],w,h); if(!p0||!p1||!p2) continue; const depth=(p0.w+p1.w+p2.w)/3; const t0=field?clamp((verts[o+6]-field.min)/Math.max(1e-9,field.max-field.min),0,1):0.5; const c=fieldRamp(t0); const shade=0.40+0.60*Math.abs((n[0]*light[0]+n[1]*light[1]+n[2]*light[2])/ll); tris.push({depth,p0,p1,p2,color:`rgb(${Math.round(c[0]*shade*255)},${Math.round(c[1]*shade*255)},${Math.round(c[2]*shade*255)})`}); }
      tris.sort((a,b)=>b.depth-a.depth);
      for(const tri of tris){ ctx.beginPath();ctx.moveTo(tri.p0.x,tri.p0.y);ctx.lineTo(tri.p1.x,tri.p1.y);ctx.lineTo(tri.p2.x,tri.p2.y);ctx.closePath();ctx.fillStyle=tri.color;ctx.fill();ctx.strokeStyle=tri.color;ctx.lineWidth=Math.max(0.35,f(0.5));ctx.stroke(); }
    } else if(mode==='canvas'){
      for(const trail of scene.trails){ ctx.beginPath(); let started=false; for(let i=0;i<trail.points;i+=1){ const p=projectPoint(matrices.mvp,[trail.positions[i*3],trail.positions[i*3+1],trail.positions[i*3+2]],w,h); if(!p){started=false;continue;} if(!started){ctx.moveTo(p.x,p.y);started=true;} else ctx.lineTo(p.x,p.y); } ctx.strokeStyle=trail.color; ctx.lineWidth=Math.max(1.2,f(1.5)); ctx.stroke(); }
    }
    // Optional articulated-link overlay. Positions are native provider FK
    // frames; the renderer only projects and draws them.
    if(scene.articulation&&scene.articulation.frames.length){
      const frames=scene.articulation.frames;
      const idx=Math.min(frames.length-1,Math.max(0,Math.round(progress()*(frames.length-1))));
      const frame=frames[idx];
      const line=(a,b,color,width)=>{ const p0=projectPoint(matrices.mvp,a,w,h),p1=projectPoint(matrices.mvp,b,w,h); if(!p0||!p1) return; ctx.lineCap='round'; ctx.beginPath();ctx.moveTo(p0.x,p0.y);ctx.lineTo(p1.x,p1.y);ctx.strokeStyle='rgba(248,250,252,.92)';ctx.lineWidth=Math.max(width+4,f(2));ctx.stroke();ctx.strokeStyle=color;ctx.lineWidth=Math.max(width,f(1));ctx.stroke(); };
      for(const link of frame.links) line(link.from,link.to,link.color,f(6));
      for(const joint of frame.joints){ const p=projectPoint(matrices.mvp,joint.position,w,h); if(!p) continue; ctx.beginPath();ctx.arc(p.x,p.y,Math.max(4,f(8)),0,Math.PI*2);ctx.fillStyle=joint.color;ctx.fill();ctx.lineWidth=Math.max(1.5,f(2));ctx.strokeStyle='#f8fafc';ctx.stroke(); ctx.font=`${Math.round(f(11))}px ui-sans-serif,system-ui`;ctx.fillStyle='#e2e8f0';ctx.fillText(joint.label,p.x+10*scale,p.y-10*scale); }
      if(scene.articulation.target){ const p=projectPoint(matrices.mvp,scene.articulation.target,w,h); if(p){ ctx.setLineDash([f(5),f(4)]);ctx.beginPath();ctx.arc(p.x,p.y,Math.max(7,f(13)),0,Math.PI*2);ctx.strokeStyle='#f59e0b';ctx.lineWidth=Math.max(2,f(2.5));ctx.stroke();ctx.setLineDash([]);ctx.font=`${Math.round(f(11))}px ui-sans-serif,system-ui`;ctx.fillStyle='#fbbf24';ctx.fillText('target',p.x+12*scale,p.y+18*scale); } }
      ctx.fillStyle='#94a3b8';ctx.font=`${Math.round(f(10.5))}px ui-monospace,monospace`;ctx.fillText(`articulation ${idx+1}/${frames.length}`,f(16),h-f(34));
    }
    // Feature/DFM marker overlay. This is presentation only: positions and
    // labels come from Transmog's recovered surface/feature records.
    if(scene.kind==='mesh' && scene.markers.length){
      for(const marker of scene.markers){
        const p=projectPoint(matrices.mvp,marker.position,w,h); if(!p) continue;
        const selected=state.selectedMarker===marker.id;
        ctx.beginPath();ctx.arc(p.x,p.y,Math.max(3,f(selected?7:5)),0,Math.PI*2);ctx.fillStyle=marker.color;ctx.globalAlpha=selected?1:0.82;ctx.fill();ctx.globalAlpha=1;ctx.lineWidth=Math.max(1,f(selected?2.4:1.2));ctx.strokeStyle=selected?'#0f172a':'#ffffff';ctx.stroke();
        if(selected){ ctx.font=`${Math.round(f(11))}px ui-sans-serif,system-ui`; const text=marker.label.length>48?marker.label.slice(0,45)+'…':marker.label; const tw=ctx.measureText(text).width; ctx.fillStyle='rgba(15,23,42,.92)';ctx.fillRect(p.x+10*scale,p.y-10*scale,tw+10*scale,17*scale);ctx.fillStyle='#f8fafc';ctx.fillText(text,p.x+15*scale,p.y+2*scale); }
      }
    }
    // Optional axes/bounds; presentation presets may disable them.
    if(!scene.presentation||scene.presentation.showBounds!==false){
    const b=scene.bounds, c=[[b.x[0],b.y[0],b.z[0]],[b.x[1],b.y[0],b.z[0]],[b.x[1],b.y[1],b.z[0]],[b.x[0],b.y[1],b.z[0]],[b.x[0],b.y[0],b.z[1]],[b.x[1],b.y[0],b.z[1]],[b.x[1],b.y[1],b.z[1]],[b.x[0],b.y[1],b.z[1]]].map(p=>projectPoint(matrices.mvp,p,w,h));
    const edges=[[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]]; ctx.strokeStyle='rgba(148,163,184,.5)'; ctx.lineWidth=Math.max(1,f(0.8)); ctx.beginPath(); for(const [i,j] of edges){ if(c[i]&&c[j]){ ctx.moveTo(c[i].x,c[i].y);ctx.lineTo(c[j].x,c[j].y); } } ctx.stroke();
    ctx.font=`${Math.round(f(11))}px ui-sans-serif,system-ui`; ctx.fillStyle='#64748b';
    for(const tick of niceTicks(scene.bounds.z[0],scene.bounds.z[1],5)){ const p=projectPoint(matrices.mvp,[scene.bounds.x[0],scene.bounds.y[0],tick],w,h); if(p) ctx.fillText(fmt(tick),p.x-40*scale,p.y+3*scale); }
    }
    ctx.fillStyle=fg; ctx.font=`${Math.round(f(12))}px ui-sans-serif,system-ui`;
    const legendY=f(18); let legendX=f(16);
    if(scene.kind==='mesh'){ const field=scene.mesh.field; if(field){ const grad=ctx.createLinearGradient(legendX,0,legendX+110*scale,0); for(let i=0;i<=5;i+=1){const c=fieldRamp(i/5);grad.addColorStop(i/5,`rgb(${Math.round(c[0]*255)},${Math.round(c[1]*255)},${Math.round(c[2]*255)})`);} ctx.fillStyle=grad;ctx.fillRect(legendX,legendY-9*scale,110*scale,10*scale);ctx.fillStyle=fg;ctx.fillText(`${field.label} ${fmt(field.min)}–${fmt(field.max)} ${field.unit}`,legendX+118*scale,legendY); } }
    else for(const trail of scene.trails){ ctx.fillStyle=trail.color;ctx.fillRect(legendX,legendY-9*scale,10*scale,10*scale);ctx.fillStyle=fg;ctx.fillText(`${trail.label} · ${trail.points} pts`,legendX+15*scale,legendY);legendX+=f(170); }
    // Current point marker and hover readout.
    if(scene.kind!=='mesh') for(const trail of scene.trails){ const idx=Math.min(trail.points-1,Math.max(0,Math.floor(progress()*(trail.points-1)))); const p=projectPoint(matrices.mvp,[trail.positions[idx*3],trail.positions[idx*3+1],trail.positions[idx*3+2]],w,h); if(p){ ctx.fillStyle=trail.color;ctx.beginPath();ctx.arc(p.x,p.y,Math.max(2,f(3)),0,Math.PI*2);ctx.fill(); } }
    const params=scene.kind==='mesh'?(scene.mesh.field?`${scene.mesh.field.method||'field'} · ${scene.mesh.field.source||''}`:''):(scene.parametersSchema.length?scene.parametersSchema.map(p=>`${p.name}=${fmt(p.value)}${p.unit?' '+p.unit:''}`).join(' · '):'');
    ctx.fillStyle=fg; ctx.font=`${Math.round(f(10.5))}px ui-monospace,monospace`; ctx.fillText(params, f(16), h-f(18)); ctx.textAlign='right'; ctx.fillText(`orbit: drag · pan: shift+drag · zoom: wheel · ${scene.units.x||'x'}, ${scene.units.y||'y'}, ${scene.units.z||'z'}`,w-f(16),h-f(18));ctx.textAlign='left';
  };
  const chartContext=(canvas,hCss=104)=>{
    if(!canvas) return null;
    const rect=canvas.parentElement.getBoundingClientRect(); const dpr=clamp(window.devicePixelRatio||1,1,MAX_DPR);
    const width=Math.max(180,Math.round(rect.width*dpr)), height=Math.max(80,Math.round(hCss*dpr));
    if(canvas.width!==width||canvas.height!==height){canvas.width=width;canvas.height=height;}
    const c=canvas.getContext('2d'); c.setTransform(dpr,0,0,dpr,0,0); const w=width/dpr,h=height/dpr;
    c.clearRect(0,0,w,h); return {ctx:c,w,h};
  };
  const drawChartPanel=(canvas,title,series,logScale=false)=>{
    const chart=chartContext(canvas); if(!chart) return;
    const {ctx:c,w,h}=chart; const pad={l:34,r:10,t:8,b:18}; const iw=Math.max(1,w-pad.l-pad.r), ih=Math.max(1,h-pad.t-pad.b);
    c.fillStyle='#fbfcff';c.fillRect(0,0,w,h);
    c.strokeStyle='#e2e8f0';c.lineWidth=1;c.strokeRect(.5,.5,w-1,h-1);
    let lo=Infinity,hi=-Infinity;
    const value=(d)=>logScale?Math.log10(Math.max(1e-12,d)):d;
    for(const s of series) for(const v of s.values){const n=value(v); if(Number.isFinite(n)){lo=Math.min(lo,n);hi=Math.max(hi,n);}}
    if(!Number.isFinite(lo)||!Number.isFinite(hi)){lo=0;hi=1;}
    if(!(hi>lo)){hi=lo+1;}
    const padY=(hi-lo)*0.08; lo-=padY; hi+=padY;
    const x=(i,n)=>pad.l+(n<=1?0:i/(n-1))*iw;
    const y=(v)=>pad.t+(1-(value(v)-lo)/(hi-lo))*ih;
    c.strokeStyle='#eef2f7';c.beginPath();
    for(let k=0;k<=3;k+=1){const yy=pad.t+ih*k/3;c.moveTo(pad.l,yy);c.lineTo(pad.l+iw,yy);} c.stroke();
    c.font='9.5px ui-monospace,monospace';c.fillStyle='#64748b';
    const label=(v)=>logScale?`${v.toFixed(1)}`:(Math.abs(v)>=100?v.toFixed(0):v.toFixed(1));
    c.fillText(label(hi),2,pad.t+7);c.fillText(label(lo),2,pad.t+ih);
    for(const s of series){
      c.beginPath(); for(let i=0;i<s.values.length;i+=1){const px=x(i,s.values.length),py=y(s.values[i]); if(i===0)c.moveTo(px,py);else c.lineTo(px,py);} c.strokeStyle=s.color;c.lineWidth=1.5;c.stroke();
    }
    const current=clamp(progress(),0,1); const cx=pad.l+current*iw;
    c.strokeStyle='rgba(37,99,235,.55)';c.setLineDash([3,3]);c.beginPath();c.moveTo(cx,pad.t);c.lineTo(cx,pad.t+ih);c.stroke();c.setLineDash([]);
    for(const s of series){const idx=Math.min(s.values.length-1,Math.max(0,Math.floor(current*(s.values.length-1)))); const py=y(s.values[idx]);c.fillStyle=s.color;c.beginPath();c.arc(cx,py,2.5,0,Math.PI*2);c.fill();}
    c.fillStyle='#475569';c.font='9.5px ui-monospace,monospace';c.fillText(title,pad.l+4,pad.t+9);
  };
  const drawPlots=()=>{
    if(scene.kind==='mesh'||!scene.trails.length) return;
    const a=scene.trails[0], b=scene.trails[1]||scene.trails[0];
    const zs=[{values:Array.from({length:a.points},(_,i)=>a.positions[i*3+2]),color:a.color},{values:Array.from({length:b.points},(_,i)=>b.positions[i*3+2]),color:b.color}];
    drawChartPanel(timeChart,'z(t)',zs,false);
    const sep=separationSeries(scene);
    if(sep){ drawChartPanel(sepChart,`log₁₀ |Δ| · final ${fmt(sep.final)}`, [{values:Array.from(sep.values),color:'#7c3aed'}], true); if(el.querySelector('.mt-sep-label')) el.querySelector('.mt-sep-label').textContent=`separation |Δ(t)| · log₁₀ · final ${fmt(sep.final)}`; }
  };
  const pointerData=(event)=>{ const box=activeCanvas().getBoundingClientRect(); return {x:event.clientX-box.left,y:event.clientY-box.top,w:box.width,h:box.height}; };
  const renderFrame=async(options={})=>{
    if(destroyed) throw new Error('trajectory is destroyed');
    const start=performance.now(); let readback=null,pixels=null;
    if(mode==='webgpu'&&gpu){ readback=gpu.render(scene,progress(),!!options.readPixels,state.trailLength); pixels=gpu&&readback?await gpu.finish(readback):(gpu?(await gpu.finish(null),null):null); }
    else if(mode==='webgl'&&gl){ gl.render(scene,progress(),state.trailLength); if(options.readPixels) pixels=gl.readPixels(); }
    drawOverlay(); drawPlots(); state.lastRenderMs=performance.now()-start; state.renderSamples.push(state.lastRenderMs); if(state.renderSamples.length>240) state.renderSamples.shift(); updateChrome(); return {time:state.time,progress:progress(),ms:state.lastRenderMs,mode,pixels};
  };
  const setTime=async(time,options={})=>{ let t=finite(time,0); if(scene.time.loop) t=((t-scene.time.start)%scene.time.duration+scene.time.duration)%scene.time.duration+scene.time.start; else t=clamp(t,scene.time.start,scene.time.start+scene.time.duration); state.time=t; state.playing=false; cancelAnimationFrame(raf); const r=await renderFrame(options); emit('seek'); return r; };
  const schedule=()=>{ cancelAnimationFrame(raf); if(destroyed||!state.playing) return; raf=requestAnimationFrame(async now=>{ if(destroyed||!state.playing) return; const dt=Math.max(0,now-(lastTick||now)); lastTick=now; let next=state.time+dt/1000; const end=scene.time.start+scene.time.duration; if(next>end) next=scene.time.loop?scene.time.start+((next-scene.time.start)%scene.time.duration):end; if(next>=end&&!scene.time.loop){state.playing=false;} state.time=next; try{await renderFrame();}catch(e){fallback(e);} if(state.playing) schedule(); }); };
  const play=()=>{state.playing=true;lastTick=performance.now();emit('play');updateChrome();schedule();};
  const pause=()=>{state.playing=false;cancelAnimationFrame(raf);emit('pause');updateChrome();};
  const fallback=(error)=>{ if(destroyed) return; fallbackReason=error?.message?String(error.message):String(error||'renderer unavailable'); state.deviceLost=state.deviceLost||{reason:mode==='webgpu'?'device':'error',message:fallbackReason}; if(gpu){try{gpu.destroy();}catch(_){} gpu=null;} if(gl){try{gl.destroy();}catch(_){} gl=null;} mode='canvas'; gpuCanvas.hidden=true;glCanvas.hidden=true;drawOverlay();drawPlots();updateChrome();emit('fallback',{reason:fallbackReason}); };
  const configureRenderers=async()=>{ size(); try{ gpu=await createWebGpu(gpuCanvas,scene,lost=>{state.deviceLost=lost;fallback(new Error(`device lost: ${lost.reason||'unknown'}`));}); gpu.configure(scene); mode='webgpu'; gpuCanvas.hidden=false;glCanvas.hidden=true;return; }catch(e){fallbackReason=e?.message?String(e.message):String(e);} try{ gl=createWebGl(glCanvas,scene); gl.configure(scene); mode='webgl'; gpuCanvas.hidden=true;glCanvas.hidden=false;return; }catch(e){fallbackReason=`${fallbackReason}; ${e?.message||e}`;} mode='canvas';gpuCanvas.hidden=true;glCanvas.hidden=true; };
  const syncParameters=()=>{ const host=el.querySelector('.mt-parameters'); const key=scene.parametersSchema.map((p)=>`${p.name}:${p.label}:${p.unit}:${p.min}:${p.max}:${p.step}:${p.type}`).join('|'); if(host.dataset.schemaKey!==key){ host.innerHTML=''; host.dataset.schemaKey=key; for(const p of scene.parametersSchema){ const label=document.createElement('label'); label.textContent=`${p.label} (${p.unit||'—'})`; const input=document.createElement('input'); input.type=p.type==='range'?'range':'number'; if(p.type==='range'){input.min=String(p.min);input.max=String(p.max);input.step=String(p.step);} input.dataset.param=p.name; input.addEventListener('change',async()=>{ const value=Number(input.value); const next={...scene.parameters,[p.name]:value}; p.value=value; emit('parameter',{parameter:p.name,value,phase:'commit'}); if(onParameterChange) await onParameterChange(p.name,value,scene); if(typeof opts.recompute==='function'){ try{ const nextScene=await opts.recompute(next,scene); if(nextScene) await api.replaceScene(nextScene,{preserve:{time:state.time,camera:scene.camera}}); }catch(e){ fallbackReason=`recompute: ${e?.message||e}`; updateChrome(); emit('recompute-failed',{reason:fallbackReason}); } } }); label.appendChild(input);host.appendChild(label);} } for(const p of scene.parametersSchema){ const input=host.querySelector(`input[data-param="${p.name}"]`); if(input && document.activeElement!==input) input.value=String(p.value); } };
  const validateProbe=()=>{ const probe=scene.probe; if(!probe) return null; const indices=Array.isArray(probe.indices)?probe.indices:[]; const ref=Array.isArray(probe.reference)?probe.reference:[]; const per=Array.isArray(probe.perturbed)?probe.perturbed:[]; let max=0,count=0; for(let k=0;k<indices.length;k+=1){ const i=Math.floor(finite(indices[k],0)); for(let t=0;t<Math.min(scene.trails.length,2);t+=1){ const expected=(t===0?ref:per)[k]; const trail=scene.trails[t]; if(!expected||!trail||i>=trail.points) continue; const p=[trail.positions[i*3],trail.positions[i*3+1],trail.positions[i*3+2]]; max=Math.max(max,Math.abs(p[0]-finite(expected[0])),Math.abs(p[1]-finite(expected[1])),Math.abs(p[2]-finite(expected[2]))); count+=1; } } return {ok:max<=1e-5,max_abs_error:max,points:count,schema:'soil.trajectory3d.probe_validation.v1'}; };
  const api={
    get scene(){return scene;}, state, canvas:activeCanvas(), overlay,
    get mode(){return mode;}, get fallbackReason(){return fallbackReason;}, get adapterInfo(){return gpu?.adapterInfo||gl?.adapterInfo||null;},
    renderFrame,setTime,play,pause,
    resetView(){ scene.camera={...scene.camera,target:[(scene.bounds.x[0]+scene.bounds.x[1])/2,(scene.bounds.y[0]+scene.bounds.y[1])/2,(scene.bounds.z[0]+scene.bounds.z[1])/2],yaw:0.62,pitch:0.36,distance:1.9,zoom:1}; emit('reset-view'); return renderFrame(); },
    async selectMarker(id){ state.selectedMarker=id==null?null:String(id); scene.selectedMarker=state.selectedMarker; emit('select-marker',{id:state.selectedMarker}); return renderFrame(); },
    async replaceScene(next,options={}){ const preserve=options.preserve||{}; scene=normalizeScene(next); if(preserve.time!=null) state.time=clamp(preserve.time,scene.time.start,scene.time.start+scene.time.duration); if(preserve.camera) scene.camera={...scene.camera,...preserve.camera}; if(preserve.trailLength!=null) state.trailLength=clamp(finite(preserve.trailLength,state.trailLength),10,100); if(preserve.selectedMarker!==undefined) state.selectedMarker=preserve.selectedMarker; if(mode==='webgpu'&&gpu) gpu.configure(scene); else if(mode==='webgl'&&gl) gl.configure(scene); syncParameters(); await renderFrame(); return scene; },
    pickAt(clientX,clientY){ if(scene.kind==='mesh') return {hit:null,ms:0}; const p=pointerData({clientX,clientY}); const {mvp}=cameraMatrices(scene,overlay.width,overlay.height); let best=null,bd=18*Math.max(1,overlay.width/Math.max(1,p.w)); for(const trail of scene.trails){ const idx=Math.min(trail.points-1,Math.max(0,Math.floor(progress()*(trail.points-1)))); const q=projectPoint(mvp,[trail.positions[idx*3],trail.positions[idx*3+1],trail.positions[idx*3+2]],overlay.width,overlay.height); if(!q) continue; const d=Math.hypot(q.x-p.x*overlay.width/p.w,q.y-p.y*overlay.height/p.h); if(d<bd){bd=d;best={trail:trail.id,label:trail.label,index:idx,time:trail.t0+idx*trail.dt,point:[trail.positions[idx*3],trail.positions[idx*3+1],trail.positions[idx*3+2]]};} } return best?{hit:best,ms:0}:{hit:null,ms:0}; },
    screenPoint(trailId,index){ if(scene.kind==='mesh') return null; const trail=scene.trails.find(t=>t.id===trailId); if(!trail) return null; const i=clamp(Math.floor(index),0,trail.points-1); const {mvp}=cameraMatrices(scene,overlay.width,overlay.height); return projectPoint(mvp,[trail.positions[i*3],trail.positions[i*3+1],trail.positions[i*3+2]],overlay.width,overlay.height); },
    validateProbe,
    async readPixels(){ return (await renderFrame({readPixels:true})).pixels; },
    readPixelsBase64(){ return api.readPixels().then(p=>p?base64Bytes(p):null); },
    evidence(){ const sorted=state.renderSamples.slice(-90).sort((a,b)=>a-b); const p50=sorted.length?sorted[Math.floor(sorted.length/2)]:null; const p95=sorted.length?sorted[Math.min(sorted.length-1,Math.floor(sorted.length*0.95))]:null; return {schema:'soil.trajectory3d.gpu_evidence.v1',mode,backend:mode==='webgpu'?'WebGPU':mode==='webgl'?'WebGL2':'Canvas2D',adapter:gpu?.adapterInfo||gl?.adapterInfo||null,fallbackReason:mode==='canvas'?fallbackReason:null,deviceLost:state.deviceLost,startup_ms:state.startupMs,highDpi:{cssWidth:gpuCanvas.parentElement.clientWidth,cssHeight:gpuCanvas.parentElement.clientHeight,framebufferWidth:gpuCanvas.width,framebufferHeight:gpuCanvas.height,devicePixelRatio:window.devicePixelRatio||1,cap:MAX_FRAMEBUFFER_DIM},scene:{schema:scene.schema,kind:scene.kind||'trajectory',trails:scene.trails.length,points:scene.kind==='mesh'?scene.mesh.triangleCount:scene.trails.reduce((n,t)=>n+t.points,0),duration_s:scene.time.duration,fps:scene.time.fps,parameters:scene.parameters,provenance:scene.provenance,field:scene.kind==='mesh'?scene.mesh.field:null,bounds:scene.bounds,markers:scene.kind==='mesh'?scene.markers.length:0,selected_marker:state.selectedMarker,trail_length_percent:state.trailLength,gpu_buffers:scene.kind==='mesh'?{mesh:true}:{line:true,point:true},charts:scene.kind==='mesh'?[]:['z-time','separation-log10'],separation:scene.kind==='mesh'?null:(()=>{const s=separationSeries(scene);return s?{initial:s.initial,final:s.final,log10_final:Math.log10(Math.max(1e-12,s.final))}:null;})(),articulation:scene.articulation?{schema:scene.articulation.schema,frames:scene.articulation.frames.length,links:scene.articulation.frames[0]?.links.length||0,joints:scene.articulation.frames[0]?.joints.length||0,target:scene.articulation.target}:null},timing_ms:{p50,p95,samples:sorted.length,startup:state.startupMs,interaction_p50:state.interactionSamples.length?state.interactionSamples.slice().sort((a,b)=>a-b)[Math.floor(state.interactionSamples.length/2)]:null},probe_validation:validateProbe()}; },
    destroy(){ destroyed=true;cancelAnimationFrame(raf);try{gpu?.destroy();}catch(_){}try{gl?.destroy();}catch(_){}gpu=null;gl=null; },
    testHooks:opts.testHooks?{loseDevice(){gpu?.device.destroy();},get gpu(){return gpu;},get gl(){return gl;}}:undefined,
  };
  syncParameters();
  const started=performance.now();
  await configureRenderers();
  const ro=new ResizeObserver(()=>{ size(); if(mode==='webgpu'&&gpu) gpu.configure(scene); else if(mode==='webgl'&&gl) gl.configure(scene); renderFrame().catch(fallback); }); ro.observe(gpuCanvas.parentElement);
  const canvas=activeCanvas();
  gpuCanvas.addEventListener('pointermove',onPointerMove); glCanvas.addEventListener('pointermove',onPointerMove); overlay.addEventListener('pointermove',onPointerMove);
  function onPointerMove(event){ if(mode==='canvas'){ const start=performance.now(); const r=api.pickAt(event.clientX,event.clientY); state.interactionSamples.push(performance.now()-start); if(r.hit){tip.style.display='block';tip.style.left=`${event.clientX-(canvas.getBoundingClientRect().left)+12}px`;tip.style.top=`${event.clientY-(canvas.getBoundingClientRect().top)+12}px`;tip.textContent=`${r.hit.label}\nindex=${r.hit.index}\nt=${r.hit.time.toFixed(3)}\nx=${fmt(r.hit.point[0])} y=${fmt(r.hit.point[1])} z=${fmt(r.hit.point[2])}`;}else tip.style.display='none'; } }
  function onDown(event){ if(event.button!==0&&event.button!==1&&event.button!==2) return; state.drag={x:event.clientX,y:event.clientY,yaw:scene.camera.yaw,pitch:scene.camera.pitch,target:[...scene.camera.target],pan:event.shiftKey||event.button!==0}; canvas.setPointerCapture?.(event.pointerId); event.preventDefault(); }
  function onMove(event){ if(!state.drag) return; const dx=event.clientX-state.drag.x,dy=event.clientY-state.drag.y; const start=performance.now(); if(state.drag.pan){ const scale=scene.bounds.x[1]-scene.bounds.x[0]||1; scene.camera.target[0]=state.drag.target[0]-dx*scale*0.0015; scene.camera.target[2]=state.drag.target[2]+dy*scale*0.0015; } else { scene.camera.yaw=state.drag.yaw+dx*0.008; scene.camera.pitch=clamp(state.drag.pitch-dy*0.008,-1.45,1.45); } state.interactionSamples.push(performance.now()-start); renderFrame().catch(fallback); }
  function onUp(event){ if(!state.drag) return; const moved=Math.hypot(event.clientX-state.drag.x,event.clientY-state.drag.y); state.drag=null; if(moved<4){ const r=api.pickAt(event.clientX,event.clientY); if(r.hit) emit('pick',{hit:r.hit}); } }
  for(const c of [gpuCanvas,glCanvas,overlay]){ c.addEventListener('pointerdown',onDown); c.addEventListener('pointermove',onMove); c.addEventListener('pointerup',onUp); c.addEventListener('pointerleave',()=>{state.hover=null;tip.style.display='none';}); }
  gpuCanvas.addEventListener('wheel',onWheel,{passive:false}); glCanvas.addEventListener('wheel',onWheel,{passive:false}); overlay.addEventListener('wheel',onWheel,{passive:false});
  function onWheel(event){ event.preventDefault(); scene.camera.zoom=clamp(scene.camera.zoom*(event.deltaY<0?1.12:0.89),0.2,12); emit('zoom',{zoom:scene.camera.zoom}); renderFrame().catch(fallback); }
  range.addEventListener('input',()=>{setTime(Number(range.value)).catch(fallback);});
  trailRangeInput?.addEventListener('input',()=>{state.trailLength=clamp(finite(trailRangeInput.value,100),10,100); if(trailValue) trailValue.textContent=`${Math.round(state.trailLength)}%`; emit('trail-length',{percent:state.trailLength}); renderFrame().catch(fallback);});
  el.querySelector('[data-a=play]').onclick=()=>{if(state.playing)pause();else play();};
  el.querySelector('[data-a=start]').onclick=()=>{setTime(scene.time.start).catch(fallback);};
  el.querySelector('[data-a=reset]').onclick=()=>{api.resetView().catch(fallback);};
  el.querySelector('[data-a=step-back]').onclick=()=>{setTime(state.time-scene.time.dt||1/scene.time.fps).catch(fallback);};
  el.querySelector('[data-a=step]').onclick=()=>{setTime(state.time+scene.time.dt||1/scene.time.fps).catch(fallback);};
  await renderFrame(); state.startupMs=performance.now()-started;
  if(state.playing&&scene.kind!=='mesh') play();
  el._mtApi=api; updateChrome(); return api;
}

export default {
  async render({model,el}){
    let current=null;
    let disposed=false;
    const setRenderer=()=>{ if(!current) return; model.set('renderer',current.mode==='webgpu'?`webgpu:${current.adapterInfo?.vendor||'adapter'}`:current.mode==='webgl'?'webgl2':'canvas2d'); model.set('fallback_reason',current.fallbackReason||''); model.save_changes(); };
    const mountScene=async(scene)=>{
      if(disposed||!scene||!scene.schema) return;
      if(!current){ el.innerHTML=''; delete el.dataset.mtReady; current=await mount(el,scene,{autoplay:true,testHooks:false,selectedMarker:model.get('selected_marker')||null,onEvent:event=>{ if(event.kind==='parameter'&&event.phase==='input') return; model.set('last_event',event); model.save_changes(); },onParameterChange:async(name,value)=>{ const spec={...scene,parameters:{...(scene.parameters||{}),[name]:value}}; model.set('pending_parameters',spec.parameters); model.save_changes(); }}); el._mtApi=current; const rootEl=el.querySelector('.mu-traj3d'); if(rootEl){rootEl._mtApi=current;rootEl._mtModel=model;} setRenderer(); if(!model.get('status')||model.get('status')==='starting'){ model.set('status',current.mode==='webgpu'?'live · webgpu':current.mode==='webgl'?'live · webgl2':'live · canvas2d'); model.save_changes(); } return; }
      // Authoritative rho/recompute responses update the existing renderer in place.
      await current.replaceScene(scene); setRenderer();
    };
    model.on('change:scene',()=>{ mountScene(model.get('scene')||{}).catch(()=>{ if(current){ model.set('status','stale: scene update failed; last-good retained'); model.save_changes(); } }); });
    model.on('change:selected_marker',()=>{ if(current&&typeof current.selectMarker==='function') current.selectMarker(model.get('selected_marker')); });
    const initial=model.get('scene')||{}; if(initial.schema) await mountScene(initial); else el.innerHTML='<div class="mu-traj3d" style="padding:14px;color:#b45309">No live trajectory scene. The saved static fallback remains available.</div>';
    return ()=>{ disposed=true; try{current?.destroy();}catch(_){} current=null; };
  }
};
