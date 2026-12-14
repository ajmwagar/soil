#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Actual Chromium/WebGPU check for the provider-backed engineering scene.

Serves a scene directory containing `scene.json`, `mu_trajectory3d.js` and
`index.html`; records mesh/marker/orbit/zoom evidence and a screenshot. It does
not start Jupyter or mutate user state.
"""
from __future__ import annotations

import functools
import http.server
import json
import pathlib
import sys
import threading

from playwright.sync_api import sync_playwright

HTML = r"""<!doctype html><html><head><meta charset="utf-8">
<style>html,body{margin:0;width:100%;height:100%;background:#07111f;overflow:hidden}#root{width:100vw;height:100vh}</style>
</head><body><div id="root"></div><script type="module">
import { mount } from './mu_trajectory3d.js';
const scene = await fetch('./scene.json').then(r=>r.json());
window.events=[];
window.api = await mount(document.getElementById('root'), scene, {autoplay:false,testHooks:true,onEvent:e=>window.events.push(e)});
window.initialEvidence = window.api.evidence();
</script></body></html>"""


def main() -> int:
    scene_dir = pathlib.Path(sys.argv[1]).resolve()
    out_prefix = pathlib.Path(sys.argv[2]).resolve()
    (scene_dir / "index.html").write_text(HTML, encoding="utf-8")
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(scene_dir)),
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/index.html"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                args=["--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan", "--disable-vulkan-surface"],
            )
            try:
                context = browser.new_context(viewport={"width": 1440, "height": 960}, device_scale_factor=2)
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url, wait_until="load")
                page.wait_for_function("window.api !== undefined", timeout=30000)
                first = page.evaluate("window.initialEvidence")
                if first.get("scene", {}).get("kind") != "mesh":
                    raise SystemExit(f"scene is not mesh: {first}")
                if first["scene"].get("points") != 1764:
                    raise SystemExit(f"triangle count mismatch: {first['scene']}")
                if first["scene"].get("markers") != 5:
                    raise SystemExit(f"marker count mismatch: {first['scene']}")
                before = page.evaluate("({yaw:window.api.scene.camera.yaw,zoom:window.api.scene.camera.zoom})")
                selector = "canvas.mt-gpu" if first.get("mode") == "webgpu" else "canvas.mt-gl"
                box = page.locator(selector).bounding_box()
                cx, cy = box["x"] + box["width"] * 0.54, box["y"] + box["height"] * 0.48
                page.mouse.move(cx, cy)
                page.mouse.down()
                page.mouse.move(cx + 150, cy + 35, steps=10)
                page.mouse.up()
                after_yaw = page.evaluate("window.api.scene.camera.yaw")
                page.mouse.wheel(0, -320)
                page.wait_for_timeout(150)
                after_zoom = page.evaluate("window.api.scene.camera.zoom")
                page.evaluate("window.api.selectMarker && window.api.selectMarker('feature-3')")
                page.wait_for_timeout(100)
                page.screenshot(path=str(out_prefix.with_suffix(".png")), full_page=False)
                final = page.evaluate("window.api.evidence()")
                if errors:
                    raise SystemExit(f"browser page errors: {errors}")
                evidence = {
                    "schema": "journals.engineering.provider.browser-evidence.v1",
                    "mode": first.get("mode"),
                    "adapter": first.get("adapter") or first.get("adapterInfo"),
                    "initial": first,
                    "final": final,
                    "orbit": {"before_yaw": before["yaw"], "after_yaw": after_yaw},
                    "zoom": {"before": before["zoom"], "after": after_zoom},
                    "selected_marker": final.get("scene", {}).get("selected_marker"),
                    "page_errors": errors,
                    "scene_dir": str(scene_dir),
                    "url": url,
                }
                out_prefix.with_suffix(".json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
                print(json.dumps({"ok": True, "mode": evidence["mode"], "triangles": first["scene"]["points"],
                                  "markers": first["scene"]["markers"], "screenshot": str(out_prefix.with_suffix(".png"))}))
                return 0
            finally:
                browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
