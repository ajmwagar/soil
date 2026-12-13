# SPDX-License-Identifier: MIT OR Apache-2.0
"""Actual browser regression tests for WaveLab local interaction and stale scenes."""
from __future__ import annotations

import functools
import http.server
import json
import pathlib
import sys
import tempfile
import threading
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

try:
    from playwright.sync_api import sync_playwright
except ImportError as exc:  # pragma: no cover
    sync_playwright = None
    IMPORT_ERROR = exc

HTML = r"""<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;background:#fff}#root{width:980px;height:620px}
</style></head><body><div id="root"></div><script type="module">
import { mount } from './mu_wavelab_animation.js';
const base = {
  schema:'soil.field.scalar.animation.v1', provider:'soil:waves@test', title:'Interaction field',
  units:{x:'m',y:'m',z:'amplitude',t:'s'}, grid:{nx:128,ny:128,x0:-0.15,x1:0.15,y0:-0.15,y1:0.15},
  playback:{fps:60,loop:true,duration_s:2}, field:{schema:'soil.field.scalar.v1'},
  controls:[
    {id:'wavelength',definition:'wavelab/wavelength',label:'wavelength',kind:'range',min:0.01,max:0.04,step:0.001,value:0.02,unit:'m'},
    {id:'separation',definition:'wavelab/separation',label:'source separation',kind:'range',min:0.02,max:0.16,step:0.005,value:0.08,unit:'m'},
    {id:'speed',definition:'wavelab/speed',label:'wave speed',kind:'range',min:0.05,max:0.20,step:0.005,value:0.10,unit:'m/s'},
  ],
  model:{kind:'two-source-interference@1',evaluation:'wgsl-fragment',
    sources:[{x:-0.04,y:0,amplitude:0.012,phase:0},{x:0.04,y:0,amplitude:0.012,phase:0}],
    wavelength_m:0.02,speed_m_s:0.1,regularization_m:0.005,
    time:{start_s:0,duration_s:2},display:{'z-min':-0.55,'z-max':0.55}},
};
window.baseScene = base;
window.events=[];
window.api=await mount(document.getElementById('root'), base, {autoplay:false,testHooks:true,onEvent:e=>window.events.push(e)});
window.rootBefore=document.querySelector('.mu-wavelab');
window.canvasBefore=document.querySelector('.mu-wavelab canvas.wl-gpu');
window.initial=api.evidence();
</script></body></html>"""


class WaveLabInteractionBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            raise unittest.SkipTest(f"Playwright unavailable: {IMPORT_ERROR}")
        cls.tmp = tempfile.TemporaryDirectory(prefix="mu-wavelab-interaction-")
        root = pathlib.Path(cls.tmp.name)
        (root / "mu_wavelab_animation.js").write_text((HERE.parent / "mu_wavelab_animation.js").read_text(), encoding="utf-8")
        (root / "index.html").write_text(HTML, encoding="utf-8")
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root)))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/index.html"
        cls.playwright = sync_playwright().start()

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "playwright", None):
            cls.playwright.stop()
        if getattr(cls, "server", None):
            cls.server.shutdown()
        if getattr(cls, "tmp", None):
            cls.tmp.cleanup()

    def page(self, engine="chromium"):
        if engine == "chromium":
            browser = self.playwright.chromium.launch(headless=True, args=[
                "--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan", "--disable-vulkan-surface",
            ])
        else:
            browser = self.playwright.webkit.launch(headless=True)
        context = browser.new_context(viewport={"width": 1100, "height": 700}, device_scale_factor=2)
        page = context.new_page(); page.goto(self.url, wait_until="load")
        page.wait_for_function("window.api !== undefined", timeout=30000)
        return browser, context, page

    def test_rapid_input_is_local_coalesced_and_paint_latency_is_bounded(self):
        browser, context, page = self.page()
        try:
            # Rapid drag ticks: no commit per tick, latest local value wins.
            result = page.evaluate("""async () => {
              const input=document.querySelector('[data-param=wavelength] input');
              for(let i=1;i<=60;i++){
                input.value=String(0.02+i*0.0002);
                input.dispatchEvent(new Event('input',{bubbles:true}));
                await new Promise(r=>requestAnimationFrame(r));
              }
              await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
              const beforeCommit=window.events.filter(e=>e.kind==='parameter'&&e.phase==='commit').length;
              const local=window.events.filter(e=>e.kind==='parameter'&&e.phase==='input').length;
              const scene=window.api.scene;
              return {beforeCommit,local,wavelength:scene.analytic.wavelength,inputCount:window.api.evidence().interaction.local_updates,
                p95:window.api.evidence().interaction.local_input_to_paint_ms.p95};
            }""")
            self.assertGreaterEqual(result["local"], 10)
            self.assertEqual(result["beforeCommit"], 0)
            self.assertAlmostEqual(result["wavelength"], 0.032, places=6)
            self.assertGreaterEqual(result["inputCount"], 10)
            self.assertIsNotNone(result["p95"])
            self.assertLess(result["p95"], 50)
            # Release sends exactly one coalesced authoritative request.
            page.evaluate("""() => { const input=document.querySelector('[data-param=wavelength] input'); input.dispatchEvent(new Event('change',{bubbles:true})); }""")
            page.wait_for_timeout(100)
            commits = page.evaluate("window.events.filter(e=>e.kind==='parameter'&&e.phase==='commit').length")
            self.assertEqual(commits, 1)
        finally:
            browser.close()

    def test_remote_scene_is_incremental_and_stale_response_is_ignored(self):
        browser, context, page = self.page()
        try:
            applied = page.evaluate("""async () => {
              const input=document.querySelector('[data-param=wavelength] input');
              input.value='0.03'; input.dispatchEvent(new Event('input',{bubbles:true}));
              input.dispatchEvent(new Event('change',{bubbles:true}));
              await new Promise(r=>setTimeout(r,50));
              const next=structuredClone(window.baseScene);
              next.model.wavelength_m=0.03; next.reactive_request_id=1;
              next.controls=next.controls.map(c=>c.id==='wavelength'?{...c,value:0.03}:c);
              const ok=await window.api.replaceScene(next);
              const sceneAfter=structuredClone(window.api.scene.analytic);
              const stale=structuredClone(window.baseScene); stale.model.wavelength_m=0.011; stale.reactive_request_id=0;
              const staleOk=await window.api.replaceScene(stale);
              return {ok,staleOk,wavelength:window.api.scene.analytic.wavelength,
                sameRoot:document.querySelector('.mu-wavelab')===window.rootBefore,
                sameCanvas:document.querySelector('.mu-wavelab canvas.wl-gpu')===window.canvasBefore,
                staleIgnored:window.api.evidence().interaction.stale_ignored};
            }""")
            self.assertTrue(applied["ok"])
            self.assertFalse(applied["staleOk"])
            self.assertAlmostEqual(applied["wavelength"], 0.03, places=6)
            self.assertTrue(applied["sameRoot"])
            self.assertTrue(applied["sameCanvas"])
            self.assertGreaterEqual(applied["staleIgnored"], 1)
        finally:
            browser.close()

    def test_pause_resume_and_local_change_while_paused(self):
        browser, context, page = self.page()
        try:
            metrics = page.evaluate("""async () => {
              window.api.pause();
              const t0=window.api.state.time;
              await new Promise(r=>setTimeout(r,250));
              const t1=window.api.state.time;
              const input=document.querySelector('[data-param=speed] input');
              input.value='0.16'; input.dispatchEvent(new Event('input',{bubbles:true}));
              await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
              const localSpeed=window.api.scene.analytic.speed;
              window.api.play();
              await new Promise(r=>setTimeout(r,300));
              const t2=window.api.state.time;
              window.api.pause();
              return {t0,t1,t2,localSpeed};
            }""")
            self.assertAlmostEqual(metrics["t0"], metrics["t1"], places=6)
            self.assertGreater(metrics["t2"], metrics["t1"])
            self.assertAlmostEqual(metrics["localSpeed"], 0.16, places=6)
        finally:
            browser.close()

    def test_failed_update_keeps_last_good_then_reconnect_applies(self):
        browser, context, page = self.page()
        try:
            result = page.evaluate("""async () => {
              const before=window.api.scene.analytic.wavelength;
              let failed=false;
              try { await window.api.replaceScene({schema:'not-a-scene'}); } catch (_) { failed=true; }
              const retained=window.api.scene.analytic.wavelength;
              const next=structuredClone(window.baseScene); next.model.wavelength_m=0.027; next.reactive_request_id=2;
              const applied=await window.api.replaceScene(next);
              return {failed,retained,applied,after:window.api.scene.analytic.wavelength,sameRoot:document.querySelector('.mu-wavelab')===window.rootBefore};
            }""")
            self.assertTrue(result["failed"])
            self.assertAlmostEqual(result["retained"], 0.02, places=6)
            self.assertTrue(result["applied"])
            self.assertAlmostEqual(result["after"], 0.027, places=6)
            self.assertTrue(result["sameRoot"])
        finally:
            browser.close()

    def test_webkit_fallback_keeps_local_control_updates_responsive(self):
        try:
            browser, context, page = self.page("webkit")
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"WebKit unavailable: {exc}")
        try:
            evidence = page.evaluate("window.initial")
            self.assertIn(evidence["mode"], {"webgpu", "fallback"})
            result = page.evaluate("""async () => {
              const input=document.querySelector('[data-param=separation] input');
              for(let i=1;i<=20;i++){
                input.value=String(0.06+i*0.002);
                input.dispatchEvent(new Event('input',{bubbles:true}));
                await new Promise(r=>requestAnimationFrame(r));
              }
              await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
              return {sources:window.api.scene.analytic.sources.map(s=>s.x),p95:window.api.evidence().interaction.local_input_to_paint_ms.p95,mode:window.api.mode};
            }""")
            self.assertAlmostEqual(result["sources"][0], -0.05, places=6)
            self.assertAlmostEqual(result["sources"][1], 0.05, places=6)
            self.assertIsNotNone(result["p95"])
            self.assertLess(result["p95"], 50)
        finally:
            browser.close()


if __name__ == "__main__":
    unittest.main()
