#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Actual browser check for the Black Book 2R trajectory scene."""
from __future__ import annotations

import functools
import http.server
import shutil
import json
import pathlib
import tempfile
import threading

from playwright.sync_api import sync_playwright

HTML = r"""<!doctype html><html><head><meta charset="utf-8">
<style>html,body{margin:0;background:#07111f;overflow:hidden}#root{width:100vw;height:100vh}</style>
</head><body><div id="root"></div><script type="module">
import { mount } from './mu_trajectory3d.js';
window.events=[];
const scene=await fetch('./scene.json').then(r=>r.json());
window.api=await mount(document.getElementById('root'), scene, {autoplay:false,testHooks:true,onEvent:e=>window.events.push(e)});
window.initial=api.evidence();
window.ready=true;
</script></body></html>"""


def main() -> int:
    scene_dir = pathlib.Path(__import__("sys").argv[1]).resolve()
    out_prefix = pathlib.Path(__import__("sys").argv[2]).resolve()
    root = pathlib.Path(__file__).resolve().parents[1]
    shutil.copy2(root / "integrations/jupyter/mu_trajectory3d.js", scene_dir / "mu_trajectory3d.js")
    (scene_dir / "index.html").write_text(HTML, encoding="utf-8")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(scene_dir)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/index.html"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=[
                "--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan", "--disable-vulkan-surface"])
            try:
                context = browser.new_context(viewport={"width": 1280, "height": 820}, device_scale_factor=2)
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url, wait_until="load")
                page.wait_for_function("window.ready===true", timeout=30000)
                first = page.evaluate("window.initial")
                if first["scene"]["kind"] != "trajectory":
                    raise SystemExit(f"not a trajectory scene: {first}")
                if first["scene"]["trails"] != 1:
                    raise SystemExit(f"expected one provider trail: {first['scene']}")
                before = page.evaluate("({time:window.api.state.time,yaw:window.api.scene.camera.yaw,zoom:window.api.scene.camera.zoom})")
                page.evaluate("window.api.play()")
                page.wait_for_timeout(450)
                page.evaluate("window.api.pause()")
                after = page.evaluate("({time:window.api.state.time})")
                page.evaluate("window.api.setTime(window.api.scene.time.duration*0.95)")
                page.wait_for_timeout(120)
                final_time = page.evaluate("window.api.state.time")
                box = page.locator("canvas.mt-gpu" if first["mode"] == "webgpu" else "canvas.mt-gl").bounding_box()
                page.mouse.move(box["x"] + box["width"] * 0.55, box["y"] + box["height"] * 0.5)
                page.mouse.down(); page.mouse.move(box["x"] + box["width"] * 0.70, box["y"] + box["height"] * 0.56, steps=8); page.mouse.up()
                page.mouse.wheel(0, -260); page.wait_for_timeout(150)
                final = page.evaluate("window.api.evidence()")
                page.screenshot(path=str(out_prefix.with_suffix(".png")), full_page=False)
                if errors:
                    raise SystemExit(f"browser page errors: {errors}")
                evidence = {
                    "schema": "journals.robotics.provider.browser-evidence.v1",
                    "mode": first["mode"],
                    "adapter": first.get("adapter"),
                    "initial": first,
                    "play": {"before": before, "after": after},
                    "seek": {"time": final_time, "duration": first["scene"]["duration_s"]},
                    "orbit": {"before_yaw": before["yaw"], "after_yaw": page.evaluate("window.api.scene.camera.yaw")},
                    "zoom": {"before": before["zoom"], "after": page.evaluate("window.api.scene.camera.zoom")},
                    "final": final,
                    "page_errors": errors,
                    "url": url,
                }
                out_prefix.with_suffix(".json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
                print(json.dumps({"ok": True, "mode": evidence["mode"], "trails": first["scene"]["trails"],
                                  "points": first["scene"]["points"], "duration_s": first["scene"]["duration_s"]}))
                return 0
            finally:
                browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
