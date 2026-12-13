# SPDX-License-Identifier: MIT OR Apache-2.0
"""Actual browser checks for the WaveLab animation presenter.

These run the shipped ESM against Chromium. WebGPU is requested; the assertion is
on the *reported actual* mode, not on a fabricated GPU claim. WebKit is exercised
when available and is allowed to report the Canvas2D fallback where that browser
build has no WebGPU adapter.
"""
from __future__ import annotations

import base64
import functools
import http.server
import json
import pathlib
import re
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
html,body{margin:0;background:#fff}#root{width:min(960px,100vw);height:540px}
</style></head><body><div id="root"></div><script type="module">
import { mount } from './mu_wavelab_animation.js';
function scene(){
  const kind = new URLSearchParams(location.search).get('kind') || 'array';
  if(kind==='analytic'){
    return {schema:'soil.field.scalar.animation.v1',provider:'soil:waves@test',title:'Analytic browser field',
      units:{x:'m',y:'m',z:'amplitude',t:'s'},grid:{nx:128,ny:128,x0:-0.15,x1:0.15,y0:-0.15,y1:0.15},
      playback:{fps:60,loop:true,duration_s:2},field:{schema:'soil.field.scalar.v1'},
      model:{kind:'two-source-interference@1',evaluation:'wgsl-fragment',
        sources:[{x:-0.04,y:0,amplitude:0.012,phase:0},{x:0.04,y:0,amplitude:0.012,phase:0}],
        wavelength_m:0.02,speed_m_s:0.1,regularization_m:0.005,
        time:{start_s:0,duration_s:2},display:{'z-min':-0.55,'z-max':0.55,
          rule:'explicit symmetric display clipping'}}};
  }
  const nx=12, ny=10, frames=8;
  return {schema:'soil.field.scalar.animation.v1',provider:'soil:waves@test',title:'Browser field',
    units:{x:'m',y:'m',z:'amplitude',t:'s'},grid:{nx,ny,x0:-1,x1:1,y0:-1,y1:1},
    playback:{fps:12,loop:true},field:{schema:'soil.field.scalar.v1'},
    frames:Array.from({length:frames},(_,f)=>({index:f,t:f/12,
      values:Array.from({length:nx*ny},(_,i)=>Math.sin((i%nx+f)/2)*Math.cos(Math.floor(i/nx)/2))}))};
}
window.events=[];
window.api=await mount(document.getElementById('root'), scene(), {autoplay:false,testHooks:true,onEvent:e=>window.events.push(e)});
window.initialEvidence=api.evidence();
</script></body></html>"""


class WaveLabBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            raise unittest.SkipTest(f"Playwright unavailable: {IMPORT_ERROR}")
        cls.tmp = tempfile.TemporaryDirectory(prefix="mu-wavelab-browser-")
        root = pathlib.Path(cls.tmp.name)
        (root / "mu_wavelab_animation.js").write_text((HERE.parent / "mu_wavelab_animation.js").read_text(), encoding="utf-8")
        (root / "index.html").write_text(HTML, encoding="utf-8")
        cls.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0),
            functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root)),
        )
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

    def chromium_page(self, kind="array"):
        browser = self.playwright.chromium.launch(headless=True, args=[
            "--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan",
            "--disable-vulkan-surface",
        ])
        context = browser.new_context(viewport={"width": 1100, "height": 700}, device_scale_factor=2)
        page = context.new_page()
        page.goto(f"{self.url}?kind={kind}", wait_until="load")
        page.wait_for_function("window.api !== undefined", timeout=30000)
        return browser, context, page

    def test_chromium_reports_actual_webgpu_adapter_and_bounded_high_dpi(self):
        browser, context, page = self.chromium_page()
        try:
            evidence = page.evaluate("window.initialEvidence")
            self.assertEqual(evidence["schema"], "soil.wavelab.gpu_evidence.v1")
            self.assertIn(evidence["mode"], {"webgpu", "fallback"})
            if evidence["mode"] == "webgpu":
                self.assertIsNotNone(evidence["adapter"])
                self.assertIn("vendor", evidence["adapter"])
                pixels = page.evaluate("window.api.readPixelsBase64()")
                raw = base64.b64decode(pixels)
                self.assertGreater(len(raw), 1000)
                self.assertGreater(sum(1 for b in raw[:40000] if b), 100)
            high = evidence["highDpi"]
            self.assertGreaterEqual(high["framebufferWidth"], high["cssWidth"])
            self.assertLessEqual(max(high["framebufferWidth"], high["framebufferHeight"]), high["cap"])
        finally:
            browser.close()

    def test_playback_scrub_hover_and_device_loss_fallback(self):
        browser, context, page = self.chromium_page()
        try:
            before = page.evaluate("({time:window.api.state.time,frame:window.api.state.frameIndex})")
            page.evaluate("window.api.play()")
            page.wait_for_timeout(350)
            page.evaluate("window.api.pause()")
            after = page.evaluate("({time:window.api.state.time,frame:window.api.state.frameIndex})")
            self.assertNotEqual(before["time"], after["time"])
            page.evaluate("window.api.setTime(0.42)")
            page.wait_for_timeout(100)
            seek = page.evaluate("({time:window.api.state.time,frame:window.api.state.frameIndex})")
            self.assertAlmostEqual(seek["time"], 0.42, places=3)
            hover = page.evaluate("""() => { const r=window.api.canvas.getBoundingClientRect();
              return window.api.pickAt(r.left+r.width*0.5, r.top+r.height*0.5); }""")
            self.assertIsNotNone(hover)
            self.assertIn("i", hover)
            self.assertIn("j", hover)
            self.assertTrue(page.evaluate("window.api.evidence().timing_ms.samples >= 1"))
            if page.evaluate("!!window.api.testHooks"):
                page.evaluate("window.api.testHooks.loseDevice()")
                page.wait_for_timeout(700)
                lost = page.evaluate("({mode:window.api.mode,reason:window.api.fallbackReason,deviceLost:window.api.evidence().deviceLost})")
                self.assertEqual(lost["mode"], "fallback")
                self.assertTrue(lost["reason"])
                self.assertIsNotNone(lost["deviceLost"])
                # The fallback still presents the same typed scene and hover.
                page.evaluate("window.api.setTime(0.2)")
                page.wait_for_timeout(100)
                self.assertEqual(page.evaluate("window.api.state.frameIndex >= 0"), True)
        finally:
            browser.close()

    def test_analytic_scene_is_evaluated_in_gpu_shader_and_changes_with_time(self):
        browser, context, page = self.chromium_page("analytic")
        try:
            evidence = page.evaluate("window.initialEvidence")
            self.assertEqual(evidence["mode"], "webgpu")
            self.assertTrue(evidence["scene"]["analytic"])
            self.assertEqual(evidence["scene"]["evaluation"], "wgsl-fragment")
            self.assertEqual(evidence["scene"]["model_kind"], "two-source-interference@1")
            self.assertEqual(evidence["scene"]["fps"], 60)
            self.assertEqual(evidence["scene"]["frames"], 121)
            self.assertIsNone(evidence["scene"].get("frame_values"))
            if evidence.get("probe_validation"):
                self.assertTrue(evidence["probe_validation"]["ok"])
            first = page.evaluate("window.api.readPixelsBase64()")
            page.evaluate("window.api.setTime(0.75)")
            second = page.evaluate("window.api.readPixelsBase64()")
            self.assertNotEqual(first, second)
            self.assertGreaterEqual(len(second), 1000)
            hover = page.evaluate("""() => { const r=window.api.canvas.getBoundingClientRect();
              return window.api.pickAt(r.left+r.width*0.5, r.top+r.height*0.5); }""")
            self.assertIsNotNone(hover)
            value = page.evaluate("window.api.analyticValue(0.0, 0.0, 0.75)")
            self.assertTrue(isinstance(value, (int, float)))
        finally:
            browser.close()

    def test_plot_geometry_preserves_physical_units_and_pointer_mapping(self):
        browser, context, page = self.chromium_page("analytic")
        try:
            equal = page.evaluate("window.api.layout()")
            self.assertTrue(equal["equalUnitsPerPixel"])
            self.assertAlmostEqual(equal["plot"]["w"] / equal["plot"]["h"], 1.0, delta=0.02)
            self.assertAlmostEqual(equal["pixelsPerUnit"]["x"], equal["pixelsPerUnit"]["y"], delta=0.02 * equal["pixelsPerUnit"]["x"])
            self.assertLessEqual(equal["margins"]["top"], 26)

            center = page.evaluate("""() => { const b=window.api.canvas.getBoundingClientRect();
              const p=window.api.layout().plotCss;
              return window.api.pickAt(b.left+p.x+p.w/2, b.top+p.y+p.h/2); }""")
            self.assertIsNotNone(center)
            self.assertAlmostEqual(center["x"], 0.0, places=6)
            self.assertAlmostEqual(center["y"], 0.0, places=6)

            # Narrow viewport: still square, still centered, pointer mapping follows.
            page.set_viewport_size({"width": 460, "height": 780})
            page.wait_for_timeout(300)
            narrow = page.evaluate("window.api.layout()")
            self.assertTrue(narrow["equalUnitsPerPixel"])
            self.assertAlmostEqual(narrow["plot"]["w"] / narrow["plot"]["h"], 1.0, delta=0.03)
            self.assertLessEqual(narrow["margins"]["top"], 20)
            self.assertGreaterEqual(narrow["plotCss"]["y"], narrow["margins"]["top"])
            self.assertLessEqual(narrow["plotCss"]["x"] + narrow["plotCss"]["w"], narrow["cssW"] - narrow["margins"]["right"] + 1)
            narrow_center = page.evaluate("""() => { const b=window.api.canvas.getBoundingClientRect();
              const p=window.api.layout().plotCss;
              return window.api.pickAt(b.left+p.x+p.w/2, b.top+p.y+p.h/2); }""")
            self.assertIsNotNone(narrow_center)
            self.assertAlmostEqual(narrow_center["x"], 0.0, places=6)
            self.assertAlmostEqual(narrow_center["y"], 0.0, places=6)

            # Unequal physical domains keep their aspect instead of stretching.
            unequal = page.evaluate("""async () => {
              const raw = {schema:'soil.field.scalar.animation.v1',provider:'soil:waves@test',title:'Wide field',
                units:{x:'m',y:'m',z:'amplitude',t:'s'},grid:{nx:128,ny:128,x0:-0.2,x1:0.2,y0:-0.1,y1:0.1},
                playback:{fps:60,loop:true,duration_s:2},field:{schema:'soil.field.scalar.v1'},
                model:{kind:'two-source-interference@1',evaluation:'wgsl-fragment',
                  sources:[{x:-0.04,y:0,amplitude:0.012,phase:0},{x:0.04,y:0,amplitude:0.012,phase:0}],
                  wavelength_m:0.02,speed_m_s:0.1,regularization_m:0.005,
                  time:{start_s:0,duration_s:2},display:{'z-min':-0.55,'z-max':0.55}}};
              await window.api.replaceScene(raw);
              await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
              const lay=window.api.layout();
              const b=window.api.canvas.getBoundingClientRect(); const p=lay.plotCss;
              const pick=window.api.pickAt(b.left+p.x+p.w/2, b.top+p.y+p.h/2);
              return {lay,pick};
            }""")
            aspect = unequal["lay"]["plotCss"]["w"] / unequal["lay"]["plotCss"]["h"]
            self.assertAlmostEqual(aspect, 2.0, delta=0.05)
            self.assertTrue(unequal["lay"]["equalUnitsPerPixel"])
            self.assertAlmostEqual(unequal["pick"]["x"], 0.0, places=6)
            self.assertAlmostEqual(unequal["pick"]["y"], 0.0, places=6)
        finally:
            browser.close()

    def test_theme_aware_surface_follows_notebook_theme(self):
        browser, context, page = self.chromium_page("analytic")
        try:
            page.evaluate("document.body.setAttribute('data-jp-theme-light','false')")
            page.wait_for_function("window.api.theme === 'dark'", timeout=5000)
            theme = page.evaluate("({theme:window.api.theme,evidence:window.api.evidence().theme,bg:getComputedStyle(document.querySelector('.mu-wavelab')).backgroundColor})")
            self.assertEqual(theme["theme"], "dark")
            self.assertEqual(theme["evidence"], "dark")
            rgb = [int(v) for v in re.findall(r"\d+", theme["bg"])[:3]]
            self.assertLess(sum(rgb) / 3, 80)
            page.evaluate("document.body.setAttribute('data-jp-theme-light','true')")
            page.wait_for_function("window.api.theme === 'light'", timeout=5000)
        finally:
            browser.close()

    def test_webkit_feature_detection_labels_actual_mode(self):
        browser = None
        try:
            browser = self.playwright.webkit.launch(headless=True)
        except Exception as exc:  # pragma: no cover - WebKit may be absent
            raise unittest.SkipTest(f"WebKit unavailable: {exc}")
        try:
            page = browser.new_page(viewport={"width": 900, "height": 600})
            page.goto(self.url, wait_until="load")
            page.wait_for_function("window.api !== undefined", timeout=30000)
            evidence = page.evaluate("window.initialEvidence")
            self.assertIn(evidence["mode"], {"webgpu", "fallback"})
            if evidence["mode"] == "fallback":
                self.assertTrue(evidence["fallbackReason"])
        finally:
            browser.close()


if __name__ == "__main__":
    unittest.main()
