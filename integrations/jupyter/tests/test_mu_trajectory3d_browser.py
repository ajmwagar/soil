# SPDX-License-Identifier: MIT OR Apache-2.0
"""Actual browser checks for the typed 3D trajectory renderer.

Chromium is asked for WebGPU; the assertion is on the reported actual mode, not a
fabricated hardware claim. WebKit is exercised when available and may select
WebGL2 or the labeled Canvas2D fallback. The standalone replay is loaded without
a kernel to prove offline reopen.
"""
from __future__ import annotations

import base64
import functools
import http.server
import json
import pathlib
import sys
import tempfile
import threading
import unittest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))

try:
    from playwright.sync_api import sync_playwright
except ImportError as exc:  # pragma: no cover
    sync_playwright = None
    IMPORT_ERROR = exc

HTML = r"""<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;background:#fff}#root{width:1000px;height:660px}
</style></head><body><div id="root"></div><script type="module">
import { mount } from './mu_trajectory3d.js';
const scene = await fetch('./scene.json').then(r=>r.json());
const rho35 = await fetch('./scene-rho35.json').then(r=>r.json());
window.events=[];
window.api=await mount(document.getElementById('root'), scene, {
  autoplay:false, testHooks:true,
  onEvent:e=>window.events.push(e),
  recompute: async (params) => {
    const next = structuredClone(rho35);
    next.parameters = {...next.parameters, ...params};
    for (const item of next['parameters-schema']||[]) if (params[item.name] != null) item.value = params[item.name];
    return next;
  },
});
window.initialEvidence=api.evidence();
</script></body></html>"""


class Trajectory3dBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            raise unittest.SkipTest(f"Playwright unavailable: {IMPORT_ERROR}")
        cls.tmp = tempfile.TemporaryDirectory(prefix="mu-traj3d-browser-")
        root = pathlib.Path(cls.tmp.name)
        (root / "mu_trajectory3d.js").write_text((HERE.parent / "mu_trajectory3d.js").read_text(), encoding="utf-8")
        (root / "scene.json").write_text((HERE.parent / "fixtures" / "lorenz_trajectory_scene.json").read_text(), encoding="utf-8")
        (root / "scene-rho35.json").write_text((HERE.parent / "fixtures" / "lorenz_trajectory_scene_rho35.json").read_text(), encoding="utf-8")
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

    def chromium_page(self):
        browser = self.playwright.chromium.launch(headless=True, args=[
            "--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan",
            "--disable-vulkan-surface",
        ])
        context = browser.new_context(viewport={"width": 1200, "height": 760}, device_scale_factor=2)
        page = context.new_page(); page.goto(self.url, wait_until="load")
        page.wait_for_function("window.api !== undefined", timeout=30000)
        return browser, context, page

    def test_chromium_actual_adapter_startup_latency_and_readback(self):
        browser, context, page = self.chromium_page()
        try:
            evidence = page.evaluate("window.initialEvidence")
            self.assertEqual(evidence["schema"], "soil.trajectory3d.gpu_evidence.v1")
            self.assertIn(evidence["mode"], {"webgpu", "webgl", "canvas"})
            if evidence["mode"] == "webgpu":
                self.assertIsNotNone(evidence["adapter"])
                self.assertIn("vendor", evidence["adapter"])
                self.assertFalse(evidence["adapter"]["software"])
            self.assertEqual(evidence["scene"]["trails"], 2)
            self.assertEqual(evidence["scene"]["points"], 1202)
            self.assertEqual(evidence["scene"]["gpu_buffers"], {"line": True, "point": True})
            self.assertEqual(evidence["scene"]["charts"], ["z-time", "separation-log10"])
            self.assertEqual(evidence["scene"]["trail_length_percent"], 100)
            self.assertGreater(evidence["scene"]["separation"]["final"], 0)
            self.assertTrue(evidence["probe_validation"]["ok"])
            self.assertLess(evidence["probe_validation"]["max_abs_error"], 1e-5)
            self.assertIsNotNone(evidence["startup_ms"])
            if evidence["mode"] == "webgpu":
                pixels = page.evaluate("window.api.readPixelsBase64()")
                raw = base64.b64decode(pixels)
                self.assertGreater(len(raw), 10000)
                self.assertGreater(sum(1 for b in raw[:60000] if b), 100)
            # Steady-state frame timing after warm-up.
            timing = page.evaluate("""async () => { const api=window.api; const times=[];
              for(let i=0;i<40;i++){ const t=performance.now(); await api.setTime(i/10); times.push(performance.now()-t); }
              times.sort((a,b)=>a-b);
              return {p50:times[20], p95:times[Math.floor(times.length*0.95)], max:times[times.length-1]};
            }""")
            self.assertLess(timing["p50"], 50)
            evidence = page.evaluate("window.api.evidence()")
            self.assertGreaterEqual(evidence["timing_ms"]["samples"], 1)
        finally:
            browser.close()

    def test_orbit_pan_zoom_play_scrub_and_rho_recompute(self):
        browser, context, page = self.chromium_page()
        try:
            before = page.evaluate("({time:window.api.state.time,yaw:window.api.scene.camera.yaw,zoom:window.api.scene.camera.zoom})")
            page.evaluate("window.api.play()"); page.wait_for_timeout(350); page.evaluate("window.api.pause()")
            after = page.evaluate("({time:window.api.state.time})")
            self.assertGreater(after["time"], before["time"])
            page.evaluate("window.api.setTime(12.5)"); page.wait_for_timeout(80)
            seek = page.evaluate("({time:window.api.state.time,progress:window.api.state.time/window.api.scene.time.duration})")
            self.assertAlmostEqual(seek["time"], 12.5, places=3)
            page.evaluate("document.querySelector('[data-a=trail-length]').value='40'")
            page.evaluate("document.querySelector('[data-a=trail-length]').dispatchEvent(new Event('input'))")
            page.wait_for_timeout(80)
            self.assertEqual(page.evaluate("window.api.state.trailLength"), 40)
            self.assertEqual(page.evaluate("window.api.evidence().scene.trail_length_percent"), 40)
            self.assertEqual(page.locator("canvas.mt-time-chart").count(), 1)
            self.assertEqual(page.locator("canvas.mt-sep-chart").count(), 1)
            box = page.locator("canvas.mt-gpu").bounding_box()
            self.assertIsNotNone(box)
            cx, cy = box["x"] + box["width"] * 0.55, box["y"] + box["height"] * 0.5
            page.mouse.move(cx, cy); page.mouse.down(); page.mouse.move(cx + 130, cy + 40, steps=8); page.mouse.up()
            yaw = page.evaluate("window.api.scene.camera.yaw")
            self.assertNotAlmostEqual(yaw, before["yaw"], places=3)
            page.keyboard.down("Shift"); page.mouse.move(cx, cy); page.mouse.down(); page.mouse.move(cx + 30, cy + 20, steps=5); page.mouse.up(); page.keyboard.up("Shift")
            page.mouse.move(cx, cy); page.mouse.wheel(0, -300); page.wait_for_timeout(80)
            zoom = page.evaluate("window.api.scene.camera.zoom")
            self.assertGreater(zoom, before["zoom"])
            # Parameter change drives the real second Soil-generated scene.
            page.evaluate("document.querySelector('[data-param=rho]').value='35'")
            page.evaluate("document.querySelector('[data-param=rho]').dispatchEvent(new Event('change'))")
            page.wait_for_function("window.api.scene.parameters.rho === 35", timeout=30000)
            page.wait_for_timeout(100)
            changed = page.evaluate("({rho:window.api.scene.parameters.rho,sep:window.api.scene.probe.final_separation,title:window.api.scene.title,renderer:window.api.mode})")
            self.assertEqual(changed["rho"], 35)
            self.assertGreater(changed["sep"], 10)
            self.assertIn(changed["renderer"], {"webgpu", "webgl", "canvas"})
            # Beta is an actual recompute control, not a label.
            page.evaluate("document.querySelector('[data-param=beta]').value='3.5'")
            page.evaluate("document.querySelector('[data-param=beta]').dispatchEvent(new Event('change'))")
            page.wait_for_function("window.api.scene.parameters.beta === 3.5", timeout=30000)
            page.wait_for_timeout(100)
            self.assertEqual(page.evaluate("window.api.scene.parameters.beta"), 3.5)
            evidence = page.evaluate("window.api.evidence()")
            self.assertTrue(evidence["timing_ms"]["interaction_p50"] is not None)
        finally:
            browser.close()

    def test_webkit_feature_detects_webgl_or_canvas_and_replays_without_kernel(self):
        try:
            browser = self.playwright.webkit.launch(headless=True)
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"WebKit unavailable: {exc}")
        try:
            context = browser.new_context(viewport={"width": 1000, "height": 700})
            page = context.new_page(); page.goto(self.url, wait_until="load")
            page.wait_for_function("window.api !== undefined", timeout=30000)
            evidence = page.evaluate("window.initialEvidence")
            self.assertIn(evidence["mode"], {"webgl", "canvas"})
            self.assertGreater(evidence["scene"]["points"], 0)
            page.evaluate("window.api.setTime(20)"); page.wait_for_timeout(100)
            self.assertGreater(page.evaluate("window.api.state.time"), 19)
            png = page.screenshot()
            self.assertGreater(len(png), 10000)
            # Standalone replay embeds the scene and renderer; no kernel or fetch.
            replay = ROOT / "artifacts" / "journals-chaoslab-3d-webgpu-1212" / "lorenz_trajectory_replay.html"
            if replay.is_file():
                page.goto(f"file://{replay}", wait_until="load")
                page.wait_for_function("window.trajectory3d !== undefined", timeout=30000)
                replay_evidence = page.evaluate("window.trajectory3d.evidence()")
                self.assertIn(replay_evidence["mode"], {"webgl", "canvas"})
                self.assertEqual(replay_evidence["scene"]["points"], 1202)
        finally:
            browser.close()


if __name__ == "__main__":
    unittest.main()
