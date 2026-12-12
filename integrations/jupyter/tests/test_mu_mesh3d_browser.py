# SPDX-License-Identifier: MIT OR Apache-2.0
"""Actual Chromium test for the mesh mode of the existing 3D engine."""
from __future__ import annotations

import functools
import http.server
import json
import math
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

HTML = r"""<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;background:#fff}#root{width:1000px;height:660px}</style></head><body><div id="root"></div><script type="module">
import { mount } from './mu_trajectory3d.js';
const cache = await fetch('./scene-cache.json').then(r=>r.json());
const scene = cache.variants[0].scene;
function fillFieldBase64(text, value) {
  const raw = atob(text); const bytes = new Uint8Array(raw.length);
  for (let i=0;i<raw.length;i+=1) bytes[i]=raw.charCodeAt(i);
  const values = new Float32Array(bytes.buffer); values.fill(value);
  let out=''; const chunk=0x8000; const view=new Uint8Array(values.buffer);
  for(let i=0;i<view.length;i+=chunk) out += String.fromCharCode.apply(null, view.subarray(i,i+chunk));
  return btoa(out);
}
const degenerate = JSON.parse(JSON.stringify(scene));
degenerate.bounds = {x:[0,0],y:[0,0],z:[0,0]};
degenerate.fields[0].min = 5; degenerate.fields[0].max = 5;
degenerate.fields[0]['values-base64'] = fillFieldBase64(degenerate.fields[0]['values-base64'], 5);
window.degenerateScene = degenerate;
window.events=[];
window.api=await mount(document.getElementById('root'), scene, {autoplay:false,testHooks:true,onEvent:e=>window.events.push(e)});
window.initialEvidence=api.evidence();

</script></body></html>"""


class Mesh3DBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            raise unittest.SkipTest(f"Playwright unavailable: {IMPORT_ERROR}")
        cls.tmp = tempfile.TemporaryDirectory(prefix="mu-mesh3d-browser-")
        root = pathlib.Path(cls.tmp.name)
        (root / "mu_trajectory3d.js").write_text((HERE.parent / "mu_trajectory3d.js").read_text(), encoding="utf-8")
        (root / "scene-cache.json").write_text((ROOT / "artifacts/journals-transmog-enclosure-1212/scene-cache.json").read_text(), encoding="utf-8")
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

    def test_mesh_renders_orbit_switches_variant_and_captures(self):
        browser = self.playwright.chromium.launch(headless=True, args=["--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan", "--disable-vulkan-surface"])
        try:
            context = browser.new_context(viewport={"width": 1200, "height": 760}, device_scale_factor=2)
            page = context.new_page(); errors=[]
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.url, wait_until="load")
            page.wait_for_function("window.api !== undefined", timeout=30000)
            evidence = page.evaluate("window.initialEvidence")
            self.assertEqual(evidence["schema"], "soil.trajectory3d.gpu_evidence.v1")
            self.assertEqual(evidence["scene"]["kind"], "mesh")
            self.assertEqual(evidence["scene"]["points"], 1764)
            self.assertEqual(evidence["scene"]["field"]["method"], "ray-cast both directions to nearest exit")
            self.assertEqual(evidence["scene"]["markers"], 5)
            self.assertEqual(evidence["scene"]["selected_marker"], "feature-2")
            self.assertIn(evidence["mode"], {"webgpu", "webgl", "canvas"})
            before = page.evaluate("({yaw:window.api.scene.camera.yaw,zoom:window.api.scene.camera.zoom})")
            box = page.locator("canvas.mt-gpu" if evidence["mode"] == "webgpu" else "canvas.mt-gl").bounding_box()
            cx, cy = box["x"] + box["width"] * 0.55, box["y"] + box["height"] * 0.5
            page.mouse.move(cx, cy); page.mouse.down(); page.mouse.move(cx + 140, cy + 30, steps=8); page.mouse.up()
            self.assertNotAlmostEqual(page.evaluate("window.api.scene.camera.yaw"), before["yaw"], places=3)
            page.mouse.wheel(0, -300); page.wait_for_timeout(100)
            self.assertGreater(page.evaluate("window.api.scene.camera.zoom"), before["zoom"])
            page.evaluate("window.api.selectMarker('feature-3')")
            page.wait_for_timeout(100)
            self.assertEqual(page.evaluate("window.api.evidence().scene.selected_marker"), "feature-3")
            page.evaluate("window.api.replaceScene(window.degenerateScene)")
            page.wait_for_timeout(200)
            degenerate = page.evaluate("window.api.evidence()")
            self.assertEqual(degenerate["scene"]["points"], 1764)
            self.assertEqual(degenerate["scene"]["kind"], "mesh")
            self.assertTrue(all(math.isfinite(value) for axis in degenerate["scene"]["bounds"].values() for value in axis))
            self.assertTrue(math.isfinite(degenerate["scene"]["field"]["min"]))
            self.assertTrue(math.isfinite(degenerate["scene"]["field"]["max"]))
            self.assertGreater(degenerate["scene"]["field"]["max"], degenerate["scene"]["field"]["min"])
            self.assertEqual(errors, [])
            png = page.screenshot()
            out = ROOT / "artifacts/journals-transmog-enclosure-1212/engineering-mesh-browser.png"
            out.write_bytes(png)
            self.assertGreater(len(png), 10000)
            final = page.evaluate("window.api.evidence()")
            self.assertEqual(final["scene"]["kind"], "mesh")
            self.assertIn(final["mode"], {"webgpu", "webgl", "canvas"})
        finally:
            browser.close()


if __name__ == "__main__":
    unittest.main()
