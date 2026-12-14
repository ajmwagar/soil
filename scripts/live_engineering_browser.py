#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Live browser check for enclosure parameter updates through Loam IPC.

A local server invokes the installed `engineering` command for every control
change. The browser renders the returned typed Mu scene, keeps the last-good
scene on a provider failure, and the Playwright check captures tightly cropped
real screenshots. No geometry or DFM math lives in Python or JavaScript.
"""
from __future__ import annotations

import functools
import http.server
import json
import pathlib
import re
import tempfile
import threading
import urllib.parse

from playwright.sync_api import sync_playwright

import engineering_live_support as support

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
BASE_RON = support.BASELINE_RON.read_text(encoding="utf-8")
RENDERER = ROOT / "integrations/jupyter/mu_trajectory3d.js"

HTML = r"""<!doctype html><html><head><meta charset="utf-8">
<style>
html,body{margin:0;background:#07111f;color:#dbeafe;font:14px system-ui;overflow:hidden}
#app{display:grid;grid-template-rows:auto 1fr;height:100vh}
#panel{display:flex;gap:18px;align-items:center;padding:12px 16px;background:#0f172a;border-bottom:1px solid #1e293b;flex-wrap:wrap}
#panel label{display:flex;gap:8px;align-items:center}
#pocket-width{width:170px} #status{color:#93c5fd;min-width:220px}
#summary{font-variant-numeric:tabular-nums;color:#cbd5e1}
#stage{min-height:0;position:relative} #root{position:absolute;inset:0}
button{background:#1d4ed8;color:white;border:0;border-radius:6px;padding:7px 10px;cursor:pointer}
button.secondary{background:#7f1d1d}
</style></head><body><div id="app">
<div id="panel">
  <label>pocket width <input id="pocket-width" type="range" min="8" max="16" step="0.5" value="12"></label>
  <label>blind hole <select id="hole-mode">
    <option value="authored">as authored (5.5 blind)</option>
    <option value="through-5.0">standard through 5.0</option>
  </select></label>
  <button id="apply">Apply live update</button>
  <button id="break" class="secondary">Break design (last-good test)</button>
  <span id="status">loading…</span>
  <span id="summary"></span>
</div><div id="stage"><div id="root"></div></div>
</div>
<script type="module">
import { mount } from './mu_trajectory3d.js';
window.events=[];
const stage=document.getElementById('root');
let api=null, lastGood=null;
const status=document.getElementById('status'), summary=document.getElementById('summary');
const width=document.getElementById('pocket-width'), mode=document.getElementById('hole-mode');
function text(s){status.textContent=s}
function show(data){
  api.replaceScene(data.scene);
  lastGood=data;
  window.lastGood=data;
  const g=data.summary;
  summary.textContent=`V ${g.volume_mm3.toFixed(3)} mm³ · ${g.triangles} tris · ${g.dfm_summary.total} findings · ${g.dfm_summary.warnings} warn · ${g.mesh_content_hash}`;
  text(`ok · ${data.label}`);
}
async function apply(){
  const url=`/api/geometry?pocket_width=${encodeURIComponent(width.value)}&hole_mode=${encodeURIComponent(mode.value)}`;
  text('calling native provider…');
  try{
    const response=await fetch(url); const data=await response.json();
    if(!response.ok||!data.ok) throw new Error(data.error||`HTTP ${response.status}`);
    show(data);
  }catch(error){
    status.textContent=`last-good kept · ${error.message}`;
    window.lastError=String(error.message);
  }
}
document.getElementById('apply').addEventListener('click', apply);
width.addEventListener('change', apply);
mode.addEventListener('change', apply);
document.getElementById('break').addEventListener('click', async()=>{
  text('calling invalid design…');
  try{
    const response=await fetch('/api/geometry?pocket_width=-1&hole_mode=authored');
    const data=await response.json();
    if(response.ok&&data.ok) throw new Error('invalid design unexpectedly succeeded');
    status.textContent=`last-good kept · ${data.error||'invalid design'}`;
    window.lastError=data.error||'invalid design';
    window.lastGoodPreserved=window.lastGood && api.evidence().scene.points===window.lastGood.summary.triangles;
  }catch(error){ status.textContent=`last-good kept · ${error.message}`; window.lastError=String(error.message); }
});
window.evidence=()=>({lastGood:window.lastGood,lastError:window.lastError||null,lastGoodPreserved:window.lastGoodPreserved||false,api:api?api.evidence():null});
const first=await fetch('/api/geometry?pocket_width=12&hole_mode=authored').then(r=>r.json());
if(!first.ok) throw new Error(first.error||'initial provider call failed');
api=await mount(stage, first.scene, {autoplay:false,testHooks:true,onEvent:e=>window.events.push(e)});
window.lastGood=first; summary.textContent=`V ${first.summary.volume_mm3.toFixed(3)} mm³ · ${first.summary.triangles} tris · ${first.summary.dfm_summary.total} findings · ${first.summary.dfm_summary.warnings} warn · ${first.summary.mesh_content_hash}`;
status.textContent='ok · baseline';
window.ready=true;
</script></body></html>"""

COLD_HTML = r"""<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;background:#07111f}#root{width:100vw;height:100vh}</style></head><body><div id="root"></div><script type="module">
import { mount } from './mu_trajectory3d.js';
window.events=[];
const scene = await fetch('./cold-scene.json').then(r=>r.json());
window.api = await mount(document.getElementById('root'), scene, {autoplay:false,testHooks:true,onEvent:e=>window.events.push(e)});
window.ready=true;
</script></body></html>"""


class Handler(http.server.SimpleHTTPRequestHandler):
    directory_override = HERE / ".live-engineering"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(Handler.directory_override), **kwargs)

    def log_message(self, *args):
        pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/geometry":
            query = urllib.parse.parse_qs(parsed.query)
            width = float(query.get("pocket_width", ["12"])[0])
            mode = query.get("hole_mode", ["authored"])[0]
            try:
                ron = support.patch_design(BASE_RON, width, mode)
                result = support.geometry_for(ron, f"pocket-{width:.1f}-{mode}")
                payload = {
                    "ok": True,
                    "label": f"pocket {width:.1f} mm · {mode}",
                    "summary": support.summary(result),
                    "scene": result["scene"],
                    "provider": result["provider"],
                }
                body = json.dumps(payload).encode()
                self.send_response(200)
            except Exception as error:  # typed failure is surfaced to the browser
                body = json.dumps({"ok": False, "error": str(error)}).encode()
                self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        return super().do_GET()


def main() -> int:
    out_prefix = pathlib.Path(__import__("sys").argv[1]).resolve()
    static = pathlib.Path(tempfile.mkdtemp(prefix="engineering-live-browser-"))
    Handler.directory_override = static
    (static / "mu_trajectory3d.js").write_text(RENDERER.read_text(), encoding="utf-8")
    (static / "index.html").write_text(HTML, encoding="utf-8")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/index.html"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=[
                "--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan", "--disable-vulkan-surface"])
            try:
                context = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url, wait_until="load")
                page.wait_for_function("window.ready===true", timeout=60000)
                page.wait_for_timeout(250)
                baseline = page.evaluate("window.evidence()")
                page.locator("#app").screenshot(path=str(out_prefix.with_name(out_prefix.name+"-baseline.png")))
                page.select_option("#hole-mode", "through-5.0")
                page.wait_for_function("window.lastGood && window.lastGood.summary.dfm_summary.total===2", timeout=60000)
                through = page.evaluate("window.evidence()")
                page.locator("#app").screenshot(path=str(out_prefix.with_name(out_prefix.name+"-through.png")))
                page.evaluate("""() => { const w=document.getElementById('pocket-width'); w.value='15'; w.dispatchEvent(new Event('change')); }""")
                page.wait_for_function("window.lastGood && window.lastGood.summary.triangles>1700", timeout=60000)
                page.wait_for_timeout(200)
                width_state = page.evaluate("window.evidence()")
                page.locator("#app").screenshot(path=str(out_prefix.with_name(out_prefix.name+"-width15.png")))
                before_break = page.evaluate("window.lastGood.summary.mesh_content_hash")
                page.click("#break")
                page.wait_for_function("window.lastError!==null", timeout=30000)
                page.wait_for_timeout(200)
                broken = page.evaluate("window.evidence()")
                after_break = page.evaluate("window.lastGood.summary.mesh_content_hash")
                stage = page.locator("#stage").bounding_box()
                page.mouse.move(stage["x"] + stage["width"] * 0.55, stage["y"] + stage["height"] * 0.5)
                page.mouse.down(); page.mouse.move(stage["x"] + stage["width"] * 0.7, stage["y"] + stage["height"] * 0.55, steps=8); page.mouse.up()
                page.mouse.wheel(0, -240); page.wait_for_timeout(120)
                page.locator("#app").screenshot(path=str(out_prefix.with_name(out_prefix.name+"-final.png")))
                final = page.evaluate("window.evidence()")
                # Cold reopen: static scene + renderer, no provider server/API.
                (static / "cold.html").write_text(COLD_HTML, encoding="utf-8")
                (static / "cold-scene.json").write_text(json.dumps(baseline["lastGood"]["scene"]), encoding="utf-8")
                page.close()
                cold_browser = playwright.chromium.launch(headless=True, args=[
                    "--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan", "--disable-vulkan-surface"])
                try:
                    cold = cold_browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    cold.goto(f"http://127.0.0.1:{server.server_port}/cold.html", wait_until="load")
                    cold.wait_for_function("window.ready===true", timeout=30000)
                    cold.wait_for_timeout(150)
                    cold_evidence = cold.evaluate("window.api.evidence()")
                    cold.locator("#root").screenshot(path=str(out_prefix.with_name(out_prefix.name+"-cold.png")))
                finally:
                    cold_browser.close()
                if errors:
                    raise SystemExit(f"browser page errors: {errors}")
                evidence = {
                    "schema": "journals.engineering.live.browser-evidence.v1",
                    "url": url,
                    "provider_identity": support.provider_identity(),
                    "baseline": baseline,
                    "through": through,
                    "width15": width_state,
                    "break": {"before_hash": before_break, "after_hash": after_break, "preserved": before_break == after_break, "state": broken},
                    "final": final,
                    "cold_reopen": cold_evidence,
                    "page_errors": errors,
                    "screenshots": [str(out_prefix.with_name(out_prefix.name+s).with_suffix(".png")) for s in ("-baseline","-through","-width15","-final","-cold")],
                }
                out_prefix.with_suffix(".json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
                print(json.dumps({"ok": True, "provider": evidence["provider_identity"], "baseline": baseline["lastGood"]["summary"],
                                  "through": through["lastGood"]["summary"], "last_good_preserved": evidence["break"]["preserved"]}))
                return 0
            finally:
                browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
