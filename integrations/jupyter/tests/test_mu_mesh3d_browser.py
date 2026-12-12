# SPDX-License-Identifier: MIT OR Apache-2.0
"""Actual Chromium test for the mesh mode of the existing 3D engine."""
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
const scene = cache.variants.find(v=>v.id==='d6').scene;
const scene8 = cache.variants.find(v=>v.id==='d8').scene;
window.events=[];
window.api=await mount(document.getElementById('root'), scene, {autoplay:false,testHooks:true,onEvent:e=>window.events.push(e)});
window.initialEvidence=api.evidence();
window.scene8=scene8;
</script></body></html>"""


class Mesh3DBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            raise unittest.SkipTest(f"Playwright unavailable: {IMPORT_ERROR}")
        cls.tmp = tempfile.TemporaryDirectory(prefix="mu-mesh3d-browser-")
        root = pathlib.Path(cls.tmp.name)
        (root / "mu_trajectory3d.js").write_text((HERE.parent / "mu_trajectory3d.js").read_text(), encoding="utf-8")
        (root / "scene-cache.json").write_text((ROOT / "artifacts/journals-transmog-engineering-1212/scene-cache.json").read_text(), encoding="utf-8")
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
            page = context.new_page(); page.goto(self.url, wait_until="load")
            page.wait_for_function("window.api !== undefined", timeout=30000)
            evidence = page.evaluate("window.initialEvidence")
            self.assertEqual(evidence["schema"], "soil.trajectory3d.gpu_evidence.v1")
            self.assertEqual(evidence["scene"]["kind"], "mesh")
            self.assertEqual(evidence["scene"]["points"], 2352)
            self.assertEqual(evidence["scene"]["field"]["method"], "ray-cast both directions to nearest exit")
            self.assertIn(evidence["mode"], {"webgpu", "webgl", "canvas"})
            before = page.evaluate("({yaw:window.api.scene.camera.yaw,zoom:window.api.scene.camera.zoom})")
            box = page.locator("canvas.mt-gpu" if evidence["mode"] == "webgpu" else "canvas.mt-gl").bounding_box()
            cx, cy = box["x"] + box["width"] * 0.55, box["y"] + box["height"] * 0.5
            page.mouse.move(cx, cy); page.mouse.down(); page.mouse.move(cx + 140, cy + 30, steps=8); page.mouse.up()
            self.assertNotAlmostEqual(page.evaluate("window.api.scene.camera.yaw"), before["yaw"], places=3)
            page.mouse.wheel(0, -300); page.wait_for_timeout(100)
            self.assertGreater(page.evaluate("window.api.scene.camera.zoom"), before["zoom"])
            page.evaluate("window.api.replaceScene(window.scene8)")
            page.wait_for_function("window.api.scene.mesh.field.max !== undefined", timeout=30000)
            self.assertEqual(page.evaluate("window.api.scene.mesh.triangleCount"), 2352)
            png = page.screenshot()
            out = ROOT / "artifacts/journals-transmog-engineering-1212/engineering-mesh-browser.png"
            out.write_bytes(png)
            self.assertGreater(len(png), 10000)
            final = page.evaluate("window.api.evidence()")
            self.assertEqual(final["scene"]["kind"], "mesh")
            self.assertIn(final["mode"], {"webgpu", "webgl", "canvas"})
        finally:
            browser.close()


if __name__ == "__main__":
    unittest.main()
