#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Build self-contained native Soil WASM lab pages.

No network fetch, no Loam, no remote evaluator. The pinned Wasm evaluator,
loader, prelude, Mu library, and the canonical Mu renderer are inlined into the
HTML. Run from the Soil checkout root.
"""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOADER = (ROOT / "site/repl/soil_repl_wasm.js").read_text()
WASM = (ROOT / "site/repl/soil_repl_wasm_bg.wasm").read_bytes()
RENDERER = (ROOT / "integrations/jupyter/mu_webgpu.js").read_text()
# The loader already exports a default. When both are inlined into one module,
# demote the renderer's module exports; the gallery calls `mount` directly.
RENDERER = RENDERER.replace("export async function mount", "async function mount")
RENDERER = RENDERER.replace("export default {", "const __muRendererDefault = {")
PRELUDE_PARTS = ["core/prelude.soil", "core/json.soil", "tools/devex/audio.soil", "lib/mu.soil"]
PRELUDE = "\n".join((ROOT / p).read_text() for p in PRELUDE_PARTS)
WASM_SHA = hashlib.sha256(WASM).hexdigest()
PRELUDE_SHA = hashlib.sha256(PRELUDE.encode()).hexdigest()
WASM_B64 = base64.b64encode(WASM).decode()

COMMON_HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
:root{{color-scheme:light dark;--bg:#f4f3ef;--panel:#fff;--ink:#191917;--muted:#6b6b66;--line:#dfddd6;--accent:#2f5f4f;--ok:#2f6f4e;--warn:#9a5b12}}
@media(prefers-color-scheme:dark){{:root{{--bg:#111211;--panel:#191a18;--ink:#eeeee9;--muted:#a3a39b;--line:#30312d;--accent:#9cc7b5;--ok:#8ec9aa;--warn:#e0ad6a}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}}
main{{max-width:1180px;margin:0 auto;padding:40px 20px 64px}}header{{margin:0 0 28px}}h1{{margin:0 0 8px;font-size:clamp(28px,4vw,44px);font-weight:600;letter-spacing:-.035em}}header p{{margin:0;max-width:760px;color:var(--muted)}}.meta{{margin-top:12px;font:11px ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--muted);letter-spacing:.02em}}</style></head><body><main>
<header><h1>{title}</h1><p>{lede}</p><p class="meta">{meta}</p></header>
"""

GALLERY_BODY = """<div class="grid" id="grid"></div>
<footer class="foot"><span id="status">booting native Soil WASM…</span> · <a href="./index.html">Runtime Lab</a></footer>
<style>
.grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}}@media(max-width:820px){{.grid{{grid-template-columns:1fr}}main{{padding:24px 12px 48px}}}}
.card{{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:14px;min-width:0;box-shadow:0 1px 2px rgb(0 0 0/.03)}}@media(prefers-color-scheme:dark){{.card{{box-shadow:none}}}}
.card-head{{display:flex;align-items:baseline;justify-content:space-between;gap:12px;margin:0 2px 10px}}h2{{margin:0;font-size:14px;font-weight:600}}.card-head code{{color:var(--muted);font:10.5px ui-monospace,SFMono-Regular,Menlo,monospace;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}.card .mu-webgpu{{border:0;border-radius:10px}}
.foot{{margin-top:24px;color:var(--muted);font-size:12px}}.foot a{{color:var(--accent)}}.err{{color:var(--warn)}}
</style>
<script type="module">
/* pinned loader: site/repl/soil_repl_wasm.js */
$LOADER_JS$
/* inline canonical Mu renderer: integrations/jupyter/mu_webgpu.js */
$RENDERER_JS$
const WASM_SHA256="$WASM_SHA$", PRELUDE_SHA256="$PRELUDE_SHA$";
const wasmBytes=Uint8Array.from(atob("$WASM_BASE64$"),c=>c.charCodeAt(0));
const prelude=$PRELUDE_JSON$;
const status=document.getElementById('status');
const grid=document.getElementById('grid');
const cards=[['line','Line','(mu/gallery-line-spec)'],['scatter','Scatter','(mu/gallery-scatter-spec)'],['bars','Bars','(mu/gallery-bars-spec)'],['function','Function','(mu/gallery-function-spec)']];
for(const [key,label] of cards){{grid.insertAdjacentHTML('beforeend',`<section class="card"><div class="card-head"><h2>${{label}}</h2><code>${key}</code></div><div id="mu-${{key}}"></div></section>`);}}
(async()=>{{
  try {{
    await __wbg_init({{module_or_path:wasmBytes}});
    const session=new Session(prelude);
    const specs={{}}; const evaluated=[];
    for(const [key,label,expr] of cards){{
      const raw=session.eval(expr);
      let spec=JSON.parse(raw);
      if(typeof spec==='string') spec=JSON.parse(spec);
      specs[key]=spec; evaluated.push({{key,expr,schema:spec.schema,kind:spec.kind,points:spec.series.reduce((n,s)=>n+(s.points||[]).length,0)}});
      const api=await mount(document.getElementById('mu-'+key),spec,{{onEvent:()=>{{}}}});
      window.muApis=window.muApis||{{}}; window.muApis[key]=api;
    }}
    status.textContent=`native Soil WASM · ${{evaluated.length}} evaluations · wasm ${{(wasmBytes.length/1024).toFixed(1)}} KiB · prelude ${{(new TextEncoder().encode(prelude).length/1024).toFixed(1)}} KiB`;
    document.body.dataset.soilLab=JSON.stringify({{ok:true,wasm_sha256:WASM_SHA256,prelude_sha256:PRELUDE_SHA256,wasm_bytes:wasmBytes.length,prelude_bytes:new TextEncoder().encode(prelude).length,evaluated,resource_requests:performance.getEntriesByType('resource').map(e=>e.name)}});
  }} catch(e) {{status.textContent='native Soil WASM error: '+e; status.className='err'; document.body.dataset.soilLab=JSON.stringify({{ok:false,error:String(e),wasm_sha256:WASM_SHA256}});}}
}})();
</script></body></html>"""

LAB_BODY = """<section class="lab"><label for="src">Soil source</label><textarea id="src" spellcheck="false">(mu/gallery-function-spec)</textarea><div class="actions"><button id="run">Run</button><span id="status">booting native Soil WASM…</span></div><pre id="out" aria-live="polite"></pre></section>
<footer class="foot"><a href="./mu-gallery-lab.html">Mu Interactive Gallery</a> · no remote fetch · no Loam</footer>
<style>
.lab{{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:16px}}label{{display:block;font-size:12px;font-weight:600;margin:0 0 8px}}textarea{{width:100%;min-height:260px;resize:vertical;border:1px solid var(--line);border-radius:10px;padding:12px;background:var(--bg);color:var(--ink);font:12.5px/1.55 ui-monospace,SFMono-Regular,Menlo,monospace}}textarea:focus{{outline:2px solid var(--accent);outline-offset:1px}}.actions{{display:flex;align-items:center;gap:12px;margin:10px 0}}button{{border:1px solid var(--accent);border-radius:999px;background:var(--accent);color:var(--bg);padding:7px 16px;font:600 12px ui-sans-serif,system-ui;cursor:pointer}}#status{{font:11px ui-monospace,monospace;color:var(--muted)}}pre{{margin:0;min-height:80px;max-height:360px;overflow:auto;padding:12px;border:1px solid var(--line);border-radius:10px;background:var(--bg);font:12px/1.55 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:pre-wrap}}.foot{{margin-top:24px;color:var(--muted);font-size:12px}}.foot a{{color:var(--accent)}}.err{{color:var(--warn)}}
</style>
<script type="module">
/* pinned loader: site/repl/soil_repl_wasm.js */
$LOADER_JS$
const WASM_SHA256="$WASM_SHA$", PRELUDE_SHA256="$PRELUDE_SHA$";
const wasmBytes=Uint8Array.from(atob("$WASM_BASE64$"),c=>c.charCodeAt(0));
const prelude=$PRELUDE_JSON$;
const src=document.getElementById('src'), out=document.getElementById('out'), status=document.getElementById('status');
let session=null;
(async()=>{{
  try {{
    await __wbg_init({{module_or_path:wasmBytes}});
    session=new Session(prelude);
    status.textContent=`native Soil WASM · wasm ${{(wasmBytes.length/1024).toFixed(1)}} KiB · prelude ${{(new TextEncoder().encode(prelude).length/1024).toFixed(1)}} KiB`;
    document.body.dataset.soilLab=JSON.stringify({{ok:true,wasm_sha256:WASM_SHA256,prelude_sha256:PRELUDE_SHA256,wasm_bytes:wasmBytes.length,prelude_bytes:new TextEncoder().encode(prelude).length,resource_requests:performance.getEntriesByType('resource').map(e=>e.name)}});
    run();
  }} catch(e) {{status.textContent='native Soil WASM error: '+e; status.className='err'; document.body.dataset.soilLab=JSON.stringify({{ok:false,error:String(e),wasm_sha256:WASM_SHA256}});}}
}})();
function run(){{ if(!session) return; try {{ const result=session.eval(src.value); out.textContent=result; status.textContent='ran · native Soil WASM'; status.className=''; document.body.dataset.lastResult=result; }} catch(e) {{ out.textContent='error: '+e; status.textContent='error'; status.className='err'; document.body.dataset.lastResult='error: '+e; }} }}
document.getElementById('run').addEventListener('click',run);
src.addEventListener('keydown',(e)=>{{ if((e.metaKey||e.ctrlKey)&&e.key==='Enter'){{e.preventDefault();run();}} }});
</script></body></html>"""

def render(title, lede, meta, body):
    # COMMON_HEAD is formatted, so its literal CSS braces are doubled. The body
    # templates are plain strings; collapse their doubled braces before tokens.
    body = body.replace("{{", "{").replace("}}", "}")
    page = COMMON_HEAD.format(title=title, lede=lede, meta=meta) + body
    for token, value in {
        "$LOADER_JS$": LOADER,
        "$RENDERER_JS$": RENDERER,
        "$WASM_BASE64$": WASM_B64,
        "$WASM_SHA$": WASM_SHA,
        "$PRELUDE_SHA$": PRELUDE_SHA,
        "$PRELUDE_JSON$": json.dumps(PRELUDE),
    }.items():
        page = page.replace(token, value)
    return page

meta = ("soil_repl_wasm_bg.wasm · wasm32-unknown-unknown · " + str(len(WASM)) +
        " bytes · sha256 " + WASM_SHA + " · prelude " + str(len(PRELUDE.encode())) +
        " bytes · sha256 " + PRELUDE_SHA)
gallery = render(
    "Mu Interactive Gallery · native Soil WASM",
    "Four Soil programs evaluate in this page with the pinned native Wasm evaluator, then render through the canonical Mu Present renderer. No fetch, no Loam, no remote evaluator.",
    meta, GALLERY_BODY)
lab = render(
    "Soil Runtime Lab · native WASM",
    "Edit Soil source and run it entirely in this page. The evaluator, loader, and prelude are pinned in the HTML; there is no network fetch and no Loam dependency.",
    meta, LAB_BODY)
(ROOT / "site/repl/mu-gallery-lab.html").write_text(gallery)
(ROOT / "site/repl/index.html").write_text(lab)
print("wrote site/repl/index.html", len(lab), "bytes")
print("wrote site/repl/mu-gallery-lab.html", len(gallery), "bytes")
print("wasm", len(WASM), WASM_SHA)
print("prelude", len(PRELUDE.encode()), PRELUDE_SHA)
